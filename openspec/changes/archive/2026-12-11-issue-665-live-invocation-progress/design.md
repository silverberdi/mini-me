## Context

See `proposal.md` and the requirements in `specs/`. The watchdog endpoint already reads durable `orchestration_stage_events`; `STAGE_INVOCATION_STARTED` carries attempt and start information, while coordinator helpers can resolve a project role's configured provider and model. The current projection derives stage duration rather than identifying an unmatched invocation. Trabajo actual fetches watchdog data through its existing run refresh path.

## Goals / Non-Goals

**Goals:** Build the active invocation and recovery history from existing durable event records; preserve fail-closed behavior when the evidence is inconsistent; refresh the existing view as run events change.

**Non-Goals:** Add a database table, a polling service, a second supervision endpoint, provider telemetry that the coordinator cannot observe, or inferred progress percentages.

## Decisions

1. **Use the watchdog route as the sole API projection.** Extend its response with nullable `active_invocation` and `latest_worktree_recovery` fields. Query only the requested run's event repository, and keep the existing project/run ownership check. An additive response avoids another source of supervision state.

2. **Pair start and terminal events by attempt identity.** Build active candidates from `STAGE_INVOCATION_STARTED` records and their matching completion/abandonment records. Project an invocation only when there is exactly one unmatched start, the Run is active, and no human gate is pending. Missing or ambiguous attempt identity, multiple unmatched starts, or inconsistent evidence yields no active invocation. Use the persisted start timestamp; do not substitute the stage timestamp.

3. **Persist execution identity with the existing start event.** At each coordinator dispatch boundary, pass the semantic role and the resolved provider/model actually selected for that invocation into the existing start-event evidence. Reuse the same resolved profile values supplied to dispatch, including provider routing where the runner has already resolved it. Keep each field absent when not observable; never infer it from stage defaults or persist credentials, keys, or prompt content. Update recovery/restart start-event writers consistently when they reconstruct a real invocation.

4. **Keep recovery/remediation as separate history.** Select the newest event for the requested run from the existing worktree recovery/remediation event types, preserving its observed timestamp, type, and result fields. Do not turn recovery history into an active invocation or derive its result from a later stage state.

5. **Refresh from run updates and calculate elapsed time in the component.** Have Trabajo actual reload watchdog data when the selected Run's event-backed refresh changes, even if `updated_at` is unchanged. Render elapsed duration from the server-provided start timestamp and client clock, with a component-scoped timer that is stopped when the Run changes or the component is destroyed. Reuse the existing refresh/event mechanism; do not add a new backend polling loop.

6. **Keep the API additive and schema-free.** Existing clients may ignore the new nullable fields. Existing event JSON stores additional identity evidence, so no PostgreSQL migration is needed; test event projection and UI behavior using focused fixtures and the repository's existing PostgreSQL-backed test setup where required.

## Risks / Trade-offs

- [Legacy or recovery event sequences may have missing/mismatched attempt identifiers] → Fail closed and show no active invocation; retain recovery history separately.
- [Configured provider/model can differ from the runner's final route] → Capture the resolved invocation profile at dispatch and leave identity unavailable if the actual selection is not observable at that boundary.
- [A component timer can outlive a selected Run] → Scope and clean up the timer on Run change and component destruction; derive every displayed duration from the persisted start timestamp.
- [Existing clients may rely on the watchdog response shape] → Add optional fields without removing or renaming current fields.

## Migration Plan

No schema migration or production deployment is part of this Change. New start events carry optional identity fields; old events remain readable and render unavailable identity. Rollback consists of reverting the application code; persisted extra JSON fields are ignored by older readers.
