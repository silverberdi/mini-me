# Tasks

## 1. Durable dispatch identity and sequential admission

- [x] 1.1 Map the existing Run, stage-event, recovery-claim and external-attempt records for the `run/etapa/generación/candidato` identity, add only the minimal reversible migration/nullable compatibility field proven necessary, and verify it with the targeted PostgreSQL persistence test `pytest tests/test_issue_753_durable_sequential_dispatch.py -q`.
- [x] 1.2 Implement the atomic stage take with FIFO selection, global sequential exclusion, owner/fencing identity and idempotent duplicate handling; verify with the same targeted test that two PostgreSQL sessions produce one effective dispatch and one durable wait.
- [x] 1.3 Split the planner handoff from slow native execution on every execution path, including requests without `target_run_id`, while preserving the existing OpenSpec coordinator/runner contract and remove only the local worker-limit path that contradicts the global sequential authority; verify that the targeted test observes a committed dispatch intent before the executor call and no second stage starts.

## 2. Fenced completion and recovery

- [x] 2.1 Apply fenced compare-and-swap checks to heartbeat, completion, release and late-result handling, including monotonic attempt/result evidence and durable attempt increments; verify stale-owner rejection, heartbeat renewal and current-owner completion in `pytest tests/test_issue_753_durable_sequential_dispatch.py -q`.
- [x] 2.2 Make startup and periodic reconciliation rediscover pending stage dispatches and waiting stages from PostgreSQL in FIFO order, prove process absence before abandoning an attempt, and preserve fail-closed behavior for live/unknown ownership; verify restart, capacity release, duplicate-cycle and indeterminate-owner scenarios in `pytest tests/test_issue_753_durable_sequential_dispatch.py -q`.
- [x] 2.3 Reconcile confirmed external effects before any successor dispatch and persist an explicit ambiguous outcome when provider acceptance cannot be determined; verify recovery ordering, no automatic replay and retained remote/evidence references in `pytest tests/test_issue_753_durable_sequential_dispatch.py -q` without invoking billable providers.

## 3. Wake-up and API/PWA projection

- [x] 3.1 Keep PostgreSQL `NOTIFY` as a post-commit hint only, coalesce duplicate wake-ups, and reconcile from durable state after listener reconnect or a missed notification; verify real commit/rollback, listener reconnect and authoritative resync behavior with `pytest tests/test_issue_753_durable_sequential_dispatch.py -q`.
- [x] 3.2 Extend the existing Run supervision response and PWA current-work projection to show persisted dispatch wait, active execution, recovery, reconciliation or human decision only when evidence exists, with unavailable fields left unavailable; verify the scoped API projection with `pytest tests/test_issue_753_durable_sequential_dispatch.py -q`.
- [x] 3.3 Preserve the installed SSE reconnect lifecycle and prove that the selected Run rehydrates from the authoritative API, including the durable dispatch projection, without a fictitious agent/timer; verify only the affected browser spec with `npm --prefix frontend run test:e2e -- e2e/run-event-reconnect.spec.ts`.

## 4. Targeted integration evidence

- [x] 4.1 Exercise the real local/private PostgreSQL end-to-end path for simultaneous contention, executor crash, heartbeat/fencing, waiting-stage rediscovery, late completion, ambiguous external outcome, commit/rollback wake-up and current-work projection; verify only `pytest tests/test_issue_753_durable_sequential_dispatch.py -q` and record observable database/API effects, not simulated success messages.
- [x] 4.2 Re-run the affected reconnection browser spec after the backend integration evidence is present, assert the durable dispatch projection after reconnect, and verify only `npm --prefix frontend run test:e2e -- e2e/run-event-reconnect.spec.ts`; do not run a repository-wide test suite or make billable provider calls.

## 5. Verify correction loop

- [x] 5.1 Add a durable single-stage handoff for every request path and prove that slow native execution cannot bypass admission or start a second stage in the same planner cycle.
- [x] 5.2 Add heartbeat renewal, durable successor attempt numbering and fencing checks around every authoritative Run mutation; prove late-owner rejection after an executor interruption.
- [x] 5.3 Rediscover `DISPATCH_WAITING` work in FIFO order when capacity becomes available and reconcile external effects before successor delivery, preserving confirmed references and ambiguous outcomes.
- [x] 5.4 Replace synthetic notification-only coverage with PostgreSQL commit/rollback, reconnect and lost-wake-up integration evidence; extend the browser assertion to the durable dispatch projection.
- [x] 5.5 Re-run the scoped PostgreSQL suite, affected browser spec and native Verify against the new immutable candidate SHA; do not run full-repository suites or billable providers.

## 6. Per-project parallel dispatch correction

- [x] 6.1 Replace the global sequential claim/FIFO authority with project-scoped admission identity and preserve the configured single-active-run rule within each project; add a negative test proving a second Run of one project waits.
- [x] 6.2 Permit independent projects to dispatch concurrently without sharing a FIFO lock; prove with PostgreSQL sessions that project A running does not block eligible work in projects B and C.
- [x] 6.3 Preserve the first durable FIFO position for a project/run/stage/generation/candidate when `DISPATCH_WAITING` is reobserved after duplicate notifications or restart; prove `A1, A2` remains ordered `A1, A2`.
- [x] 6.4 Keep shared-resource quotas and configurable sequential fallback outside #753; verify that project FIFO has no global-capacity authority or hidden fallback.
- [x] 6.5 Update scheduler, API, recovery and projection callers to use project-scoped admission without reimplementing OpenSpec workflows; verify targeted PostgreSQL tests for cross-project parallelism, same-project exclusion and recovery.
- [x] 6.6 Re-run native OpenSpec Verify against the revised candidate and record the exact SHA; do not start Apply, scheduler, deployment or billable provider calls as part of this planning update.
- [x] 6.7 Add the explicit delta for `transaction-and-concurrency-contract`: project-scoped FIFO and one active Run per project, while explicitly excluding shared-resource quotas and configurable sequential fallback from #753.
- [x] 6.8 Add the negative and positive manual-gate recovery cases: persist an accepted response during project-capacity `WAIT`, resume it exactly once after restart/capacity release without another POST, and reject it when Run/gate/candidate/fingerprint changed.
- [x] 6.9 Record the #753/#754/#798 boundary in proposal and design; do not add a second admission authority, dashboard implementation, shared quota or configurable fallback.
- [x] 6.10 Recover an accepted RETRY from PostgreSQL through the real reconciliation loop and worker/coordinator path after a lost notification, persist the terminal result, and prove a second sweep performs no invocation or overwrite with `pytest tests/test_human_gate_current_payload_postgres_e2e.py::test_reconciliation_rediscovers_retry_and_delivers_without_injected_lease -q`.
