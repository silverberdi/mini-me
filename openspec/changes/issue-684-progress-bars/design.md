## Context

See `proposal.md`. `TrabajoActualComponent` already receives real-time Run updates via `RefreshService` (SSE + reactive signals) and `pipeline-stage-presentation.ts` centralizes stage presentation helpers.

## Goals / Non-Goals

**Goals:**
- Keep all stage presentation logic pure and unit-testable in `pipeline-stage-presentation.ts`.
- Preserve `stageIllustrationPath()` and `data-testid="current-run-stage"` in `TrabajoActualComponent`.
- Show a second progress bar strictly for non-OpenSpec stages driven by existing `stop_details` signals (`required_project_ci_checks`, `post_pr1_e2e_evidence`, etc.).

**Non-Goals:**
- Modifying backend APIs or adding any polling/scheduler timers.
- Parsing or fabricating intra-stage progress inside native OpenSpec stages (`EXPLORING`, `PROPOSING`, `IMPLEMENTING`, `VERIFYING`, `DOC_CLOSING`).

## Decisions

1. **Pure presentation helpers in `pipeline-stage-presentation.ts`:**
   - `getGlobalPipelineProgress(stage)` maps canonical `OrchestrationStage` keys to ordered step index, total steps, percentage, and human label (preserving `STAGE_ILLUSTRATION_PATHS` with fallback mappings for `PR1_PENDING`, `POST_PR1_E2E_PENDING`, `DOC_CLOSING`, `PR2_PENDING` so illustrations remain visible).
   - `getNonOpenSpecStageProgress(run)` returns `null` for any native OpenSpec stage (`EXPLORING`, `PROPOSING`, `VALIDATING`, `IMPLEMENTING`, `VERIFYING`, `DOC_CLOSING`) and for non-check stages. For `PR1_PENDING`, `POST_PR1_E2E_PENDING`, `RUNNING_TESTS`, and `RUNNING_CHECKS`, it computes real progress from `stop_details.required_project_ci_checks`, `stop_details.post_pr1_e2e_evidence`, or `stop_details.checks` (using indeterminate/activity mode only when a real check is `queued`/`in_progress` and no discrete count is finished yet).

## Risks / Trade-offs

- [Dashboard component also uses `PIPELINE_STAGES`] → Keeping `PIPELINE_STAGES` and `getStagePanelClass`/`getStageBadgeClass` exported avoids breaking `DashboardComponent` while cleanly scoping the progress bar replacement to `TrabajoActualComponent`.
