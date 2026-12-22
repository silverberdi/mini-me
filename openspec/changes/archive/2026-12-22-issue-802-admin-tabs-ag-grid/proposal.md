# Proposal: Redesign Administration View into 2 Tabs with AG Grid Models

## Why

The **Administración** view (`frontend/src/app/features/admin-models/admin-models.component.ts`) currently stacks four full-width sections vertically—including a plain HTML models table, a purely informational "Harnesses instalados" block, and visually inconsistent Watchdog form controls—creating unnecessary page length and visual clutter.

## What Changes

- Compact the **Administración** header by removing the descriptive subtitle.
- Organize the view into **2 tabs**:
  1. **Modelos** (active by default): render the provider/model catalog using **AG Grid** (`minimeAgGridTheme`), paginated at **10 rows per page**, with filters on **Proveedor / Modelo**, **Harness**, **Descubrimiento**, and **Estado**, plus an accessible toggle control to enable/disable each model.
  2. **Watchdog & Notificaciones**: group the global **Watchdog / SRE** configuration (uniform height `h-10`, borders, background, and focus styling across `<select>` and `<input>` controls) and **Notificaciones** Push preferences.
- Retire the informational **Harnesses instalados** card grid and its refresh button from the administration view.
- Update affected unit and E2E tests (`admin-models-toggle`, `watchdog-ui`, `notices-and-admin-notifications`, `provider-model-admin.test.mjs`, and new admin grid/tabs tests).

## Capabilities

### New Capabilities
- *(none)*

### Modified Capabilities
- `provider-model-administration-ui`: Organize the administration view into 2 tabs (**Modelos** with themed AG Grid paginated at 10 rows and **Watchdog & Notificaciones** with uniform Watchdog controls), retiring the separate installed-harnesses card block.

## Impact

- **Frontend Feature**: `frontend/src/app/features/admin-models/admin-models.component.ts`, `frontend/src/app/app.routes.ts` (lazy-load `AdminModelsComponent` so AG Grid stays out of the initial bundle).
- **Tests**: `frontend/tests/provider-model-admin.test.mjs`, `frontend/tests/admin-models-ag-grid.test.mjs`, `frontend/e2e/admin-models-toggle.spec.ts`, `frontend/e2e/watchdog-ui.spec.ts`, `frontend/e2e/notices-and-admin-notifications.spec.ts`.
