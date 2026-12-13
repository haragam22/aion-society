import asyncio
from datetime import timedelta

from core import budget_manager, event_bus, run_manager, task_manager
from core.contracts import AgentRequest, AgentResponse, ErrorCode, KernelError, RunStatus, TaskStatus

LEASE_SECONDS = 300
FINISHED = {TaskStatus.SUCCEEDED, TaskStatus.FAILED, TaskStatus.CANCELLED}


def promote_ready(db, run_id, now):
    tasks = task_manager.list_tasks(db, run_id)
    succeeded = {task.id for task in tasks if task.status == TaskStatus.SUCCEEDED}
    for task in tasks:
        if task.status != TaskStatus.PENDING:
            continue
        if all(parent in succeeded for parent in task.dependencies):
            task_manager.update_task(db, run_id, task.id, status=TaskStatus.READY)
            event_bus.publish(db, run_id, "task.ready", "kernel", now, task_id=task.id)


def lease_ready(db, run, now):
    if run.status != RunStatus.RUNNING:
        return []

    tasks = task_manager.list_tasks(db, run.id)
    running = 0
    for task in tasks:
        if task.status == TaskStatus.RUNNING:
            running += 1

    requests = []
    for task in tasks:
        if running >= run.max_parallel:
            break
        if task.status != TaskStatus.READY:
            continue

        reservation = budget_manager.reserve(db, run.id, task.estimate, now, task_id=task.id)
        if reservation is None:
            error = KernelError(code=ErrorCode.BUDGET_EXHAUSTED, detail="not enough budget to start task")
            task_manager.update_task(db, run.id, task.id, status=TaskStatus.BLOCKED, reason=error.code.value)
            event_bus.publish(db, run.id, "task.blocked", "kernel", now, task_id=task.id,
                              data={"error": error.model_dump(mode="json")})
            continue

        attempt = task.attempt + 1
        deadline = now + timedelta(seconds=LEASE_SECONDS)
        task_manager.update_task(
            db, run.id, task.id,
            status=TaskStatus.RUNNING,
            attempt=attempt,
            lease_owner=task.role,
            lease_until=deadline,
            reservation_id=reservation.id,
            reason=None,
        )
        event_bus.publish(db, run.id, "task.leased", "kernel", now, task_id=task.id,
                          data={"attempt": attempt, "agent_id": task.role, "reservation_id": reservation.id})

        capabilities = ()
        if task.capability:
            capabilities = (task.capability,)
        requests.append(AgentRequest(
            project_id=run.project_id,
            run_id=run.id,
            task_id=task.id,
            attempt=attempt,
            agent_id=task.role,
            role=task.role,
            objective=task.objective,
            capabilities=capabilities,
            dependency_ids=task.dependencies,
            input_refs=task.input_refs,
            expected_outputs=task.expected_outputs,
            checks=task.checks,
            risk=task.risk,
            attempt_limit=task.attempt_limit,
            reservation_id=reservation.id,
            deadline=deadline,
        ))
        running += 1
    return requests


def charge_response(db, response, now):
    reservation = budget_manager.get_reservation(db, response.reservation_id)
    if reservation is None or reservation.run_id != response.run_id or reservation.task_id != response.task_id:
        return

    if response.usage is None:
        if budget_manager.settle(db, reservation.id, reservation.amount):
            event_bus.publish(db, response.run_id, "usage.unknown", "kernel", now, task_id=response.task_id,
                              data={"charged": reservation.amount.model_dump(mode="json")})
        return

    if budget_manager.settle(db, reservation.id, response.usage):
        over = budget_manager.overage(reservation.amount, response.usage)
        if over:
            event_bus.publish(db, response.run_id, "budget.overage", "kernel", now, task_id=response.task_id,
                              data={"fields": over})


def finish_task(db, response: AgentResponse, now):
    charge_response(db, response, now)

    task = task_manager.get_task(db, response.run_id, response.task_id)
    if task is None:
        return False
    if (task.status != TaskStatus.RUNNING or task.attempt != response.attempt
            or task.reservation_id != response.reservation_id):
        event_bus.publish(db, response.run_id, "task.response_ignored", "kernel", now, task_id=task.id,
                          data={"attempt": response.attempt})
        return False

    error = None
    if response.error is not None:
        error = response.error.model_dump(mode="json")

    if response.status == "succeeded":
        task_manager.update_task(db, task.run_id, task.id, status=TaskStatus.SUCCEEDED,
                                 outputs=response.outputs, lease_owner=None, lease_until=None)
        event_bus.publish(db, task.run_id, "task.succeeded", task.role, now, task_id=task.id,
                          data={"outputs": [ref.model_dump(mode="json") for ref in response.outputs],
                                "model": response.model})
    elif response.status == "blocked":
        reason = response.error.code.value if response.error else "blocked"
        task_manager.update_task(db, task.run_id, task.id, status=TaskStatus.BLOCKED, reason=reason,
                                 lease_owner=None, lease_until=None)
        event_bus.publish(db, task.run_id, "task.blocked", task.role, now, task_id=task.id, data={"error": error})
    else:
        can_retry = response.error is None or response.error.retryable
        if can_retry and task.attempt < task.attempt_limit:
            task_manager.update_task(db, task.run_id, task.id, status=TaskStatus.READY, reason="retrying",
                                     lease_owner=None, lease_until=None)
            event_bus.publish(db, task.run_id, "task.retry", task.role, now, task_id=task.id, data={"error": error})
        else:
            reason = response.error.code.value if response.error else "failed"
            task_manager.update_task(db, task.run_id, task.id, status=TaskStatus.FAILED, reason=reason,
                                     lease_owner=None, lease_until=None)
            event_bus.publish(db, task.run_id, "task.failed", task.role, now, task_id=task.id, data={"error": error})

    promote_ready(db, task.run_id, now)
    settle_run(db, task.run_id, now)
    return True


def settle_run(db, run_id, now):
    run = run_manager.get_run(db, run_id)
    if run is None or run.status not in (RunStatus.RUNNING, RunStatus.PAUSED):
        return

    tasks = task_manager.list_tasks(db, run_id)
    statuses = [task.status for task in tasks]
    if all(status == TaskStatus.SUCCEEDED for status in statuses):
        run_manager.set_run_status(db, run_id, RunStatus.SUCCEEDED)
        event_bus.publish(db, run_id, "run.succeeded", "kernel", now)
        return

    failed = [task for task in tasks if task.status == TaskStatus.FAILED]
    still_moving = TaskStatus.RUNNING in statuses or TaskStatus.READY in statuses
    if failed and not still_moving:
        reason = f"task {failed[0].id} failed: {failed[0].reason}"
        for task in tasks:
            if task.status == TaskStatus.PENDING:
                task_manager.update_task(db, run_id, task.id, status=TaskStatus.CANCELLED, reason="parent failed")
        run_manager.set_run_status(db, run_id, RunStatus.FAILED, reason)
        event_bus.publish(db, run_id, "run.failed", "kernel", now, data={"reason": reason})


def expire_leases(db, now):
    rows = db.execute("SELECT run_id, id FROM tasks WHERE status = ?", (TaskStatus.RUNNING.value,)).fetchall()
    for row in rows:
        task = task_manager.get_task(db, row["run_id"], row["id"])
        if task.lease_until is None or task.lease_until > now:
            continue
        if task.reservation_id:
            budget_manager.release(db, task.reservation_id)
        if task.attempt < task.attempt_limit:
            task_manager.update_task(db, task.run_id, task.id, status=TaskStatus.READY, reason="lease expired",
                                     lease_owner=None, lease_until=None)
        else:
            task_manager.update_task(db, task.run_id, task.id, status=TaskStatus.FAILED, reason="lease expired",
                                     lease_owner=None, lease_until=None)
        event_bus.publish(db, task.run_id, "task.lease_expired", "kernel", now, task_id=task.id,
                          data={"attempt": task.attempt})
        settle_run(db, task.run_id, now)


def cancel_tasks(db, run_id, now):
    for task in task_manager.list_tasks(db, run_id):
        if task.status not in FINISHED:
            task_manager.update_task(db, run_id, task.id, status=TaskStatus.CANCELLED, reason="run cancelled",
                                     lease_owner=None, lease_until=None)
    for reservation in budget_manager.held_reservations(db, run_id):
        if reservation.operation_key is None:
            budget_manager.release(db, reservation.id)


async def drive(kernel, runtime, run_id):
    jobs = {}
    while True:
        for request in await kernel.lease(run_id):
            job = asyncio.create_task(runtime.execute_task(request))
            jobs[job] = request

        if not jobs:
            return await kernel.get_run(run_id)

        done, _ = await asyncio.wait(jobs.keys(), return_when=asyncio.FIRST_COMPLETED)
        for job in done:
            request = jobs.pop(job)
            try:
                response = job.result()
            except Exception as exc:
                response = AgentResponse(
                    run_id=request.run_id,
                    task_id=request.task_id,
                    attempt=request.attempt,
                    reservation_id=request.reservation_id,
                    status="failed",
                    error=KernelError(code=ErrorCode.PROVIDER_FAILURE, retryable=True, detail=str(exc)[:200]),
                )
            await kernel.complete(response)
