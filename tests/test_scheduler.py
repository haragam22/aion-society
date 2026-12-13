import asyncio
from concurrent.futures import ThreadPoolExecutor

import pytest

from core import budget_manager
from core.contracts import AgentResponse, CreateRun, ErrorCode, Resources, TaskSpec
from core.kernel import Kernel, KernelFailure
from core.scheduler import LEASE_SECONDS, drive
from core.task_graph import GraphError, check_graph

FORK_JOIN = (
    TaskSpec(id="a", role="planner", estimate=Resources(tokens=10)),
    TaskSpec(id="b", role="worker", dependencies=("a",), estimate=Resources(tokens=10)),
    TaskSpec(id="c", role="worker", dependencies=("a",), estimate=Resources(tokens=10)),
    TaskSpec(id="d", role="reviewer", dependencies=("b", "c"), estimate=Resources(tokens=10)),
)


def fork_join_run(tokens=100, max_parallel=2, tasks=FORK_JOIN):
    return CreateRun(profile="custom", objective="fork and join", budget=Resources(tokens=tokens),
                     max_parallel=max_parallel, tasks=tasks)


def done(request, status="succeeded"):
    return AgentResponse(run_id=request.run_id, task_id=request.task_id, attempt=request.attempt,
                         reservation_id=request.reservation_id, status=status, usage=Resources(tokens=5))


def test_graph_checks():
    assert check_graph(FORK_JOIN) == ["a", "b", "c", "d"]

    cycle = [TaskSpec(id="x", role="r", dependencies=("y",)), TaskSpec(id="y", role="r", dependencies=("x",))]
    with pytest.raises(GraphError, match="cycle"):
        check_graph(cycle)
    with pytest.raises(GraphError, match="cycle"):
        check_graph([TaskSpec(id="x", role="r", dependencies=("x",))])
    with pytest.raises(GraphError, match="unknown dependency"):
        check_graph([TaskSpec(id="x", role="r", dependencies=("ghost",))])
    with pytest.raises(GraphError, match="duplicate"):
        check_graph([TaskSpec(id="x", role="r"), TaskSpec(id="x", role="r")])


def test_cyclic_run_is_rejected(tmp_path, clock):
    async def exercise():
        kernel = Kernel(tmp_path / "kernel.sqlite", clock)
        project = await kernel.create_project("demo")
        cycle = (TaskSpec(id="x", role="r", dependencies=("y",)), TaskSpec(id="y", role="r", dependencies=("x",)))
        with pytest.raises(KernelFailure) as caught:
            await kernel.create_run(project, fork_join_run(tasks=cycle))
        assert caught.value.error.code == ErrorCode.INVALID_INPUT

    asyncio.run(exercise())


def test_join_waits_and_restart_keeps_committed_work(tmp_path, clock):
    async def exercise():
        path = tmp_path / "kernel.sqlite"
        kernel = Kernel(path, clock)
        project = await kernel.create_project("demo")
        run = await kernel.create_run(project, fork_join_run())
        leased = []

        [a] = await kernel.lease(run.id)
        leased.append(a.task_id)
        assert await kernel.complete(done(a))

        b, c = await kernel.lease(run.id)
        leased += [b.task_id, c.task_id]
        assert {b.task_id, c.task_id} == {"b", "c"}
        assert await kernel.lease(run.id) == []

        assert await kernel.complete(done(b))
        assert await kernel.lease(run.id) == []

        clock.advance(LEASE_SECONDS + 1)
        restarted = Kernel(path, clock)
        tasks = {task.id: task for task in await restarted.tasks(run.id)}
        assert tasks["a"].status == "succeeded"
        assert tasks["b"].status == "succeeded"
        assert tasks["c"].status == "ready"
        assert tasks["c"].attempt == 1
        assert tasks["d"].status == "pending"

        assert await restarted.complete(done(c)) is False

        [c_again] = await restarted.lease(run.id)
        leased.append(c_again.task_id)
        assert (c_again.task_id, c_again.attempt) == ("c", 2)
        assert await restarted.complete(done(c_again))

        [d] = await restarted.lease(run.id)
        leased.append(d.task_id)
        assert await restarted.complete(done(d))

        assert leased == ["a", b.task_id, c.task_id, "c", "d"]
        assert leased.count("b") == 1
        assert (await restarted.get_run(run.id)).status == "succeeded"
        budget = await restarted.budget(run.id)
        assert budget["held"]["tokens"] == 0
        assert budget["spent"]["tokens"] == 25

    asyncio.run(exercise())


def test_parallel_reservations_cannot_overspend(tmp_path, clock):
    async def setup():
        kernel = Kernel(tmp_path / "kernel.sqlite", clock)
        project = await kernel.create_project("demo")
        run = await kernel.create_run(project, CreateRun(
            profile="custom", objective="spend", budget=Resources(tool_calls=3),
            tasks=(TaskSpec(id="only", role="worker"),)))
        return kernel, run

    kernel, run = asyncio.run(setup())

    def grab(_):
        with kernel.transaction() as db:
            return budget_manager.reserve(db, run.id, Resources(tool_calls=1), kernel.now())

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(grab, range(10)))

    assert len([item for item in results if item is not None]) == 3
    budget = asyncio.run(kernel.budget(run.id))
    assert budget["held"]["tool_calls"] == 3
    assert budget["remaining"]["tool_calls"] == 0


def test_drive_respects_cap_and_budget(tmp_path, clock):
    class SlowRuntime:
        def __init__(self):
            self.active = 0
            self.peak = 0
            self.seen = []

        async def execute_task(self, request):
            self.active += 1
            self.peak = max(self.peak, self.active)
            self.seen.append(request.task_id)
            await asyncio.sleep(0.01)
            self.active -= 1
            return AgentResponse(run_id=request.run_id, task_id=request.task_id, attempt=request.attempt,
                                 reservation_id=request.reservation_id, status="succeeded",
                                 usage=Resources(tokens=10))

    async def exercise():
        kernel = Kernel(tmp_path / "kernel.sqlite", clock)
        project = await kernel.create_project("demo")

        runtime = SlowRuntime()
        wide = tuple(TaskSpec(id=f"t{i}", role="worker", estimate=Resources(tokens=10)) for i in range(5))
        run = await kernel.create_run(project, fork_join_run(tokens=100, tasks=wide))
        final = await drive(kernel, runtime, run.id)
        assert final.status == "succeeded"
        assert runtime.peak == 2
        assert sorted(runtime.seen) == ["t0", "t1", "t2", "t3", "t4"]

        poor = await kernel.create_run(project, fork_join_run(tokens=25))
        runtime = SlowRuntime()
        await drive(kernel, runtime, poor.id)
        tasks = {task.id: task for task in await kernel.tasks(poor.id)}
        assert tasks["a"].status == "succeeded"
        assert sorted([tasks["b"].status, tasks["c"].status]) == ["blocked", "succeeded"]
        assert tasks["d"].status == "pending"
        assert "d" not in runtime.seen
        budget = await kernel.budget(poor.id)
        assert budget["spent"]["tokens"] + budget["held"]["tokens"] <= 25

    asyncio.run(exercise())
