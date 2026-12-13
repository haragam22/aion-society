import asyncio
import json
from pathlib import Path

import pytest

from core.contracts import AgentRequest, AgentResponse, CreateRun, ErrorCode, KernelError, Resources, RunEvent
from core.kernel import Kernel
from execution.contracts import AdmissionError, ArtifactRef, ToolRequest, admit
from profiles.coding.gateway import MANIFEST

EXAMPLES = json.loads((Path(__file__).parent / "fixtures" / "kernel_examples.json").read_text())


class EchoRuntime:
    async def execute_task(self, payload):
        request = AgentRequest.model_validate_json(payload)
        response = AgentResponse(
            run_id=request.run_id,
            task_id=request.task_id,
            attempt=request.attempt,
            reservation_id=request.reservation_id,
            status="succeeded",
            model="fixture",
            usage=Resources(tokens=10),
        )
        return response.model_dump_json()


def coding_run(approval=()):
    return CreateRun(
        profile="coding",
        objective="count nonempty records",
        budget=Resources(tokens=1000, tool_calls=1, worker_seconds=5),
        require_approval=approval,
    )


def test_published_examples_round_trip():
    for name, model in [("agent_request", AgentRequest), ("agent_response", AgentResponse), ("denied", KernelError)]:
        decoded = model.model_validate(EXAMPLES[name])
        assert decoded.model_dump(mode="json") == EXAMPLES[name]

    events = [RunEvent.model_validate(item) for item in EXAMPLES["events"]]
    assert [event.seq for event in events] == list(range(1, len(events) + 1))
    assert events[-1].type == "action.denied"
    assert KernelError.model_validate(events[-1].data["error"]).model_dump(mode="json") == EXAMPLES["denied"]


def test_ids_survive_dispatch_and_replay(tmp_path, clock):
    async def exercise():
        kernel = Kernel(tmp_path / "kernel.sqlite", clock)
        project = await kernel.create_project("demo")
        run = await kernel.create_run(project, coding_run())
        runtime = EchoRuntime()

        sent = []
        while True:
            requests = await kernel.lease(run.id)
            if not requests:
                break
            for request in requests:
                sent.append((request.run_id, request.task_id, request.attempt))
                reply = AgentResponse.model_validate_json(await runtime.execute_task(request.model_dump_json()))
                assert (reply.run_id, reply.task_id, reply.attempt) == sent[-1]
                assert await kernel.complete(reply)

        assert [item[1] for item in sent] == ["implement", "check"]

        first = await kernel.events(run.id)
        reopened = Kernel(tmp_path / "kernel.sqlite", clock)
        replayed = await reopened.events(run.id)
        assert replayed == first
        assert [event.seq for event in first] == list(range(1, len(first) + 1))
        assert await reopened.events(run.id, after=first[2].seq) == first[3:]
        assert (await reopened.get_run(run.id)).status == "succeeded"

    asyncio.run(exercise())


def test_denied_action_decodes_for_every_consumer(tmp_path, clock):
    async def exercise():
        kernel = Kernel(tmp_path / "kernel.sqlite", clock)
        project = await kernel.create_project("demo")
        run = await kernel.create_run(project, coding_run(approval=("coding.check",)))

        [implement] = await kernel.lease(run.id)
        await kernel.complete(AgentResponse(run_id=run.id, task_id=implement.task_id, attempt=1,
                                            reservation_id=implement.reservation_id, status="succeeded"))
        [check] = await kernel.lease(run.id)

        source = ArtifactRef(project_id=project, artifact_id="src", version=1, digest="0" * 64,
                             media_type="text/plain")
        request = ToolRequest(project_id=project, run_id=run.id, task_id=check.task_id, agent_id=check.agent_id,
                              operation_key="op-1", attempt=1, capability="coding.check", plugin_version="1",
                              input_ref=source)

        error = await kernel.authorize_detail(request)
        runtime_view = KernelError.model_validate_json(error.model_dump_json())
        assert runtime_view.code == ErrorCode.APPROVAL_REQUIRED
        assert runtime_view.retryable
        assert runtime_view.operation_id == "op-1"

        grant = await kernel.authorize(request)
        assert grant is None
        with pytest.raises(AdmissionError, match="denied"):
            admit(request.model_dump(), MANIFEST, grant)

        events = await kernel.events(run.id)
        denied = [event for event in events if event.type == "action.denied"]
        frontend_view = KernelError.model_validate(denied[-1].data["error"])
        assert frontend_view == runtime_view
        assert len([event for event in events if event.type == "approval.requested"]) == 1

    asyncio.run(exercise())
