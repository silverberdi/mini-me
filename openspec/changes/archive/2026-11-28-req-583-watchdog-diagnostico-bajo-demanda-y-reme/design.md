# Design

## Context

See `proposal.md` and the four delta specs. The checkout already has one FastAPI route for Watchdog diagnosis in `src/minime/api/app.py`, `WatchdogObservationService`, `PostgresWatchdogRepository`, `notify_scheduler_wakeup`, durable `OperatorActionRecord` support, and the Angular supervision card in `trabajo-actual.component.ts`. The current passive default is written in `src/minime/db/models.py`, `src/minime/services/watchdog_repository.py`, the original Watchdog migration, and frontend defaults. Existing scheduler reconciliation and claim/fencing logic remain authoritative.

## Goals / Non-Goals

**Goals:**

- Make one explicit operator request force a current, evidence-bound Watchdog observation.
- Authorize only proven mechanical retry through the existing action, recovery, and scheduler authorities.
- Persist an auditable, idempotent result and project the exact outcome in the current UI.
- Version the reduced default without rewriting explicit configured thresholds or historical records.

**Non-Goals:**

- No second scheduler, recovery service, model/provider role, or autonomous GitHub action.
- No synthetic retry for review rejection, business decisions, ambiguous evidence, stale candidates, or unresolved conflicts.
- No unrestricted worktree cleanup, production deployment, scheduler restart, or migration of unrelated Watchdog behavior.

## Decisions

1. **Extend the existing route and service rather than add an endpoint family.** The current POST route and `WatchdogObservationService.observe` already own diagnosis; add an explicit request payload/force path and a structured result there. This preserves authentication, project/Run lookup, sanitization, and existing API consumers. A parallel endpoint or service was rejected because it would create competing diagnosis semantics.

2. **Keep deterministic authorization separate from diagnosis.** Observation may inspect process identity, activity, recovery hold, pause, review outcome, candidate, and gate evidence. Only the existing operator-action/recovery boundary can persist an accepted retry and wake the scheduler. Model or heuristic output remains advisory and cannot authorize mutation.

3. **Use one stable action identity for idempotency.** Derive the on-demand action key from project, Run, stage, candidate, and diagnosis/event identity; resolve an existing action before writing. PostgreSQL transaction boundaries and existing uniqueness/concurrency behavior remain the source of truth. No new action table or lifecycle state is introduced.

4. **Treat scheduler notification as a hint.** Call the existing `notify_scheduler_wakeup` only after the accepted action is committed. Repeated notifications are harmless because the next scheduler cycle rechecks claims, fencing, candidate, gate, and action idempotency. A notification failure must leave the accepted durable action visible for ordinary polling/reconciliation.

5. **Version defaults conservatively.** Add a new Alembic revision that changes the singleton row/server default to 3 and update the SQLAlchemy/repository fallback. Existing explicit values, including 15, remain unchanged. The migration must be reversible without deleting diagnoses, interventions, operator actions, or run history.

6. **Project server truth, not optimistic UI state.** The Angular card renders pending/accepted/running/completed/error and the exact sanitized non-recoverable reason from the response. It may refresh the run timeline after acceptance but cannot label the Run resumed until persisted action/result data confirms it.

7. **Retire only superseded duplicate behavior.** During implementation, inventory every caller of the route, observation, retry creation, and scheduler wake-up. Remove a path only if it duplicates this flow and its consumers are migrated; retain historical persistence and the canonical passive observer.

## Risks / Trade-offs

- [A forced request could be used to bypass safety checks] → Revalidate current identities and route every mutation through the existing claim/fencing/action authority; fail closed on any mismatch.
- [A wake-up can arrive before an external process finishes] → Persist the action before notification and let the scheduler reconcile durable truth rather than dispatching directly.
- [Changing the default can alter operator expectations] → Preserve explicit settings and expose the returned effective threshold; test both 3-minute default and explicit 15-minute passive configuration.
- [The UI may show a transient accepted state] → Label accepted as accepted, not resumed; only show automatic resumption after observable persisted result data.
- [Existing tests use in-memory fakes or historical 15-minute fixtures] → Keep fixtures that intentionally set 15, add focused default assertions, and require PostgreSQL/API/browser evidence for the new integration.

## Migration Plan

1. Add service/API/action changes and the focused unit/API tests while retaining existing response compatibility where possible.
2. Add the Alembic revision for the 3-minute default; update model and repository fallback and verify a fresh/default configuration plus an existing explicit setting.
3. Update the Angular component and add a Playwright scenario using the existing isolated Watchdog fixture to observe the button, API result, and precise outcome.
4. Run the bounded backend tests, frontend tests/build, and the specific browser spec; capture observable request, persistence, scheduler wake-up, and rendered result evidence.
5. Roll back application code and the new revision if needed while retaining durable diagnosis/action history; do not downgrade or delete prior Watchdog records as part of application rollback.

## Open Questions

None. The remaining details are implementation-level and are constrained by the existing authorities and fixtures.
