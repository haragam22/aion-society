import uuid
from datetime import timedelta

from core import budget_manager, event_bus, run_manager, task_manager
from core.contracts import Approval, ErrorCode, KernelError, Resources, RunStatus, TaskStatus
from execution.contracts import Grant

TOOL_PERMISSION = "execute.reviewed"
GRANT_SECONDS = 120

SCHEMA = """
CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    operation_key TEXT NOT NULL,
    capability TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    status TEXT NOT NULL,
    approved_by TEXT,
    expires_at TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS grants (
    project_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    operation_key TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    reservation_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (project_id, run_id, operation_key)
);
"""


def refuse(db, run, request, now, code, detail, retryable=False):
    error = KernelError(code=code, retryable=retryable, operation_id=request.operation_key, detail=detail)
    event_bus.publish(db, run.id, "action.denied", request.agent_id, now, task_id=request.task_id,
                      data={"capability": request.capability, "error": error.model_dump(mode="json")})
    return error


def row_to_approval(row):
    return Approval(
        id=row["id"],
        run_id=row["run_id"],
        task_id=row["task_id"],
        operation_key=row["operation_key"],
        capability=row["capability"],
        request_digest=row["request_digest"],
        status=row["status"],
        approved_by=row["approved_by"],
        expires_at=row["expires_at"],
    )


def valid_approval(db, run_id, digest, now):
    rows = db.execute(
        "SELECT * FROM approvals WHERE run_id = ? AND request_digest = ? AND status = 'approved'",
        (run_id, digest),
    ).fetchall()
    for row in rows:
        approval = row_to_approval(row)
        if approval.expires_at is not None and approval.expires_at > now:
            return approval
    return None


def ask_for_approval(db, run, request, digest, now):
    row = db.execute(
        "SELECT id FROM approvals WHERE run_id = ? AND request_digest = ? AND status = 'pending'",
        (run.id, digest),
    ).fetchone()
    if row is not None:
        return row["id"]

    approval_id = uuid.uuid4().hex
    db.execute(
        "INSERT INTO approvals VALUES (?, ?, ?, ?, ?, ?, 'pending', NULL, NULL, ?)",
        (approval_id, run.id, request.task_id, request.operation_key, request.capability, digest, now.isoformat()),
    )
    event_bus.publish(db, run.id, "approval.requested", "kernel", now, task_id=request.task_id,
                      data={"approval_id": approval_id, "capability": request.capability,
                            "operation_key": request.operation_key, "request_digest": digest})
    return approval_id


def authorize(db, request, now):
    run = run_manager.get_run(db, request.run_id)
    if run is None or run.project_id != request.project_id:
        return KernelError(code=ErrorCode.DENIED, operation_id=request.operation_key,
                           detail="run not found in this project")
    if request.input_ref.project_id != request.project_id:
        return refuse(db, run, request, now, ErrorCode.DENIED, "input belongs to another project")
    if run.status == RunStatus.CANCELLED:
        return refuse(db, run, request, now, ErrorCode.CANCELLED, "run was cancelled")
    if run.status != RunStatus.RUNNING:
        paused = run.status == RunStatus.PAUSED
        return refuse(db, run, request, now, ErrorCode.DENIED, f"run is {run.status.value}", retryable=paused)

    task = task_manager.get_task(db, run.id, request.task_id)
    if task is None or task.status != TaskStatus.RUNNING or task.lease_owner != request.agent_id:
        return refuse(db, run, request, now, ErrorCode.DENIED, "task is not leased to this agent")
    if task.lease_until is None or task.lease_until <= now:
        return refuse(db, run, request, now, ErrorCode.DENIED, "task lease expired", retryable=True)
    if request.capability not in run.allowed_tools or request.capability != task.capability:
        return refuse(db, run, request, now, ErrorCode.DENIED, "capability not allowed for this task")

    digest = request.fingerprint()
    existing = db.execute(
        "SELECT request_digest, reservation_id FROM grants WHERE project_id = ? AND run_id = ? AND operation_key = ?",
        (run.project_id, run.id, request.operation_key),
    ).fetchone()
    if existing is not None and existing["request_digest"] != digest:
        return refuse(db, run, request, now, ErrorCode.DENIED, "operation key already used for another request")

    expires_at = now + timedelta(seconds=GRANT_SECONDS)
    if request.capability in run.require_approval:
        approval = valid_approval(db, run.id, digest, now)
        if approval is None:
            ask_for_approval(db, run, request, digest, now)
            return refuse(db, run, request, now, ErrorCode.APPROVAL_REQUIRED,
                          "action needs a valid approval", retryable=True)
        if approval.expires_at < expires_at:
            expires_at = approval.expires_at

    if existing is not None:
        reservation_id = existing["reservation_id"]
    else:
        reservation = budget_manager.reserve(db, run.id, run.tool_cost, now,
                                             task_id=task.id, operation_key=request.operation_key)
        if reservation is None:
            return refuse(db, run, request, now, ErrorCode.BUDGET_EXHAUSTED, "not enough budget for this action")
        reservation_id = reservation.id
        db.execute(
            "INSERT INTO grants VALUES (?, ?, ?, ?, ?, ?)",
            (run.project_id, run.id, request.operation_key, digest, reservation_id, now.isoformat()),
        )
        event_bus.publish(db, run.id, "action.granted", request.agent_id, now, task_id=task.id,
                          data={"capability": request.capability, "operation_key": request.operation_key,
                                "reservation_id": reservation_id})

    return Grant(request_digest=digest, permission=TOOL_PERMISSION,
                 reservation_id=reservation_id, expires_at=expires_at)


def approve(db, run_id, approval_id, approved_by, now, ttl_seconds):
    row = db.execute("SELECT * FROM approvals WHERE id = ? AND run_id = ?", (approval_id, run_id)).fetchone()
    if row is None or row["status"] != "pending":
        return None
    expires_at = now + timedelta(seconds=ttl_seconds)
    db.execute(
        "UPDATE approvals SET status = 'approved', approved_by = ?, expires_at = ? WHERE id = ?",
        (approved_by, expires_at.isoformat(), approval_id),
    )
    event_bus.publish(db, run_id, "approval.granted", approved_by, now, task_id=row["task_id"],
                      data={"approval_id": approval_id, "expires_at": expires_at.isoformat()})
    row = db.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
    return row_to_approval(row)


def list_approvals(db, run_id):
    rows = db.execute("SELECT * FROM approvals WHERE run_id = ? ORDER BY created_at", (run_id,)).fetchall()
    return [row_to_approval(row) for row in rows]


def reconcile(db, request, result, now):
    if result.operation_key != request.operation_key:
        raise ValueError("result does not belong to this request")

    grant = db.execute(
        "SELECT request_digest, reservation_id FROM grants WHERE project_id = ? AND run_id = ? AND operation_key = ?",
        (request.project_id, request.run_id, request.operation_key),
    ).fetchone()
    if grant is None or grant["request_digest"] != request.fingerprint():
        return False

    actual = Resources(tool_calls=1, worker_seconds=result.usage.elapsed_seconds)
    if not budget_manager.settle(db, grant["reservation_id"], actual):
        return False

    reservation = budget_manager.get_reservation(db, grant["reservation_id"])
    event_bus.publish(db, request.run_id, "action.settled", request.agent_id, now, task_id=request.task_id,
                      data={"operation_key": request.operation_key,
                            "execution_id": result.execution_id,
                            "status": result.status,
                            "exit_code": result.exit_code,
                            "log_ref": result.log_ref.model_dump(mode="json"),
                            "charged": actual.model_dump(mode="json")})
    over = budget_manager.overage(reservation.amount, actual)
    if over:
        event_bus.publish(db, request.run_id, "budget.overage", "kernel", now, task_id=request.task_id,
                          data={"fields": over, "operation_key": request.operation_key})
    return True


def mark_uncertain(db, request, detail, now):
    task = task_manager.get_task(db, request.run_id, request.task_id)
    if task is None:
        return None
    error = KernelError(code=ErrorCode.UNCERTAIN_OUTCOME, operation_id=request.operation_key, detail=detail)
    task_manager.update_task(db, task.run_id, task.id, status=TaskStatus.BLOCKED, reason=error.code.value,
                             lease_owner=None, lease_until=None)
    event_bus.publish(db, task.run_id, "action.uncertain", "kernel", now, task_id=task.id,
                      data={"error": error.model_dump(mode="json")})
    return error
