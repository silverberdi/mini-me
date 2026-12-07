## Why

The top of Trabajo actual repeats Run identity and current-stage information across the page header, Run summary, pipeline stepper and technical identity card. Operators must scroll past redundant panels to reach the human gate or recovery actions, especially on mobile.

## What Changes

- Combine the selected Run summary, pipeline stepper and assigned complexity/status summary into one compact responsive composition without repeating Run ID or current stage.
- Remove the separate “Identidad & Control de Versiones” card; retain any useful technical identifier only in a compact, contextual form.
- Preserve the existing stage evidence, `HUMAN_REQUIRED` visibility and response path, and recovery controls.
- Add focused UI/E2E coverage for the consolidated summary, removed duplication, responsive layout, human gate and recovery actions.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `pwa-runs-and-pipeline-observability`: refine how Trabajo actual presents the selected Run summary and visual pipeline while preserving its operational and human-intervention behavior.

## Impact

- `frontend/src/app/features/trabajo-actual/trabajo-actual.component.ts`: reorganize the top summary and retire the redundant identity card.
- `frontend/e2e/` and focused frontend tests: verify the compact layout and retained gate/recovery behavior; update assertions coupled to the retired repeated stage label or card.
- No API, database, migration, dependency or deployment changes.
