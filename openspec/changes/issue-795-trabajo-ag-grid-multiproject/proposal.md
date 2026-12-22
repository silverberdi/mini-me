# Proposal: Multiproject AG Grid History Table in Trabajo

## Why

The execution history table in **Trabajo** (`frontend/src/app/features/trabajo/trabajo.component.ts`) currently renders a plain HTML table scoped to a single selected project, lacks pagination and column filtering, exposes redundant `Run ID` and `Acción` columns, and depends on a header project selector that limits cross-project visibility.

## What Changes

- Install `ag-grid-angular` and `ag-grid-community` and define a reusable mini me AG Grid theme (`frontend/src/app/shared/ag-grid-theme.ts` and `frontend/src/styles.css`) applied consistently across headers, rows, filters, pagination, and empty overlays.
- Remove the project selector (`trabajoProjectSelector` / project badge) from the **Trabajo** header.
- Replace the **Trabajo** execution history table with AG Grid fed by `refresh.allRuns()` across **all projects**, sorted descending from most recent to oldest (`updated_at` / `created_at`).
- Configure AG Grid with **10 rows per page**, remove the **Run ID** and **Acción** columns, and enable table filtering on **Proyecto**, **Etapa (Stage)**, and **Estado** while preserving row navigation to `/trabajo-actual`.
- Update affected unit tests (including `dashboard-multi-project-layout.test.mjs`) and add scoped unit and Playwright E2E tests.

## Capabilities

### New Capabilities
- *(none)*

### Modified Capabilities
- `pwa-runs-and-pipeline-observability`: Update `Orchestration Runs Table and Filtering` so **Trabajo** renders a themed multiproject AG Grid history table (10 rows/page, sorted newest-first, without `Run ID`/`Acción` columns or header project selector, and filterable by project, stage, and status).

## Impact

- **Dependencies & Styling**: `frontend/package.json`, `frontend/package-lock.json`, `frontend/src/styles.css`, `frontend/src/app/shared/ag-grid-theme.ts`.
- **Frontend Feature**: `frontend/src/app/features/trabajo/trabajo.component.ts`.
- **Tests**: `frontend/tests/dashboard-multi-project-layout.test.mjs`, `frontend/tests/trabajo-ag-grid.test.mjs`, `frontend/e2e/trabajo-ag-grid.spec.ts`.
