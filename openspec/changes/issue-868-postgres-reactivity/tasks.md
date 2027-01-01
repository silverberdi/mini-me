# Tasks

## 1. Baseline and ownership evidence

- [x] 1.1 Map every affected session/UoW boundary in `src/minime/db/session.py`, `src/minime/api/app.py`, scheduler, worker/coordinator, listener and SSE code; verify the map against focused source inspection and sanitized process/runtime traces.
- [x] 1.2 Add bounded lifecycle instrumentation for checkout/checkin, transaction duration, overflow/timeout and `idle in transaction`; verify with focused tests for `src/minime/db/session.py` and the affected API/worker modules that secrets and payloads are absent.
- [x] 1.3 Measure the isolated baseline with 0, 1 and 2 authorized independent projects, including success, failure, timeout and cancellation; verify PostgreSQL activity, locks, wait events, API latency and external-wait separation without invoking paid models.

## 2. Durable transaction and notification boundaries

- [x] 2.1 Refactor only the proven long-lived session/UoW paths so durable writes commit before external waits and all error/cancel paths close or return the checkout; verify focused transaction tests cover success, exception, timeout and cancellation.
- [x] 2.2 Preserve command locking, claims, fencing, FIFO, review request identity/reservations and external-effect reconciliation while changing boundaries; verify targeted concurrency/recovery tests for duplicate wake-up, stale completion, ambiguous outcome and a review partition recovered without red dispatch.
- [x] 2.3 Verify PostgreSQL post-commit NOTIFY and listener reconnection against an isolated real PostgreSQL database; run only the focused listener/reconciliation test file and demonstrate no second queue or durable source of truth.

## 3. Projection and PWA convergence

- [x] 3.1 Separate durable project/run state reads from GitHub/provider/quota/telemetry enrichment in the affected API projections while retaining GitHub as backlog authority; verify focused query-purity tests and a slow-enrichment test show state remains available with honest loading/error/stale fields and no stale backlog becomes a queue.
- [x] 3.2 Update `frontend/src/app/core/refresh.service.ts` and the dashboard projections to reconcile by project/run identity and durable monotonic version/sequence; verify targeted unit tests reject stale responses, client-clock ordering and cross-project mixing.
- [x] 3.3 Add one focused real-browser E2E spec for commit→NOTIFY→SSE→DOM, SSE reconnection and a legitimate Verify→Apply transition; execute only that spec through the configured staging E2E command and record p50/p95/conditions.

## 4. Closure evidence

- [x] 4.1 Compare isolated before/after measurements for checkout duration, transaction duration, pool availability, API state latency and commit→DOM latency; verify the report distinguishes observed evidence from missing instrumentation and does not claim an unproven cause. Staging baseline `9c2fa4c13b3ed9ab4108e6b417f783446ba3c68e` used the identical readiness barrier and fixtures: stable commit→DOM p50/p95 `1137/2185 ms`, listener-reconnect `442/2144 ms`; candidate `f3ad0029cd4a4329738e64a50db553c3e70fef7c` measured `538/1266 ms` and `593/1582 ms`. Comparable API health/state-read evidence is baseline `11.640/13.361` and `4.273/5.098 ms` versus candidate `3.526/4.404` and `1.384/1.799 ms`; pool availability ended at `0/0` in both validated flows. Checkout/transaction lifecycle timings were not emitted by the pre-change runtime, so no numeric before/after claim is made for those two fields; candidate-only instrumentation is retained as post-change evidence.
- [x] 4.2 Run the exact focused tests and OpenSpec strict validation for this Change; verify no pool/timeout/production/profile changes were introduced and preserve the candidate SHA and command outputs for review.
