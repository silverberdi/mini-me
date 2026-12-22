# Design: Redesign Administration View into 2 Tabs with AG Grid Models

## Context

`AdminModelsComponent` (`frontend/src/app/features/admin-models/admin-models.component.ts`) currently renders four stacked sections (Watchdog, Harnesses, plain HTML Models table, and Push Notifications). `minimeAgGridTheme` (`frontend/src/app/shared/ag-grid-theme.ts`) already provides the shared dark AG Grid theme and Spanish locale.

## Goals / Non-Goals

**Goals:**
- Organize `AdminModelsComponent` into 2 tabs (`activeTab = signal<'models' | 'settings'>('models')`):
  - **Modelos** (`data-testid="admin-tab-models"`): AG Grid (`minimeAgGridTheme`, `paginationPageSize = 10`, `paginationPageSizeSelector = false`, `domLayout = 'autoHeight'`), columns `[Proveedor / Modelo, Origen, Harness, Descubrimiento, Estado]`, floating text filters on `Proveedor / Modelo`, `Harness`, `Descubrimiento`, and `Estado`, and an interactive Angular cell renderer component (`ModelToggleCellComponent`) that triggers `toggleModel(model, event)` with accessible `aria-label` and `busyModelId` disabled state.
  - **Watchdog & Notificaciones** (`data-testid="admin-tab-settings"`): Watchdog / SRE global card with uniform `h-10` controls + Push Notifications card.
- Lazy-load `AdminModelsComponent` in `frontend/src/app/app.routes.ts` (`loadComponent`) so AG Grid does not inflate the initial bundle.
- Retire the informational `Harnesses instalados` card section and `refreshHarnesses()`.
- Update E2E specs (`watchdog-ui.spec.ts`, `notices-and-admin-notifications.spec.ts`, `admin-models-toggle.spec.ts`) to match the 2-tab layout and AG Grid toggle cell.

**Non-Goals:**
- Changing backend `/api/v1/admin/*` or `/api/v1/push/*` endpoints.

## Decisions

### 1. AG Grid Cell Renderer for Model Enablement Toggle
- **Decision**: Use a lightweight standalone Angular cell renderer (`ICellRendererAngularComp`) inside `admin-models.component.ts` (or `model-toggle-cell.component.ts`) rendering `<label><input type="checkbox" ...><span>Habilitado/Deshabilitado</span></label>`.
- **Rationale**: Preserves the exact checkbox accessibility contract (`aria-label="Habilitar/Deshabilitar <canonical_model_id>"`, `[checked]`, `[disabled]`) used by `admin-models-toggle.spec.ts` and `provider-model-admin.test.mjs`, while supporting AG Grid's virtualized/paginated rows cleanly.

### 2. Uniform Watchdog Form Controls
- **Decision**: Standardize all Watchdog `<select>` and `<input type="number">` controls with `h-10 w-full rounded-xl border border-slate-700 bg-slate-950/80 px-3 text-sm text-slate-100 focus:border-sky-500 focus:outline-none`.
- **Rationale**: Eliminates visual height/padding mismatch between native `<select>` and `<input>` elements.

### 3. E2E Compatibility for Tabbed Layout
- **Decision**: Update `watchdog-ui.spec.ts` and `notices-and-admin-notifications.spec.ts` to click `data-testid="admin-tab-settings"` when navigating to `/administracion/modelos-proveedores` for Watchdog or Notifications assertions, and update `admin-models-toggle.spec.ts` if needed for the AG Grid cell.
- **Rationale**: Ensures real Playwright tests verify the new 2-tab interaction end-to-end.
