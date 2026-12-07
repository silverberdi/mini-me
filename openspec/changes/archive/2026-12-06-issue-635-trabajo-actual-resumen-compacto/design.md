## Context

See `proposal.md` and the modified `pwa-runs-and-pipeline-observability` requirement. `TrabajoActualComponent` owns the view and already reads the selected Run through `targetRun()` and its existing complexity selectors. Its template currently separates the Run summary, 10-stage stepper, complexity panel and technical identity card; the page heading and summary also repeat the Run ID, and the stepper footer repeats the current stage in text. The HUMAN_REQUIRED and recovery sections use their existing authorization paths below this content.

## Goals / Non-Goals

**Goals:**

- Consolidate the selected Run summary, stepper and assigned complexity/status into one responsive composition.
- Retire redundant Run ID/stage text and the separate “Identidad & Control de Versiones” card.
- Preserve stage/evidence semantics, current human-gate presentation and recovery actions.
- Reuse the current component state and existing APIs.

**Non-Goals:**

- Change Run selection, status projection, stage data, complexity evaluation, API contracts or persistence.
- Change how HUMAN_REQUIRED responses or recovery authorizations work.
- Redesign unrelated page content or add an Angular component/service solely for this layout.

## Decisions

1. **Keep the existing view owner and data selectors.** Recompose the template in `TrabajoActualComponent` using `targetRun()`, `assignedComplexity()`, `complexityEvidence()` and the existing stage presentation data. This avoids introducing duplicate state, a new service or a presentation layer that only forwards the current values.
2. **Use one Run summary and pipeline composition.** Keep the page title, back-to-work action and stage illustration as page-level context. Display the Run ID once in the selected-Run summary, include its status/change/context and one explicit current-stage summary, then render the existing stepper and complexity/status information in the same compact responsive panel. The stepper continues to show its active stage visually; remove the redundant “Etapa actual observada” footer row.
3. **Retire only the redundant identity card.** Remove the standalone card containing Run ID, Base SHA, Candidate SHA and agent identity. Keep identifiers only where they already support an active gate or recovery context; a short candidate SHA may appear compactly when useful. Do not remove evidence from the stage detail or human-gate audit surfaces.
4. **Leave gate and recovery behavior in place.** Keep the HUMAN_REQUIRED question/options and response controls, plus applicable code-review, proposal-review and native-stage recovery controls in their current authorized flows. The layout change must not change which actions are enabled or the Run/candidate identity sent to the backend.
5. **Exercise the served application with isolated persisted fixtures.** Add focused browser coverage for the new composition at desktop and phone widths and extend the existing real Human Gate browser scenario to confirm that the question/options and response path remain usable. Reuse the repository's isolated PostgreSQL E2E fixture; do not claim mocked routes or static source assertions as real-browser proof. Update tests that assert the retired stage footer or identity card.

## Risks / Trade-offs

- **[Risk]** A compact panel could squeeze stage names or complexity evidence on narrow screens → **Mitigation:** retain responsive wrapping/grid behavior and assert readable labels and no horizontal overflow in the focused browser test; include a post-deploy visual check.
- **[Risk]** Moving or collapsing nearby content could reduce the prominence of a human gate or recovery action → **Mitigation:** keep those sections outside the compact summary panel in their existing order and assert their visibility in the relevant E2E state.
- **[Risk]** Existing tests may depend on text or card structure being retired → **Mitigation:** update only assertions coupled to the repeated label/card while retaining assertions for stage illustration, gate semantics and action behavior.

## Migration Plan

No data or API migration is needed. Rollback is limited to restoring the prior template composition and affected UI assertions.

## Human Validation After Deployment

On the deployed or approved preview candidate, inspect `Trabajo actual` at approximately 390px and desktop width with an active Run. Confirm that the summary is visibly more compact, Run ID and explicit current-stage text are not repeated, stage/complexity remain readable, and no labels are clipped. With an isolated preview Run that has HUMAN_REQUIRED or an eligible recovery action, confirm the gate and applicable controls remain prominent and usable. Bind the result to the candidate/base SHA and deployment digest when available; do not invoke production mutations merely to validate layout.
