## 1. Independent Dashboard and Backlog refresh

- [x] 1.1 Update each local Dashboard signal as its project, Run, overview, or quota response arrives, preserving generation fencing, cancellation, stale/offline state, and complete-refresh indication when other sources are still pending.
- [x] 1.2 Deduplicate equivalent in-flight Requests and Run queries by resource and project scope across full refresh, navigation, and SSE-triggered refresh; preserve distinct global and project-scoped Run projections.
- [x] 1.3 Add focused browser coverage for delayed/failed remote Requests, independent local rendering, and navigation deduplication; run `npm --prefix frontend run test:e2e -- dashboard-backlog-independent-refresh.spec.ts` against the served application and capture the source responses and observed request counts.

## 2. Shared GitHub API adapter session

- [x] 2.1 Resolve each project-bound API operation through its configured ticket or Git/PR connection; reuse API-process adapter sessions by `(project_id, credential_fingerprint)` for `project_app`, keep `environment_app` separate, and evict only fingerprints no longer referenced by either active project connection. Require every operation to acquire/release a registry lease (`finally`); retire entries from new lookups immediately and close clients only after their lease count reaches zero, including process shutdown.
- [x] 2.2 Add focused coverage for token reuse, expiry refresh, concurrent use, credential rotation during an in-flight operation, lease release on success/error, deferred HTTP-client closure, shutdown drain, stale-entry eviction, and cross-project/environment isolation; run `pytest tests/test_project_connection_adapter_cache.py` and record each token exchange and authenticated operation result.
- [x] 2.3 Verify repeated read-only operations through a configured `project_app` connection against GitHub; capture the invocations and responses and confirm that a valid token is reused without another installation lookup or exchange.

## 3. Gate resolution at Run resumption

- [x] 3.1 Route every accepted gate response through the shared durable resume transition, including Scheduler-owned `DOC_CLOSING`; clear only the resolved active gate at the resumption claim, preserve its audit/idempotency record, and publish the existing post-commit Run transition.
- [x] 3.2 Add focused PostgreSQL/API coverage for gate resolution, rejected responses, idempotent replay, and a new gate raised during resumed work across the supported stages; run `pytest tests/test_human_gate_resume_projection.py tests/test_human_gate_current_payload_postgres_e2e.py`.
- [x] 3.3 Add focused served-browser coverage proving Dashboard and Trabajo actual hide the resolved gate when the authoritative same-Run projection resumes, retain a still-pending gate, and show a subsequent new gate; run `npm --prefix frontend run test:e2e -- human-gate-resume-projection.spec.ts` and capture the observed API/SSE responses and rendered states.
- [x] 3.4 Consult an explicit gate-type/validated-payload eligibility policy before auto-applying a single-option gate; fail closed to `NEEDS_HUMAN` when policy is missing, invalid, or requires human authorization/free text. Record eligible decisions in gate audit history and count them against existing attempt/retry limits, using existing escalation or fail-closed behavior when exhausted; test policy denial and repeated gates at the limit in `pytest tests/test_human_gate_resume_projection.py`.
