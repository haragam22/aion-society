import json
import uuid

from core.contracts import Reservation, Resources

FIELDS = ["tokens", "cost_usd", "tool_calls", "worker_seconds"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS budgets (
    run_id TEXT PRIMARY KEY,
    limits TEXT NOT NULL,
    spent TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reservations (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    task_id TEXT,
    operation_key TEXT,
    amount TEXT NOT NULL,
    actual TEXT,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def open_budget(db, run_id, limits):
    db.execute(
        "INSERT INTO budgets VALUES (?, ?, ?)",
        (run_id, limits.model_dump_json(), Resources().model_dump_json()),
    )


def totals(db, run_id):
    row = db.execute("SELECT limits, spent FROM budgets WHERE run_id = ?", (run_id,)).fetchone()
    limits = json.loads(row["limits"])
    spent = json.loads(row["spent"])

    held = {}
    for name in FIELDS:
        held[name] = 0
    rows = db.execute("SELECT amount FROM reservations WHERE run_id = ? AND status = 'held'", (run_id,))
    for line in rows:
        amount = json.loads(line["amount"])
        for name in FIELDS:
            held[name] += amount[name]

    result = {"limit": {}, "spent": {}, "held": {}, "remaining": {}}
    for name in FIELDS:
        result["limit"][name] = limits[name]
        result["spent"][name] = spent[name]
        result["held"][name] = round(held[name], 6)
        result["remaining"][name] = round(limits[name] - spent[name] - held[name], 6)
    return result


def reserve(db, run_id, amount, now, task_id=None, operation_key=None):
    left = totals(db, run_id)["remaining"]
    for name in FIELDS:
        if getattr(amount, name) > left[name] + 1e-9:
            return None

    reservation = Reservation(
        id=uuid.uuid4().hex,
        run_id=run_id,
        task_id=task_id,
        operation_key=operation_key,
        amount=amount,
        status="held",
    )
    db.execute(
        "INSERT INTO reservations VALUES (?, ?, ?, ?, ?, NULL, 'held', ?)",
        (reservation.id, run_id, task_id, operation_key, amount.model_dump_json(), now.isoformat()),
    )
    return reservation


def settle(db, reservation_id, actual):
    row = db.execute("SELECT run_id, status FROM reservations WHERE id = ?", (reservation_id,)).fetchone()
    if row is None or row["status"] == "settled":
        return False

    budget = db.execute("SELECT spent FROM budgets WHERE run_id = ?", (row["run_id"],)).fetchone()
    spent = json.loads(budget["spent"])
    for name in FIELDS:
        spent[name] = round(spent[name] + getattr(actual, name), 6)

    db.execute("UPDATE budgets SET spent = ? WHERE run_id = ?", (json.dumps(spent), row["run_id"]))
    db.execute(
        "UPDATE reservations SET status = 'settled', actual = ? WHERE id = ?",
        (actual.model_dump_json(), reservation_id),
    )
    return True


def release(db, reservation_id):
    cursor = db.execute(
        "UPDATE reservations SET status = 'released' WHERE id = ? AND status = 'held'",
        (reservation_id,),
    )
    return cursor.rowcount == 1


def row_to_reservation(row):
    return Reservation(
        id=row["id"],
        run_id=row["run_id"],
        task_id=row["task_id"],
        operation_key=row["operation_key"],
        amount=Resources.model_validate_json(row["amount"]),
        status=row["status"],
    )


def get_reservation(db, reservation_id):
    row = db.execute("SELECT * FROM reservations WHERE id = ?", (reservation_id,)).fetchone()
    if row is None:
        return None
    return row_to_reservation(row)


def held_reservations(db, run_id):
    rows = db.execute("SELECT * FROM reservations WHERE run_id = ? AND status = 'held'", (run_id,))
    return [row_to_reservation(row) for row in rows]


def overage(amount, actual):
    over = []
    for name in FIELDS:
        if getattr(actual, name) > getattr(amount, name) + 1e-9:
            over.append(name)
    return over
