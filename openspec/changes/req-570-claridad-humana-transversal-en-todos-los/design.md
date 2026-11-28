# Design

## Context

See `proposal.md` for the motivation and scope. The current implementation already persists a `stop_details.human_payload` projection, preserves native response values, and renders gates through the runs API and the Trabajo actual PWA. Gate construction is distributed across the orchestration coordinator, proposal-feasibility evaluation, Apply checkpoint recovery, native workflow handoff/review paths, and API/frontend presentation. Existing payloads also contain stage, candidate, review, option, task and recovery data, but the fields are not consistently enriched for a human reader.

The design must preserve the native OpenSpec question, option values, gate identity, candidate binding, fail-closed transitions, PostgreSQL persistence and idempotent response path. It must work with the existing single FastAPI surface and Angular PWA. Browser-reproducible checks belong to executor Apply/Verify; no browser navigation or asynchronous UI work is delegated to `human_validation`.

## Goals / Non-Goals

**Goals:**

- Establish one small, reusable enrichment/normalization path for the human-facing portion of every covered payload, while retaining the original machine-readable fields needed by the authorized response path.
- Make functional Spanish context, stage/candidate context, complete pending or affected text, source references/extracts, and concrete option consequences available consistently from the API projection.
- Cover proposal clarification/feasibility/review, Apply escalation and checkpoint recovery, Verify discrepancies, independent-review findings, and budget-related gates that already flow through the operator gate contract.
- Render the enriched contract in Dashboard and Trabajo actual with a readable, safe fallback when source context is missing or cannot be resolved.
- Prove the contract with focused backend tests and a real Playwright flow that reads the served API/UI and submits the existing authoritative response route.

**Non-Goals:**

- Do not change native OpenSpec response values, workflow authority, gate transitions, candidate identity, review independence, budget authorization, or fail-closed behavior.
- Do not add a human-gate database table, new Run state, second API, custom OpenSpec implementation, prompt substitute, or semantic verifier.
- Do not invent task/spec titles when the source is unavailable, weaken an unresolved gate, or turn a missing reference into an approval.
- Do not make deployment, physical-device validation, or production CI/CD part of this Change.

## Decisions

### 1. Keep raw workflow data and add a stable human-facing projection

Extend the existing `human_payload` dictionaries at their construction boundary with a common set of explanatory fields rather than rewriting or replacing the native payload. The projection should carry a Spanish functional summary and stage context, structured `affected_items`/`pending_items`, source references or bounded excerpts, and per-option consequence text alongside the original `question`, `options`, response values, and gate identifiers. The original fields remain the sole input to response authorization and fingerprint/idempotency checks.

This is preferred over a new persistence model because the Run already durably stores `stop_details`, and it avoids duplicating gate state. It also preserves compatibility with existing callers that only consume the native fields.

### 2. Centralize enrichment without hiding gate-specific facts

Introduce or consolidate a small service/helper in the existing services layer that accepts a gate payload plus available Change/task/spec/review evidence and returns the human-facing projection. Gate-specific builders remain responsible for their domain facts:

- `orchestration_coordinator` supplies Explore/propose/review context and native options.
- `proposal_feasibility` supplies the executable-path assessment, task/precondition inventory and source locations.
- `apply_checkpoint_recovery` supplies checkpoint identity, attempts, evidence and recovery disposition.
- review verdict/evidence paths supply finding location, violated requirement, observed evidence and expected correction.
- the existing budget/authorization gate path supplies cost, authorization and resulting durable state when those facts are already available.

The shared helper only normalizes wording, item shape, source references, and option consequences; it does not decide whether an action is allowed. This keeps responsibilities small and prevents each gate type from inventing a different presentation contract.

### 3. Resolve references from existing Change artifacts and fail readable

Use the existing worktree/Change context and OpenSpec task/spec readers where already available to resolve task IDs, requirement text, file paths and bounded excerpts. Source references should identify the artifact path and, when possible, an anchor or relevant extract suitable for the current UI link contract. Candidate SHA, attempt and internal IDs remain useful audit fields but must be paired with labels and explanatory text in the human projection.

If a source cannot be read or an item cannot be resolved, emit an explicit Spanish missing-context message and retain the gate in its current stopped state. The fallback must not synthesize titles, links, consequences, approval, or continuation. This is preferred over silently omitting the item because omission would make an operator decision appear more informed than the evidence allows.

### 4. Preserve option authority while explaining consequences separately

For each existing option, retain its native machine value/`response_text` and add a human explanation that states the concrete operation, what is preserved/applied/discarded or deferred, what evidence is still required, and the resulting durable Run/Change state. The frontend renders the explanation as the primary copy and keeps the original question and machine value distinguishable for audit/response behavior.

This avoids translating or mutating values that OpenSpec or the response endpoint relies on. It also handles gates with only one safe option, such as an incomplete recovery, without presenting an ungrounded continuation choice.

### 5. Make the API projection the UI boundary

The existing runs API remains the single source for Dashboard and Trabajo actual. Its active-gate projection should expose the enriched fields without changing the response route or PostgreSQL schema. `human-gate-presentation.ts` becomes the defensive normalization boundary for legacy payloads, and the Trabajo actual gate component presents the summary, stage, items, source context, option consequences and original workflow data. Dashboard continues to link to the current gate rather than duplicating decision logic.

The fallback copy must identify which context is unavailable and preserve the visible stopped state. No UI-only inference may authorize a response or report a transition that the backend did not persist.

### 6. Test the cross-cutting contract at the narrowest real boundaries

Backend tests will exercise representative builders and the common projection across proposal feasibility, Apply recovery, review findings and incomplete evidence, including preservation of native response fields and fail-closed behavior. Frontend unit tests will cover normalization/rendering of complete and legacy/incomplete payloads. A focused Playwright test will serve the existing UI fixture, observe the enriched gate in the browser, verify human-readable items/options/source context, submit through the existing response path, and observe the authoritative gate resolution; no mocked browser-only assertion will be used as E2E evidence.

Configured frontend tests/build and the pertinent Python tests remain bounded to the files/suites for this Change. The real browser check is executed by the configured executor during Apply or Verify, as required by the project tooling inventory.

## Risks / Trade-offs

- **[Risk]** Existing gates have heterogeneous payload shapes and legacy consumers. **Mitigation:** add fields compatibly, centralize defensive normalization, retain raw fields, and test each covered gate family plus an incomplete legacy payload.
- **[Risk]** Source files may be unavailable after a run or may contain malformed task/spec data. **Mitigation:** use bounded excerpts/references only when resolved; otherwise state the missing context and remain fail-closed.
- **[Risk]** Human wording could accidentally become a second authority for response semantics. **Mitigation:** keep native question/options/response values immutable for authorization and treat explanations as presentation-only fields.
- **[Risk]** A broad gate catalog can leave an unmodified legacy constructor. **Mitigation:** inventory all `human_payload` writers and covered gate types, add a shared contract assertion at the projection boundary, and include focused regression coverage for each writer named by the proposal.
- **[Risk]** UI tests may pass against a fixture without proving the served integration. **Mitigation:** use the existing real browser fixture and response endpoint, capture the observed payload, rendered text, submitted response and resulting authoritative state; do not claim fixture-only checks as full E2E unless the backend path is exercised.

## Migration Plan

1. Inventory and map every covered `human_payload` writer and its current consumers; implement the shared presentation projection and update the named gate builders without changing native response semantics.
2. Extend the API/UI contract and defensive frontend rendering, including safe incomplete-context fallback.
3. Add focused backend/frontend tests and the bounded real Playwright scenario, then run the relevant configured checks in Apply/Verify.
4. Use existing `stop_details` records for compatibility; no data migration is required. Existing unresolved gates are rendered through the fallback/normalizer and retain their original response path.
5. If validation fails, revert the presentation-only additions while preserving the prior raw payload and gate state. Do not rewrite or delete Run history, candidate evidence, or OpenSpec artifacts.

## Open Questions

None. Choices that would change the payload contract, workflow authority, persistence model, or task breakdown are decisions for an OpenSpec update rather than deferrable implementation questions.
