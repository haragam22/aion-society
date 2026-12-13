"""Version-one persistence contracts shared by the local callers."""
from typing import Literal

from pydantic import AwareDatetime, Field, PositiveInt

from execution.contracts import ArtifactRef, Contract, Id


class Scope(Contract):
    project_id: Id
    run_id: Id


class ArtifactCreate(Contract):
    project_id: Id
    artifact_id: Id
    data: bytes
    media_type: Id = "application/octet-stream"


class EvidenceLocator(Contract):
    ref: ArtifactRef
    location: Id  # e.g. "page 4, table 1" or "rows 2-12"


class MemoryRef(Scope):
    memory_id: Id
    version: PositiveInt


class MemoryVersion(MemoryRef):
    kind: Literal["working", "episodic", "semantic", "procedural"]
    status: Literal["candidate", "verified", "disputed", "stale", "revoked"]
    author: Id
    created_at: AwareDatetime
    content: str = Field(min_length=1)
    source: EvidenceLocator
    verification: tuple[EvidenceLocator, ...] = ()
    dependencies: tuple[MemoryRef, ...] = ()


class Transition(Scope):
    task_id: Id
    actor: Id
    recipients: tuple[Id, ...] = Field(min_length=1)
    previous_state: Id | None
    state: Id
    refs: tuple[ArtifactRef, ...] = ()


class RunEvent(Transition):
    event_id: Id
    sequence: PositiveInt
    type: Literal["task.transition"] = "task.transition"


class ContextTask(Scope):
    task_id: Id
    policy: str = Field(min_length=1)
    output_schema: str = Field(min_length=1)
    evidence: tuple[EvidenceLocator, ...]
    memories: tuple[MemoryRef, ...] = ()
    recent_deltas: tuple[str, ...] = ()


class PromptBudget(Contract):
    total_tokens: PositiveInt
    output_tokens: PositiveInt


class PromptBundle(ContextTask):
    excerpts: tuple[str, ...]
    estimated_tokens: PositiveInt
    uncertainty: Literal["byte estimate, provider overhead excluded"]
