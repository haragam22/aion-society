# Project decision log

Every contributor, human or agent, records project decisions here when making them. Include choices made while implementing, testing or changing a plan. A person recording someone else's decision names both the decision-maker and the recorder. For an agent, use its name and task or PR reference so the next contributor can find the context.

## How to add an entry

Append a row with the next available ID. Record the date, who made the choice, what they chose, why, and which interfaces, owners or evidence it affects. Use **Proposed** for a recommendation awaiting a decision and **Adopted** once the responsible person or authorized agent makes the choice. When a choice changes, append a new entry referencing the earlier ID and mark the older entry **Superseded by** that ID. Keep its original wording. Update the affected plan, schema or fixture in the same change.

For a shared contract change, identify the producer and affected consumers, update the schema and success/failure examples together, and request review from those consumers. This fits within the existing phase schedule. For a decision made during an AION run, keep run-specific data in the scoped audit trail. If the choice changes the project, add an entry here with the permitted evidence reference. Keep credentials and private inputs in their designated stores.

## Recorded decisions

The initial entries were recorded by Codex on 2026-12-09. “Planning baseline” identifies a choice carried over from the source documents into the implementation plan. It does not imply a separate team vote.

| ID | Date | Decision-maker or source | Status | Decision and reason | Affected work or evidence |
|---|---|---|---|---|---|
| D001 | 2026-12-09 | Project owner | Adopted | Arpit owns orchestration and API, Ansh owns runtime, Bhumi owns memory and storage, and Haragam owns execution and validation. A separate member builds the frontend. | Four individual plans and the [API handoff](technical.md#api-handoff). |
| D002 | 2026-12-09 | Project owner specified cadence, Codex selected milestones | Adopted | Each person advances on local gates. Integrate when all four finish Phase 3 and again when all four finish Phase 6 so parallel work can proceed between sessions. | [Joint exercises](technical.md#shared-integration-checkpoints). |
| D003 | 2026-12-09 | Architecture and team division | Planning baseline | Use one modular Python backend, typed async interfaces, SQLite WAL and versioned local artifacts. This supports a single-node demo and preserves subsystem boundaries. | [Deployment and ownership](technical.md#deployment-and-ownership). |
| D004 | 2026-12-09 | Architecture and release plan | Planning baseline | Deliver one bounded paper reproduction and one coding fixture. The paper tests evidence-backed execution and the coding fixture tests reuse of the kernel. | [Release scope](idea.md). |
| D005 | 2026-12-09 | Project owner | Adopted | Keep person and agent decisions in this file and document data movement in a separate flow reference. | [Project data flow](flow.md). |
| D006 | 2026-12-12 | Codex, Haragam Phase 1 | Adopted | Bind the kernel grant to the canonical request digest, permission, reservation and expiry. Exclude attempt number from the digest so a retry retains its operation identity. | [Phase evidence](implementation-haragam.md). |
| D007 | 2026-12-12 | Codex, Haragam Phase 2 | Adopted | Resolve the trusted local Alpine image to its immutable image ID at registry startup. Reviewed shell programs are installed by the application and receive scoped artifact bytes on stdin. The local worker ceiling is 0.5 CPU, 64 MiB memory and a 1 MiB workspace. | [Phase evidence](implementation-haragam.md). |
| D008 | 2026-12-12 | Codex, Haragam Phase 3 | Adopted | Use a SQLite operation claim before execution and retain uncertain claims for reconciliation. Select Anscombe’s four x means as the first CPU paper fixture, with a versioned input and exact arithmetic. | [Phase evidence](implementation-haragam.md). |

| D009 | 2026-12-13 | Codex, Bhumi Phase 1 | Adopted | Bind each local fixture to a trusted run, derive state from the event append and reuse the worker's ArtifactRef to test isolation and atomic visibility without SQLite. Use a deterministic UTF-8 byte estimate until model-specific accounting is available. | [Local caller tests](../tests/test_storage_phase1.py) and [phase evidence](implementation-bhumi.md). |

## Decisions still needed

| Decision | Owner | Needed by | Evidence to capture when decided |
|---|---|---|---|
| Deployment environment and numeric resource/spending limits | Arpit | Phase 2 | Worker environment, units, caps and budget-exhaustion fixture. |
| Native model provider and model ID | Ansh with Arpit | First live model call | Model capability, availability and cost assumptions. Record credential availability only. |
| Benchmark workloads and quality criteria | Arpit with Ansh and Haragam | Before collecting benchmark measurements | Versioned fixtures, quality rubric and agreed comparison conditions. |

When an open item closes, append its decision to the log and replace the open item with a reference to that entry.
