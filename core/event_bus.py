import json

from core.contracts import RunEvent

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    run_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    type TEXT NOT NULL,
    task_id TEXT,
    actor TEXT NOT NULL,
    data TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (run_id, seq)
);
"""


def publish(db, run_id, kind, actor, now, task_id=None, data=None):
    row = db.execute("SELECT COALESCE(MAX(seq), 0) FROM events WHERE run_id = ?", (run_id,)).fetchone()
    seq = row[0] + 1
    db.execute(
        "INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?)",
        (run_id, seq, kind, task_id, actor, json.dumps(data or {}), now.isoformat()),
    )
    return seq


def read_events(db, run_id, after=0, limit=500):
    rows = db.execute(
        "SELECT * FROM events WHERE run_id = ? AND seq > ? ORDER BY seq LIMIT ?",
        (run_id, after, limit),
    ).fetchall()
    events = []
    for row in rows:
        events.append(RunEvent(
            event_id=f"{run_id}:{row['seq']}",
            run_id=run_id,
            seq=row["seq"],
            type=row["type"],
            task_id=row["task_id"],
            actor=row["actor"],
            data=json.loads(row["data"]),
            created_at=row["created_at"],
        ))
    return events


def last_seq(db, run_id):
    row = db.execute("SELECT COALESCE(MAX(seq), 0) FROM events WHERE run_id = ?", (run_id,)).fetchone()
    return row[0]
