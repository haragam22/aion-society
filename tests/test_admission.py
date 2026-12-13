import asyncio

import pytest

from core.contracts import AgentResponse, CreateRun, ErrorCode, Resources
from core.kernel import Kernel
from execution.contracts import AdmissionError, ToolRequest, ToolResult, Usage
from profiles.coding.gateway import ROOT, CodingGateway
from test_worker import FixtureArtifacts


class CountingWorker:
    def __init__(self):
        self.calls = 0
        self.crash = False

    async def invoke(self, request, grant, artifacts, timeout=5):
        self.calls += 1
        if self.crash:
            raise RuntimeError("worker lost")
        log = await artifacts.store(request.project_id, f"log-{self.calls}", b"2\n")
        return ToolResult(operation_key=request.operation_key, execution_id=f"exec-{self.calls}",
                          status="succeeded", exit_code=0, log_ref=log,
                          usage=Usage(elapsed_seconds=1.5, log_bytes=2))


async def start(kernel, sink, budget, approval=()):
    project = await kernel.create_project("demo")
    run = await kernel.create_run(project, CreateRun(profile="coding", objective="count nonempty records",
                                                     budget=budget, require_approval=approval))
    [implement] = await kernel.lease(run.id)
    await kernel.complete(AgentResponse(run_id=run.id, task_id=implement.task_id, attempt=implement.attempt,
                                        reservation_id=implement.reservation_id, status="succeeded"))
    [check] = await kernel.lease(run.id)

    source = await sink.store(project, "reviewed", (ROOT / "reviewed.sh").read_bytes())
    request = ToolRequest(project_id=project, run_id=run.id, task_id=check.task_id, agent_id=check.agent_id,
                          operation_key="op-1", attempt=check.attempt, capability="coding.check",
                          plugin_version="1", input_ref=source)
    return run, request


def test_one_effect_and_one_charge_across_restart(tmp_path, clock):
    async def exercise():
        path = tmp_path / "kernel.sqlite"
        receipts = tmp_path / "receipts.sqlite"
        sink = FixtureArtifacts()
        worker = CountingWorker()

        kernel = Kernel(path, clock)
        run, request = await start(kernel, sink, Resources(tool_calls=1, worker_seconds=5),
                                   approval=("coding.check",))
        gateway = CodingGateway(receipts, worker, sink, kernel.authorize)

        with pytest.raises(AdmissionError, match="denied"):
            await gateway.invoke(request)
        assert worker.calls == 0

        [approval] = await kernel.approvals(run.id)
        await kernel.approve(run.id, approval.id, "arpit", ttl_seconds=600)
        first = await gateway.invoke(request)
        assert worker.calls == 1

        kernel = Kernel(path, clock)
        gateway = CodingGateway(receipts, worker, sink, kernel.authorize)
        again = await gateway.invoke(request.model_copy(update={"attempt": 2}))
        assert again == first
        assert worker.calls == 1

        assert await kernel.reconcile(request, first) is True
        assert await kernel.reconcile(request, again) is False

        budget = await kernel.budget(run.id)
        assert budget["spent"]["tool_calls"] == 1
        assert budget["spent"]["worker_seconds"] == 1.5
        assert budget["held"]["tool_calls"] == 0

        types = [event.type for event in await kernel.events(run.id)]
        assert types.count("action.granted") == 1
        assert types.count("action.settled") == 1

        changed = request.model_copy(update={"plugin_version": "2"})
        error = await kernel.authorize_detail(changed)
        assert error.code == ErrorCode.DENIED

    asyncio.run(exercise())


def test_expired_approval_starts_no_worker(tmp_path, clock):
    async def exercise():
        sink = FixtureArtifacts()
        worker = CountingWorker()
        kernel = Kernel(tmp_path / "kernel.sqlite", clock)
        run, request = await start(kernel, sink, Resources(tool_calls=1, worker_seconds=5),
                                   approval=("coding.check",))
        gateway = CodingGateway(tmp_path / "receipts.sqlite", worker, sink, kernel.authorize)

        assert await kernel.authorize(request) is None
        [approval] = await kernel.approvals(run.id)
        await kernel.approve(run.id, approval.id, "arpit", ttl_seconds=60)
        clock.advance(120)

        with pytest.raises(AdmissionError, match="denied"):
            await gateway.invoke(request)
        assert worker.calls == 0
        error = await kernel.authorize_detail(request)
        assert error.code == ErrorCode.APPROVAL_REQUIRED
        assert (await kernel.budget(run.id))["held"]["tool_calls"] == 0

    asyncio.run(exercise())


def test_exhausted_budget_starts_no_worker(tmp_path, clock):
    async def exercise():
        sink = FixtureArtifacts()
        worker = CountingWorker()
        kernel = Kernel(tmp_path / "kernel.sqlite", clock)
        run, request = await start(kernel, sink, Resources(tool_calls=0, worker_seconds=5))
        gateway = CodingGateway(tmp_path / "receipts.sqlite", worker, sink, kernel.authorize)

        with pytest.raises(AdmissionError, match="denied"):
            await gateway.invoke(request)
        assert worker.calls == 0
        error = await kernel.authorize_detail(request)
        assert error.code == ErrorCode.BUDGET_EXHAUSTED

    asyncio.run(exercise())


def test_uncertain_effect_blocks_and_keeps_reservation(tmp_path, clock):
    async def exercise():
        sink = FixtureArtifacts()
        worker = CountingWorker()
        kernel = Kernel(tmp_path / "kernel.sqlite", clock)
        run, request = await start(kernel, sink, Resources(tool_calls=1, worker_seconds=5))
        gateway = CodingGateway(tmp_path / "receipts.sqlite", worker, sink, kernel.authorize)

        worker.crash = True
        with pytest.raises(RuntimeError):
            await gateway.invoke(request)
        worker.crash = False
        with pytest.raises(ValueError, match="reconciliation_required"):
            await gateway.invoke(request)
        assert worker.calls == 1

        error = await kernel.mark_uncertain(request, "worker lost after claim")
        assert error.code == ErrorCode.UNCERTAIN_OUTCOME
        tasks = {task.id: task for task in await kernel.tasks(run.id)}
        assert tasks["check"].status == "blocked"
        assert tasks["check"].reason == "uncertain_outcome"

        budget = await kernel.budget(run.id)
        assert budget["held"]["tool_calls"] == 1
        assert budget["spent"]["tool_calls"] == 0
        assert await kernel.authorize(request) is None

    asyncio.run(exercise())


def test_paused_and_cancelled_runs_get_no_grant(tmp_path, clock):
    async def exercise():
        sink = FixtureArtifacts()
        kernel = Kernel(tmp_path / "kernel.sqlite", clock)
        run, request = await start(kernel, sink, Resources(tool_calls=1, worker_seconds=5))

        await kernel.pause(run.id)
        error = await kernel.authorize_detail(request)
        assert error.code == ErrorCode.DENIED
        assert error.retryable

        await kernel.resume(run.id)
        assert await kernel.authorize(request) is not None

        await kernel.cancel(run.id)
        error = await kernel.authorize_detail(request)
        assert error.code == ErrorCode.CANCELLED
        tasks = await kernel.tasks(run.id)
        assert all(task.status == "succeeded" or task.status == "cancelled" for task in tasks)
        assert (await kernel.budget(run.id))["held"]["tool_calls"] == 1

    asyncio.run(exercise())
