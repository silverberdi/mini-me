## 1. Consolidated Run Summary

- [x] 1.1 Recompose the selected Run summary, pipeline stepper and assigned complexity/status in one responsive composition, using the existing Run data and selectors; display the Run ID once and remove the duplicate textual current-stage row.
- [x] 1.2 Remove the standalone “Identidad & Control de Versiones” card while preserving stage evidence, contextual identifiers where useful, HUMAN_REQUIRED priority and the existing response/recovery controls and authorization paths.

## 2. Focused UI and Browser Evidence

- [x] 2.1 Update focused component/UI assertions that depend on the retired identity card or repeated “Etapa actual observada” text; retain coverage for stage illustrations, complexity and gate/recovery behavior.
- [x] 2.2 Add focused Playwright coverage against the served application and isolated PostgreSQL fixture; verify the unique summary, absent identity card, readability/no horizontal overflow at desktop and phone widths, and the current HUMAN_REQUIRED and eligible recovery controls. Exercise any asserted action only through its existing authorized path and observe its response/effect in the isolated fixture.
- [x] 2.3 Run only the relevant frontend checks: `node --test tests/complexity-assignment.test.mjs tests/human-gate-current-payload.test.mjs tests/native-recovery-pending.test.mjs tests/code-review-recovery.test.mjs tests/proposal-review-recovery.test.mjs` from `frontend/`, and `npm --prefix frontend run test:e2e -- e2e/trabajo-actual-summary-layout.spec.ts e2e/human-gate-structured-presentation.spec.ts e2e/trabajo-actual-illustrations.spec.ts`.

## 3. Candidate and Human Validation

- [x] 3.1 Run strict OpenSpec validation for `issue-635-trabajo-actual-resumen-compacto` and confirm the delta covers every observable Issue criterion.
- [x] 3.2 Visually validate Trabajo actual at approximately 390px and desktop width with an active Run; confirm the compact summary, readable pipeline/complexity, no repeated Run ID or explicit stage text, no separate identity card or clipping, and prominent HUMAN_REQUIRED/recovery controls.
  - Operator approval: the operator approved the rendered candidate in this conversation. Focused Playwright passed on desktop and mobile; implementation candidate `5bc387197a16813d804fa70b68dff9adba552e66`, base `7693259665b2648d2599fa156a60619b1f85c893`. No deployment digest exists because the candidate was not deployed.
