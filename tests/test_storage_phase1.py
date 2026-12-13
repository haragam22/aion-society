"""Executable v1 examples for the worker, kernel and runtime."""
import asyncio
from hashlib import sha256

import pytest

from storage.contracts import (
    ArtifactRef, ContextTask, EvidenceLocator, MemoryRef, MemoryVersion,
    PromptBudget, Scope, Transition,
)
from storage.fixtures import InMemoryStore

SCOPE = Scope(project_id="research", run_id="run-1")
OLD = ArtifactRef(project_id="research", artifact_id="input", version=1,
                  digest=sha256(b"original").hexdigest(), media_type="text/plain")
FOREIGN = OLD.model_copy(update={"project_id": "other"})
SOURCE = EvidenceLocator(ref=OLD, location="line 1")


@pytest.fixture
def store():
    seeds = tuple(MemoryVersion(
        **SCOPE.model_dump(), memory_id="finding", version=v, kind="semantic",
        status="candidate", author="agent", created_at="2026-12-13T00:00:00Z",
        source=SOURCE, content=f"finding v{v}",
    ) for v in (1, 2))
    db = InMemoryStore(SCOPE, seeds)
    assert asyncio.run(db.store("research", "input", b"original", "text/plain")) == OLD
    asyncio.run(db.store("research", "input", b"new", "text/plain"))
    return db


def test_worker_exact_version(store):
    assert asyncio.run(store.read(OLD, limit=8)) == b"original"
    log = asyncio.run(store.store("research", "execution", b"2\n"))
    assert asyncio.run(store.read(log, limit=4096)) == b"2\n"
    with pytest.raises(ValueError, match="reference_mismatch"):
        asyncio.run(store.read(OLD.model_copy(update={"version": 2}), limit=8))
    with pytest.raises(ValueError, match="resource_exhausted"):
        asyncio.run(store.read(OLD, limit=7))
    with pytest.raises(PermissionError):
        asyncio.run(store.read(FOREIGN, limit=8))
    with pytest.raises(PermissionError):
        asyncio.run(store.store("other", "input", b"data"))


def test_kernel_state_and_event(store):
    change = Transition(**SCOPE.model_dump(), task_id="t", actor="kernel",
                        recipients=("agent",), previous_state=None, state="ready", refs=(OLD,))
    first = asyncio.run(store.transition(change))
    assert first.refs == (OLD,)
    running = change.model_copy(update={"previous_state": "ready", "state": "running"})
    with pytest.raises(PermissionError):
        asyncio.run(store.transition(running.model_copy(update={"refs": (FOREIGN,)})))
    assert store.state("t") == "ready" and store.events == (first,)
    asyncio.run(store.transition(running))
    with pytest.raises(ValueError, match="state_conflict"):
        asyncio.run(store.transition(running))
    assert store.state("t") == "running"
    assert [e.sequence for e in store.events] == [1, 2]


def test_runtime_pinned_context_and_reservation(store):
    ref = MemoryRef(**SCOPE.model_dump(), memory_id="finding", version=1)
    task = ContextTask(**SCOPE.model_dump(), task_id="t", policy="cite sources",
                       output_schema="number", evidence=(SOURCE,), memories=(ref,),
                       recent_deltas=("input updated",))
    budget = PromptBudget(total_tokens=2048, output_tokens=128)
    bundle = asyncio.run(store.assemble(task, budget))
    assert bundle.excerpts == ("original", "finding v1")
    assert bundle.evidence == (SOURCE,) and bundle.memories == (ref,)
    boundary = bundle.estimated_tokens + budget.output_tokens
    assert boundary <= budget.total_tokens
    assert asyncio.run(store.assemble(task, budget.model_copy(update={"total_tokens": boundary}))) == bundle
    with pytest.raises(ValueError, match="budget_exhausted"):
        asyncio.run(store.assemble(task, budget.model_copy(update={"total_tokens": boundary - 1})))
    for update in ({"run_id": "other"}, {"project_id": "other"},
                   {"evidence": (EvidenceLocator(ref=FOREIGN, location="line 1"),)}):
        with pytest.raises(PermissionError):
            asyncio.run(store.assemble(task.model_copy(update=update), budget))
