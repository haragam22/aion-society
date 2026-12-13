"""Single-event-loop fixtures. The kernel supplies the trusted scope and seed data."""
from hashlib import sha256
from uuid import uuid4

from storage.contracts import (
    ArtifactCreate, ArtifactRef, ContextTask, MemoryVersion, PromptBudget,
    PromptBundle, RunEvent, Scope, Transition,
)


class InMemoryStore:
    def __init__(self, scope: Scope, seeds: tuple[MemoryVersion, ...] = ()):
        self._scope = scope
        self._artifacts = {}
        self._events = []
        self._memories = {}
        for item in seeds:
            self._check(item)
            key = (item.memory_id, item.version)
            if key in self._memories:
                raise ValueError("duplicate_version")
            if item.status == "verified" and not item.verification:
                raise ValueError("missing_verification")
            self._memories[key] = item

    def _check(self, record):
        if record.project_id != self._scope.project_id or record.run_id != self._scope.run_id:
            raise PermissionError("denied")

    async def store(self, project_id: str, artifact_id: str, data: bytes,
                    media_type: str = "application/octet-stream") -> ArtifactRef:
        """Adapter for the existing worker's positional store call."""
        return await self.create(ArtifactCreate(
            project_id=project_id, artifact_id=artifact_id, data=data, media_type=media_type
        ))

    async def create(self, request: ArtifactCreate) -> ArtifactRef:
        if request.project_id != self._scope.project_id:
            raise PermissionError("denied")
        versions = self._artifacts.setdefault(request.artifact_id, [])
        ref = ArtifactRef(project_id=request.project_id, artifact_id=request.artifact_id,
                          version=len(versions) + 1, media_type=request.media_type,
                          digest=sha256(request.data).hexdigest())
        versions.append((ref, request.data))
        return ref

    def _resolve(self, ref):
        if ref.project_id != self._scope.project_id:
            raise PermissionError("denied")
        versions = self._artifacts.get(ref.artifact_id, ())
        if not 1 <= ref.version <= len(versions):
            raise LookupError("missing_version")
        stored, data = versions[ref.version - 1]
        if stored != ref:
            raise ValueError("reference_mismatch")
        return data

    async def read(self, ref: ArtifactRef, *, limit: int) -> bytes:
        data = self._resolve(ref)
        if limit < len(data):
            raise ValueError("resource_exhausted")
        return data

    @property
    def events(self):
        return tuple(self._events)

    def state(self, task_id):
        return next((e.state for e in reversed(self._events) if e.task_id == task_id), None)

    async def transition(self, change: Transition) -> RunEvent:
        self._check(change)
        for ref in change.refs:
            self._resolve(ref)
        if self.state(change.task_id) != change.previous_state:
            raise ValueError("state_conflict")
        event = RunEvent(**change.model_dump(), event_id=uuid4().hex,
                         sequence=len(self._events) + 1)
        # State is derived from this same append. No separate partial write.
        self._events.append(event)
        return event

    async def assemble(self, task: ContextTask, budget: PromptBudget) -> PromptBundle:
        self._check(task)
        excerpts = []
        for locator in task.evidence:
            data = self._resolve(locator.ref)
            if locator.ref.media_type.startswith("text/"):
                excerpts.append(data[:128].decode("utf-8", errors="replace"))
        for ref in task.memories:
            self._check(ref)
            item = self._memories[ref.memory_id, ref.version]
            if item.status in ("revoked", "stale"):
                raise PermissionError("denied")
            for locator in (item.source, *item.verification):
                self._resolve(locator.ref)
            for dependency in item.dependencies:
                self._check(dependency)
            excerpts.append(item.content[:128])

        # Count the serialized prompt payload, excluding accounting metadata.
        payload = task.model_dump()
        payload["excerpts"] = tuple(excerpts)
        bundle = PromptBundle(**payload, estimated_tokens=1,
                              uncertainty="byte estimate, provider overhead excluded")
        prompt = bundle.model_dump_json(exclude={"estimated_tokens", "uncertainty"})
        estimate = len(prompt.encode("utf-8"))
        if estimate + budget.output_tokens > budget.total_tokens:
            raise ValueError("budget_exhausted")
        return bundle.model_copy(update={"estimated_tokens": estimate})
