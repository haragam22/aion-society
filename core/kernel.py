import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from core import budget_manager, event_bus, policy_engine, run_manager, scheduler, task_manager
from core.contracts import CreateRun, ErrorCode, KernelError, RunStatus
from core.task_graph import GraphError, check_graph


class KernelFailure(Exception):
    def __init__(self, error):
        super().__init__(error.detail or error.code.value)
        self.error = error


def fail(code, detail):
    raise KernelFailure(KernelError(code=code, detail=detail))


def utc_now():
    return datetime.now(timezone.utc)


class Kernel:
    def __init__(self, path, clock=None):
        self.path = str(path)
        self.clock = clock or utc_now

        db = sqlite3.connect(self.path)
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(run_manager.SCHEMA)
        db.executescript(task_manager.SCHEMA)
        db.executescript(event_bus.SCHEMA)
        db.executescript(budget_manager.SCHEMA)
        db.executescript(policy_engine.SCHEMA)
        db.close()

        with self.transaction() as db:
            scheduler.expire_leases(db, self.now())

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        try:
            yield db
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    def now(self):
        return self.clock().astimezone(timezone.utc)

    def find_run(self, db, run_id):
        run = run_manager.get_run(db, run_id)
        if run is None:
            fail(ErrorCode.INVALID_INPUT, "unknown run")
        return run

    async def create_project(self, name):
        with self.transaction() as db:
            return run_manager.create_project(db, name, self.now())

    async def create_run(self, project_id, request: CreateRun):
        try:
            profile = run_manager.load_profile(request.profile)
        except ValueError as exc:
            fail(ErrorCode.INVALID_INPUT, str(exc))

        specs = request.tasks or run_manager.profile_tasks(profile)
        if not specs:
            fail(ErrorCode.INVALID_INPUT, "profile has no task graph and none was given")
        try:
            check_graph(specs)
        except GraphError as exc:
            fail(ErrorCode.INVALID_INPUT, str(exc))

        with self.transaction() as db:
            if not run_manager.project_exists(db, project_id):
                fail(ErrorCode.INVALID_INPUT, "unknown project")
            now = self.now()
            run_id = run_manager.insert_run(db, project_id, request, profile, now)
            task_manager.insert_tasks(db, run_id, specs)
            budget_manager.open_budget(db, run_id, request.budget)
            event_bus.publish(db, run_id, "run.created", "kernel", now,
                              data={"profile": request.profile, "tasks": [spec.id for spec in specs]})
            scheduler.promote_ready(db, run_id, now)
            return run_manager.get_run(db, run_id)

    async def get_run(self, run_id):
        with self.transaction() as db:
            return run_manager.get_run(db, run_id)

    async def tasks(self, run_id):
        with self.transaction() as db:
            return task_manager.list_tasks(db, run_id)

    async def events(self, run_id, after=0):
        with self.transaction() as db:
            return event_bus.read_events(db, run_id, after)

    async def budget(self, run_id):
        with self.transaction() as db:
            return budget_manager.totals(db, run_id)

    async def approvals(self, run_id):
        with self.transaction() as db:
            return policy_engine.list_approvals(db, run_id)

    async def snapshot(self, run_id):
        with self.transaction() as db:
            run = run_manager.get_run(db, run_id)
            if run is None:
                return None
            return {
                "run": run.model_dump(mode="json"),
                "tasks": [task.model_dump(mode="json") for task in task_manager.list_tasks(db, run_id)],
                "budget": budget_manager.totals(db, run_id),
                "approvals": [item.model_dump(mode="json") for item in policy_engine.list_approvals(db, run_id)],
                "last_seq": event_bus.last_seq(db, run_id),
            }

    async def lease(self, run_id):
        with self.transaction() as db:
            now = self.now()
            scheduler.expire_leases(db, now)
            run = run_manager.get_run(db, run_id)
            if run is None:
                return []
            return scheduler.lease_ready(db, run, now)

    async def complete(self, response):
        with self.transaction() as db:
            return scheduler.finish_task(db, response, self.now())

    async def pause(self, run_id):
        with self.transaction() as db:
            run = self.find_run(db, run_id)
            if run.status != RunStatus.RUNNING:
                fail(ErrorCode.INVALID_INPUT, f"run is {run.status.value}")
            run_manager.set_run_status(db, run_id, RunStatus.PAUSED)
            event_bus.publish(db, run_id, "run.paused", "user", self.now())
            return run_manager.get_run(db, run_id)

    async def resume(self, run_id):
        with self.transaction() as db:
            run = self.find_run(db, run_id)
            if run.status != RunStatus.PAUSED:
                fail(ErrorCode.INVALID_INPUT, f"run is {run.status.value}")
            now = self.now()
            run_manager.set_run_status(db, run_id, RunStatus.RUNNING)
            event_bus.publish(db, run_id, "run.resumed", "user", now)
            scheduler.promote_ready(db, run_id, now)
            return run_manager.get_run(db, run_id)

    async def cancel(self, run_id):
        with self.transaction() as db:
            run = self.find_run(db, run_id)
            if run.status not in (RunStatus.RUNNING, RunStatus.PAUSED):
                fail(ErrorCode.INVALID_INPUT, f"run is {run.status.value}")
            now = self.now()
            run_manager.set_run_status(db, run_id, RunStatus.CANCELLED, "cancelled by user")
            scheduler.cancel_tasks(db, run_id, now)
            event_bus.publish(db, run_id, "run.cancelled", "user", now)
            return run_manager.get_run(db, run_id)

    async def authorize_detail(self, request):
        with self.transaction() as db:
            return policy_engine.authorize(db, request, self.now())

    async def authorize(self, request):
        result = await self.authorize_detail(request)
        if isinstance(result, KernelError):
            return None
        return result

    async def approve(self, run_id, approval_id, approved_by, ttl_seconds=900):
        with self.transaction() as db:
            return policy_engine.approve(db, run_id, approval_id, approved_by, self.now(), ttl_seconds)

    async def reconcile(self, request, result):
        with self.transaction() as db:
            return policy_engine.reconcile(db, request, result, self.now())

    async def mark_uncertain(self, request, detail):
        with self.transaction() as db:
            return policy_engine.mark_uncertain(db, request, detail, self.now())
