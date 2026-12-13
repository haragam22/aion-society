import json
import re
import uuid
from pathlib import Path

from core.contracts import Resources, Run, RunStatus, TaskSpec

PROFILES = Path(__file__).resolve().parent.parent / "profiles"

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    profile TEXT NOT NULL,
    objective TEXT NOT NULL,
    status TEXT NOT NULL,
    reason TEXT,
    max_parallel INTEGER NOT NULL,
    allowed_tools TEXT NOT NULL,
    require_approval TEXT NOT NULL,
    tool_cost TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def load_profile(name):
    if not re.fullmatch(r"[a-z0-9_-]+", name):
        raise ValueError("bad profile name")
    path = PROFILES / name / "profile.json"
    if not path.exists():
        return None
    return json.loads(path.read_text())


def list_profiles():
    profiles = []
    for path in sorted(PROFILES.glob("*/profile.json")):
        data = json.loads(path.read_text())
        profiles.append({
            "id": data["id"],
            "version": data["version"],
            "allowed_tools": data.get("allowed_tools", []),
            "tasks": [task["id"] for task in data.get("tasks", [])],
        })
    return profiles


def profile_tasks(profile):
    if profile is None:
        return ()
    specs = []
    for task in profile.get("tasks", []):
        output = task.get("output")
        criterion = task.get("criterion")
        specs.append(TaskSpec(
            id=task["id"],
            role=task["role"],
            objective=output or criterion or task["id"],
            capability=task.get("capability"),
            dependencies=tuple(task.get("dependencies", [])),
            expected_outputs=(output,) if output else (),
            checks=(criterion,) if criterion else (),
        ))
    return tuple(specs)


def tool_cost(profile):
    budget = {}
    if profile is not None:
        budget = profile.get("budget", {})
    return Resources(
        tool_calls=budget.get("tool_calls_per_operation", 1),
        worker_seconds=budget.get("worker_seconds", 5),
    )


def create_project(db, name, now):
    project_id = uuid.uuid4().hex
    db.execute("INSERT INTO projects VALUES (?, ?, ?)", (project_id, name, now.isoformat()))
    return project_id


def project_exists(db, project_id):
    row = db.execute("SELECT 1 FROM projects WHERE id = ?", (project_id,)).fetchone()
    return row is not None


def insert_run(db, project_id, request, profile, now):
    run_id = uuid.uuid4().hex
    allowed = []
    if profile is not None:
        allowed = profile.get("allowed_tools", [])
    db.execute(
        "INSERT INTO runs VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?)",
        (
            run_id,
            project_id,
            request.profile,
            request.objective,
            RunStatus.RUNNING.value,
            request.max_parallel,
            json.dumps(allowed),
            json.dumps(list(request.require_approval)),
            tool_cost(profile).model_dump_json(),
            now.isoformat(),
        ),
    )
    return run_id


def get_run(db, run_id):
    row = db.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        return None
    return Run(
        id=row["id"],
        project_id=row["project_id"],
        profile=row["profile"],
        objective=row["objective"],
        status=row["status"],
        reason=row["reason"],
        max_parallel=row["max_parallel"],
        allowed_tools=json.loads(row["allowed_tools"]),
        require_approval=json.loads(row["require_approval"]),
        tool_cost=Resources.model_validate_json(row["tool_cost"]),
        created_at=row["created_at"],
    )


def set_run_status(db, run_id, status, reason=None):
    db.execute("UPDATE runs SET status = ?, reason = ? WHERE id = ?", (status.value, reason, run_id))
