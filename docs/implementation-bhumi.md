# Bhumi · Memory, context, persistence and artifacts

Advance independently when your local gate passes. Use contract fixtures for partner services that are still in development. Record the fixture and observed result. The team meets after Phases 3 and 6 for the joint exercises in [technical.md](technical.md).

## Phase 1 · Define persistence contracts

**Local gate passed 2026-12-13.** Python 3.13.17, `python -m pytest -q tests/test_storage_phase1.py` reported 3 passed. The fixture binds project research and run run-1, with two versions each of input and finding.

| Caller | Expected | Observed |
|---|---|---|
| Worker | Read v1 after v2, reject a foreign project | Returned original bytes, denied foreign reads and writes, rejected mismatched digest and oversize read |
| Kernel | Commit state and event together with v1 pinned | Ready and running produced sequences 1 and 2. A foreign reference and a conflicting retry added no event |
| Runtime | Resolve v1 evidence and memory within budget | Returned original and finding v1, accepted the exact boundary with 128 tokens reserved, blocked one token over, denied foreign scope |

See [contracts](../storage/contracts.py), [in-memory fixture](../storage/fixtures.py) and [caller examples](../tests/test_storage_phase1.py). One fixture instance represents one kernel-authorized run. Memory seeds are trusted test inputs. The fixture estimates one token per serialized UTF-8 byte and excludes provider overhead. Durable transactions and retrieval ranking remain in Phases 2 and 3.

**Prerequisites.** Read the release brief and shared contracts for your subsystem.

**Build.** Specify scope keys, memory versions, evidence locators, artifact refs, transaction boundary and prompt budgets. Supply in-memory fixtures.

**Local test.** Exercise transition/event, context and artifact lookup contracts with local callers.

**Local gate.** All three caller fixtures resolve the intended version and a foreign project lookup is denied.

## Phase 2 · Implement durable storage

**Prerequisites.** Your Phase 1 local gate passed.

**Build.** Create SQLite WAL migrations, short write transactions, outbox repositories, immutable artifact manifests and exact-ID/FTS5 retrieval.

**Local test.** Persist a two-step fixture, reopen the database and compare event order and artifact digests.

**Local gate.** Fresh install and reopen succeed. Readers cannot see staged artifacts or incomplete state/event pairs.

## Phase 3 · Assemble scoped context

**Prerequisites.** Your Phase 2 local gate passed.

**Build.** Implement memory kinds, provenance, verification checks, conflict/version history and task-specific prompt assembly. Reserve mandatory evidence and output capacity.

**Local test.** Assemble a bounded bundle, update a referenced artifact and check cache invalidation.

**Local gate.** Exact identifiers survive retrieval. Overflow blocks or splits work. Only dependent items become stale and cross-project cache reads fail.

## Team integration after Phase 3

Wait until all four backend owners close Phase 3. Run the shared coding, restart and denial exercises in [technical.md](technical.md). Start Phase 4 once the joint evidence passes.

## Phase 4 · Index paper evidence

**Prerequisites.** Team integration after Phase 3 passed.

**Build.** Store PDF and supplements, section/page/table/equation locators, dataset fingerprints, experiment outputs and report manifests. Record unreadable sections.

**Local test.** Trace a fixture metric to its paper locator and correct the source reference.

**Local gate.** Original versions remain inspectable, affected descendants require revalidation and verified findings have evidence.

## Phase 5 · Supply evidence APIs

**Prerequisites.** Your Phase 4 local gate passed.

**Build.** Implement scoped listing, version retrieval, bounded previews and bundle download behind Arpit’s endpoints.

**Local test.** Request past, revoked and foreign versions through the storage interface.

**Local gate.** Authorized versions match their digests. Revoked or foreign bytes and excerpts are inaccessible via search, cache and download.

## Phase 6 · Verify checkpoints and integrity

**Prerequisites.** Your Phase 5 local gate passed.

**Build.** Snapshot graph revisions, memory versions and manifests. Restore a logical checkpoint and reconcile orphaned staged bytes.

**Local test.** Interrupt publication and transaction commit independently and rerun retrieval after restart.

**Local gate.** Committed manifests resolve, incomplete writes remain invisible, replay is ordered and unrelated evidence retains its version.

## Team integration after Phase 6

Once all four backend owners close Phase 6, run the flagship, client handoff and release exercises in [technical.md](technical.md). Record the results together before release.
