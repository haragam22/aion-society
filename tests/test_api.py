from fastapi.testclient import TestClient

from api.main import create_app
from core.kernel import Kernel


def test_api_examples(tmp_path, clock):
    client = TestClient(create_app(Kernel(tmp_path / "kernel.sqlite", clock)))

    profiles = client.get("/profiles").json()
    assert "coding" in [profile["id"] for profile in profiles]

    project = client.post("/projects", json={"name": "demo"}).json()
    body = {"profile": "coding", "objective": "count records", "budget": {"tool_calls": 1, "worker_seconds": 5}}
    created = client.post(f"/projects/{project['id']}/runs", json=body)
    assert created.status_code == 201
    run_id = created.json()["id"]

    snapshot = client.get(f"/runs/{run_id}").json()
    assert snapshot["run"]["status"] == "running"
    assert snapshot["budget"]["remaining"]["tool_calls"] == 1

    tasks = client.get(f"/runs/{run_id}/tasks").json()
    assert [task["status"] for task in tasks] == ["ready", "pending"]

    assert client.post(f"/runs/{run_id}/pause").json()["status"] == "paused"
    again = client.post(f"/runs/{run_id}/pause")
    assert again.status_code == 422
    assert again.json()["code"] == "invalid_input"

    events = client.get(f"/runs/{run_id}/events").json()
    assert events[-1]["type"] == "run.paused"
    later = client.get(f"/runs/{run_id}/events", headers={"Last-Event-ID": events[0]["event_id"]}).json()
    assert later == events[1:]

    cycle = dict(body, tasks=[{"id": "x", "role": "r", "dependencies": ["y"]},
                              {"id": "y", "role": "r", "dependencies": ["x"]}])
    bad = client.post(f"/projects/{project['id']}/runs", json=cycle)
    assert bad.status_code == 422
    assert bad.json()["code"] == "invalid_input"

    assert client.get("/runs/missing").status_code == 404
    assert client.post(f"/runs/{run_id}/approve", json={"approval_id": "nope"}).status_code == 404
