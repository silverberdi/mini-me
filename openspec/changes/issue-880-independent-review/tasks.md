# Tasks

## 1. Durable review identity and recovery

- [x] 1.1 Map existing review dispatch, claim, fence, attempt, generation and provider-evidence records; implement the smallest durable identity extension and verify with focused PostgreSQL tests for duplicate wake-ups and candidate-bound requests.
- [x] 1.2 Reconcile recoverable, failed and ambiguous review attempts before retrying; verify with deterministic adapter tests that a recoverable result is adopted once and an ambiguous billable request is not replayed.
- [x] 1.3 Preserve compatibility for historical records without new telemetry and verify that unknown historical usage remains unknown rather than zero in the focused PostgreSQL test file.
- [x] 1.4 Exercise active-review, gate-waiting and pending runs from the previous version with PostgreSQL real; verify IDs, candidate/checkpoint, reservation, Job, claim/fence, state/results and FIFO survive without cancel, restart, block or re-dispatch, and verify a safe promotion boundary when process restart is required.

## 2. Usage settlement and safe telemetry

- [x] 2.1 Separate payload size, conservative estimate, reservation, observed usage, derived cost and settled cost in the existing budget path; verify with focused budget tests covering missing usage and duplicate generation imports.
- [x] 2.2 Record sanitized per-request attribution and context-category metadata for native and OpenCode executor boundaries; verify that hashes, sizes and identities are present while prompts, code, tool output and secrets are absent in focused telemetry tests.
- [x] 2.3 Reconcile provider/CLI usage evidence into the existing ledger idempotently; verify observed versus estimated fields and unresolved exposure with the scoped budget settlement tests.

## 3. Minimum sufficient and incremental context

- [x] 3.1 Define and persist the context manifest for proposal and code review, including category hashes, coverage and executor transport; verify complete-diff and proposal-artifact coverage with focused coordinator tests.
- [x] 3.2 Build corrective review context from verified prior findings, authorized decisions and changed candidate material only when same base, scope, rules, specification, coverage manifest and full delta are proven; otherwise use complete review. Verify persistent, corrected, new, cross-file and new-dependency cases in the focused review-context test file, including that a new SHA alone does not force full review.
- [x] 3.3 Confirm the common contract across Codex, Antigravity and OpenCode routes without invoking paid providers; verify native stdin/argument and OpenCode attachment/gateway paths with deterministic adapter tests.

## 4. Evidence and focused integration

- [x] 4.1 Add a sanitized baseline fixture for the #837/#836 patterns and verify request counts, context repetition, recovery decisions and settlement status against PostgreSQL real in the scoped integration test.
- [x] 4.2 Run only the focused test/spec files introduced or changed by this Change, `openspec validate issue-880-independent-review --strict`, and the scoped CI checks; record observable invocation, result and persistence effects.

## Workflow follow-up

- Revisión independiente del candidato publicado debe comprobar el SHA exacto y la evidencia contra este Change.
- La implementación, Verify, PR y cualquier despliegue siguen las autorizaciones y etapas rectoras existentes.
