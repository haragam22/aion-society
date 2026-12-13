from enum import Enum
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from execution.contracts import ArtifactRef, Id


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal[1] = 1


class RunStatus(str, Enum):
    RUNNING = "running"
    PAUSED = "paused"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class TaskStatus(str, Enum):
    PENDING = "pending"
    READY = "ready"
    RUNNING = "running"
    VALIDATING = "validating"
    SUCCEEDED = "succeeded"
    BLOCKED = "blocked"
    RETRYABLE = "retryable"
    FAILED = "failed"
    CANCELLED = "cancelled"
    STALE = "stale"


class ErrorCode(str, Enum):
    INVALID_INPUT = "invalid_input"
    DENIED = "denied"
    APPROVAL_REQUIRED = "approval_required"
    BUDGET_EXHAUSTED = "budget_exhausted"
    PROVIDER_FAILURE = "provider_failure"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"
    RESOURCE_EXHAUSTED = "resource_exhausted"
    UNCERTAIN_OUTCOME = "uncertain_outcome"


class KernelError(Contract):
    code: ErrorCode
    retryable: bool = False
    operation_id: str | None = None
    detail: str = Field(default="", max_length=500)


class Resources(Contract):
    tokens: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    worker_seconds: float = Field(default=0, ge=0)


class TaskSpec(Contract):
    id: Id
    role: Id
    objective: str = ""
    capability: str | None = None
    dependencies: tuple[Id, ...] = ()
    input_refs: tuple[ArtifactRef, ...] = ()
    expected_outputs: tuple[str, ...] = ()
    checks: tuple[str, ...] = ()
    risk: Literal["low", "medium", "high"] = "low"
    attempt_limit: int = Field(default=2, ge=1, le=5)
    estimate: Resources = Resources()


class Task(TaskSpec):
    run_id: Id
    status: TaskStatus
    attempt: int = 0
    lease_owner: str | None = None
    lease_until: AwareDatetime | None = None
    reservation_id: str | None = None
    outputs: tuple[ArtifactRef, ...] = ()
    reason: str | None = None


class CreateRun(Contract):
    profile: Id
    objective: str
    budget: Resources
    max_parallel: int = Field(default=2, ge=1, le=8)
    require_approval: tuple[str, ...] = ()
    tasks: tuple[TaskSpec, ...] = ()


class Run(Contract):
    id: Id
    project_id: Id
    profile: Id
    objective: str
    status: RunStatus
    reason: str | None = None
    max_parallel: int
    allowed_tools: tuple[str, ...] = ()
    require_approval: tuple[str, ...] = ()
    tool_cost: Resources
    created_at: AwareDatetime


class AgentRequest(Contract):
    project_id: Id
    run_id: Id
    task_id: Id
    attempt: int = Field(ge=1)
    agent_id: Id
    role: Id
    objective: str
    capabilities: tuple[str, ...] = ()
    dependency_ids: tuple[Id, ...] = ()
    input_refs: tuple[ArtifactRef, ...] = ()
    expected_outputs: tuple[str, ...] = ()
    checks: tuple[str, ...] = ()
    risk: Literal["low", "medium", "high"] = "low"
    attempt_limit: int = Field(ge=1)
    reservation_id: Id
    deadline: AwareDatetime


class AgentResponse(Contract):
    run_id: Id
    task_id: Id
    attempt: int = Field(ge=1)
    reservation_id: Id
    status: Literal["succeeded", "failed", "blocked"]
    outputs: tuple[ArtifactRef, ...] = ()
    model: str = ""
    usage: Resources | None = None
    error: KernelError | None = None


class RunEvent(Contract):
    event_id: Id
    run_id: Id
    seq: int = Field(ge=1)
    type: Id
    task_id: str | None = None
    actor: Id
    data: dict[str, Any] = {}
    created_at: AwareDatetime


class Reservation(Contract):
    id: Id
    run_id: Id
    task_id: str | None = None
    operation_key: str | None = None
    amount: Resources
    status: Literal["held", "settled", "released"]


class Approval(Contract):
    id: Id
    run_id: Id
    task_id: Id
    operation_key: Id
    capability: Id
    request_digest: str
    status: Literal["pending", "approved"]
    approved_by: str | None = None
    expires_at: AwareDatetime | None = None
