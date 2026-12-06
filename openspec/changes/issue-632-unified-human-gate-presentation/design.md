## Context

See `proposal.md` and the changed human-gate requirement in `specs/openspec-orchestration-continuity/spec.md`. The backend projector is already shared by gate persistence, API read projections, and Apply checkpoint recovery. Presentation rules are still duplicated in three coordinator helpers, while the Angular display helper supplies its own translations and fallback explanations. The current `trabajo-actual` card renders the recommendation fields nowhere and has no clipboard action.

The durable native question, option response values, redaction boundary, gate authorization, and existing diff evidence remain authoritative. The projector may explain and format available information; it must not answer or resolve a gate.

## Goals / Non-Goals

**Goals:**

- Make the existing backend projector the single semantic authority for human-readable gate fields.
- Keep gate creation focused on preserving native content, identity, and evidence.
- Render recommendations as informational content and copy the complete current gate from the existing Run projection.
- Retire the coordinator's duplicate presentation helpers and obsolete tests that require those helpers.

**Non-Goals:**

- Change gate response authorization, native option values, durable gate state, or Run transitions.
- Add an endpoint, database field/table, clipboard dependency, or server-side copy operation.
- Translate or rewrite the original workflow question or infer missing evidence and option consequences.
- Change other Run or Backlog screens.

## Decisions

1. **Keep `project_human_gate` as the one backend presentation authority.** It is already called from the coordinator, API projections, and Apply recovery. Extend it to produce consistent Spanish summary, pending/affected detail, option action/consequence, origin attribution, and pass-through recommendation fields for the seven gate groups in the specification. Preserve the native `question`, `options`, and response values byte-for-byte. Prefer supplied grounded descriptions; use concise gate/action-specific explanations where the existing payload identifies the consequence. When the available evidence cannot support a consequence, state that limitation for the affected choice instead of assigning a shared generic consequence or inventing behavior. Keep secret redaction and diff evidence observation at their existing boundaries.

   **Alternative considered:** retain coordinator enrichment and normalize only at the API boundary. Rejected because persisted gate payloads would continue to depend on which creation path ran, and coordinator helpers would remain a second authority.

2. **Remove coordinator presentation helpers after moving their covered behavior.** Move the current option explanation and affected-item fallback behavior into the projector, including the Apply-only structured Spanish fields. The coordinator continues to assemble the native question/options, record gate identity and source evidence, redact secrets, and call the projector. Update direct helper tests to assert the shared projector's observable contract; remove no unrelated gate or transition logic.

   **Alternative considered:** leave `_human_gate_affected_items` because it is not named as explicitly as the two other helpers in the Issue. Rejected because it projects the same operator-facing evidence and would violate the requested single authority.

3. **Keep the Angular helper as a thin view adapter.** It may convert the already projected API shape to component-friendly display values, but it will not supply competing translations or consequences. Render `recommended_answer_es` preferentially and fall back to the existing `recommended_answer` only when the Spanish value is absent. Keep it separate from the operator response input so a recommendation never becomes an implicit answer.

   **Alternative considered:** duplicate full gate semantics in Angular for older payloads. Rejected because API read paths already project durable legacy payloads, and a second semantic fallback would recreate the current drift.

4. **Format copied content in the existing `trabajo-actual` component and write it with `navigator.clipboard.writeText`.** Build plain text only from the current Run identity and projected current gate fields. Include each available identity, question, summary/context, affected item, option label/native value/consequence, and recommendation. Omit absent values rather than manufacturing placeholders. Provide an accessible live status for success or failure; a clipboard denial does not alter the gate. Do not add a legacy `execCommand` path or a backend endpoint.

   **Alternative considered:** add a reusable clipboard service or copy API. Rejected because this is one view action using a browser capability and needs no additional layer or persistence.

5. **Verify only the affected backend and browser flows.** Use the focused projector/coordinator tests and the existing Playwright structured-gate fixture, extending it to cover the recommendation, complete copied text, and failure feedback. Retire source assertions tied to removed helper methods and replace them with contract assertions. Keep the test command scoped to the named files.

   **Alternative considered:** run all backend or frontend suites as the Change's acceptance command. Rejected because the Issue is a vertical change with focused existing test surfaces.

## Risks / Trade-offs

- [Historical payloads can omit Spanish fields or option explanations] → Keep API read projection compatible and derive only bounded descriptions supported by the payload and known gate/action semantics; preserve original native values.
- [A recommendation may be mistaken for an approved response] → Label it as a recommendation and render it separately from the response form; never prefill or submit it.
- [Clipboard permission or secure-context requirements vary by browser] → Keep the action visible and report an accessible failure without changing the durable gate.
- [Moving semantics can leave stale helper assertions or duplicate frontend fallbacks] → Update focused tests and remove only the superseded assertions/branches within this Change.

## Migration Plan

No database migration is needed. Existing durable payloads remain readable through the API's projector. Rollback is a code revert; it does not require rewriting stored gate payloads.

## Browser Validation Scenario

**Prerequisites:** Run the focused Playwright spec with the frontend built from the current worktree and the configured isolated PostgreSQL test database. The fixture presents a current `HUMAN_REQUIRED` gate containing a recommendation, affected or pending evidence, native options, and option consequences.

**Actions:** The browser flow opens `trabajo-actual`, inspects the summary, current question, evidence, and options, copies the gate and reads the clipboard, verifies the response remains empty, then denies clipboard writing and copies again.

**Expected visible outcomes:** The recommendation is labeled as informational; copied text contains the available identity, stage, question, context, evidence, native option values, consequences, and recommendation; both successful and denied clipboard writes leave the gate and response unchanged while showing accessible feedback.
