## 1. Backend gate projection

- [x] 1.1 Extend the shared human-gate projector to provide the specified Spanish summary, affected/pending evidence, option action/consequence and origin attribution for Explore, Propose, ProposalReview, Apply, Verify, CodeReview and Recovery, preserving native question and response values and available recommendations.
- [x] 1.2 Remove the coordinator's duplicate option, affected-item and Apply-only Spanish presentation helpers; retain native gate capture, redaction, identity and evidence, and route its presentation through the shared projector.
- [x] 1.3 Replace direct tests of retired helpers with contract tests for gate projection, recommendation pass-through, stage coverage, compatibility with optional fields, secret redaction and unchanged native response values; run `pytest tests/test_human_gate_projection.py tests/test_human_gate_current_payload.py`.

## 2. Trabajo actual gate experience

- [x] 2.1 Make the Angular gate display consume the projected Spanish fields, show an available recommendation as informational content separate from the response form, and remove duplicate translation/consequence fallbacks.
- [x] 2.2 Add `Copiar gate` to the current gate, formatting available project/Run/Request identity, stage, question, context, affected items, native options with consequences and recommendation as readable plain text; use the browser clipboard API and show accessible success/failure feedback without changing gate state.
- [x] 2.3 Extend the existing structured human-gate browser flow to verify recommendation rendering, copied content, unchanged response state and clipboard failure feedback; run `npm --prefix frontend run test:e2e -- e2e/human-gate-structured-presentation.spec.ts` against the configured isolated PostgreSQL test database.

## 3. Change validation

- [x] 3.1 Run strict OpenSpec validation for `issue-632-unified-human-gate-presentation` and confirm every modified capability has a complete delta requirement and the focused verification commands are limited to this Change.
- [x] 3.2 Run the focused Playwright browser scenario in `design.md` against the current worktree and isolated PostgreSQL test database; confirm recommendation rendering, clipboard content, unchanged gate/response state, and clipboard failure feedback.
