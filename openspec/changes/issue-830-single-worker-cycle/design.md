# Design

## Context

The scheduler CLI currently builds a coordinator in its polling transaction, while the API has a separate fresh-session worker in `minime.api.app`. The coordinator already owns native stage transitions, worktree identity, provider profiles, gates, PR actions, and Sync/Archive; this Change only needs to unify the delivery boundary around that existing authority.

## Goals / Non-Goals

**Goals:**

- Give scheduler and API deliveries one worker construction path with a fresh PostgreSQL session.
- Carry a durable `run_id` when a Run is already admitted, while preserving normal remote intake for a new selection.
- Keep the existing coordinator's native stage methods and effective Apply/Verify executor identity.
- Make worker outcomes explicit and redacted, and release the worker after a gate or wait.
- Verify one real scheduler-driven Run using an isolated database and controlled external CLI response.

**Non-Goals:**

- No new queue, scheduler, state machine, OpenSpec implementation, provider, database table, migration, or production configuration.
- No changes to gate policy, project rotation, quotas, Sync/Archive semantics, or the #829 implementation.
- No merge, deploy, issue activation, or paid-provider invocation.

## Decisions

1. **One service-level worker entry.** Add a small worker service that receives a project, optional target Run, request payload, database session factory, and adapter registry. It opens/owns the worker session, resolves the project binding and role profiles, constructs `NativeOrchestrationCoordinator`, executes once, persists the explicit result, and closes resources. This is preferred over importing FastAPI internals into the CLI or copying scheduler logic into the API.
2. **Scheduler delivers a target, not a coordinator.** The scheduler keeps selection, watchdog observation, gate-action lookup, and reservation ownership. It passes the selected Run ID and effective action context to the worker. Direct coordinator construction in the scheduler is removed so one delivery cannot accidentally execute in the scheduler's selection transaction.
3. **Existing durable identity is authoritative.** The worker passes `target_run_id` to the coordinator. The coordinator's existing re-entry and checkpoint logic remains responsible for stage selection, gates, worktree and candidate identity, and idempotency.
4. **Explicit result is observational.** The worker returns/records the existing `OrchestrationCoordinationResult` status and redacted message; it does not invent transitions or translate native OpenSpec outcomes into a parallel state model.
5. **Focused evidence before broad tests.** Add a non-skipped integration test for the scheduler-to-worker boundary with a controlled CLI executable and isolated PostgreSQL fixture. The test asserts worker entry, one Run identity, native stage invocation evidence, and terminal/gate outcomes. Full provider inference is not invoked.

## Risks / Trade-offs

- [Risk] Moving construction out of the scheduler can expose callers that relied on the scheduler's session. → Pass only durable IDs and reconstruct all dependencies in the worker session; add a boundary test.
- [Risk] A worker exception could leave a Run without an observable outcome. → Preserve the existing redacted exception recording and `run.failed` notification at the worker boundary.
- [Risk] Existing tests may patch the API-local worker helper. → Keep the API helper as a compatibility wrapper delegating to the shared service and update only focused tests.

## Migration Plan

No schema migration is required. Deploying the branch replaces the scheduler's direct construction path with the shared worker entry. Rollback is the normal Git revert of the branch; PostgreSQL Run records remain compatible because the existing fields and stage events are reused.
