import json
from datetime import datetime
from enum import Enum

from core.contracts import Task, TaskStatus

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    run_id TEXT NOT NULL,
    id TEXT NOT NULL,
    spec TEXT NOT NULL,
    status TEXT NOT NULL,
    attempt INTEGER NOT NULL DEFAULT 0,
    lease_owner TEXT,
    lease_until TEXT,
    reservation_id TEXT,
    outputs TEXT NOT NULL DEFAULT '[]',
    reason TEXT,
    PRIMARY KEY (run_id, id)
);
"""


def insert_tasks(db, run_id, specs):
    for spec in specs:
        db.execute(
            "INSERT INTO tasks (run_id, id, spec, status) VALUES (?, ?, ?, ?)",
            (run_id, spec.id, spec.model_dump_json(), TaskStatus.PENDING.value),
        )


def row_to_task(row):
    data = json.loads(row["spec"])
    data["run_id"] = row["run_id"]
    data["status"] = row["status"]
    data["attempt"] = row["attempt"]
    data["lease_owner"] = row["lease_owner"]
    data["lease_until"] = row["lease_until"]
    data["reservation_id"] = row["reservation_id"]
    data["outputs"] = json.loads(row["outputs"])
    data["reason"] = row["reason"]
    return Task.model_validate(data)


def get_task(db, run_id, task_id):
    row = db.execute("SELECT * FROM tasks WHERE run_id = ? AND id = ?", (run_id, task_id)).fetchone()
    if row is None:
        return None
    return row_to_task(row)


def list_tasks(db, run_id):
    rows = db.execute("SELECT * FROM tasks WHERE run_id = ? ORDER BY rowid", (run_id,)).fetchall()
    tasks = []
    for row in rows:
        tasks.append(row_to_task(row))
    return tasks


def update_task(db, run_id, task_id, **changes):
    columns = []
    values = []
    for name, value in changes.items():
        if name == "outputs":
            value = json.dumps([ref.model_dump(mode="json") for ref in value])
        elif isinstance(value, Enum):
            value = value.value
        elif isinstance(value, datetime):
            value = value.isoformat()
        columns.append(f"{name} = ?")
        values.append(value)
    values.append(run_id)
    values.append(task_id)
    db.execute(f"UPDATE tasks SET {', '.join(columns)} WHERE run_id = ? AND id = ?", values)
