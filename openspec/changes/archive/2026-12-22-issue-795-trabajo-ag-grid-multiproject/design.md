# Design: Multiproject AG Grid History Table in Trabajo

## Context

`RefreshService` already fetches `/api/v1/orchestration/runs` without project filtering into `allRuns` (`frontend/src/app/core/refresh.service.ts`), while `TrabajoComponent` (`frontend/src/app/features/trabajo/trabajo.component.ts`) currently renders a plain HTML table over `refresh.runs()` and exposes `trabajoProjectSelector` in the header.

## Goals / Non-Goals

**Goals:**
- Use `ag-grid-angular` + `ag-grid-community` with a shared theme helper (`frontend/src/app/shared/ag-grid-theme.ts`) using AG Grid's theming API (`themeQuartz.withParams(...)` / CSS variables) so every grid subcomponent (header, cells, filter popup, pagination bar, no-rows overlay) inherits the dark mini me palette (`#0f172a` / `#1e293b` / `#38bdf8`).
- Feed `TrabajoComponent` from `refresh.allRuns()` sorted descending by `updated_at` (fallback `created_at`).
- Remove `trabajoProjectSelector` and the single-project badge from the `Trabajo` header.
- Configure `pagination: true`, `paginationPageSize: 10`, `paginationPageSizeSelector: false` (fixed 10/page), columns `[Proyecto, Cambio OpenSpec, Etapa (Stage), Estado, Última Actualización]` (no `Run ID`, no `Acción`), and enable AG Grid filters (`agTextColumnFilter` / `filter: true`) on `project_id`, `stage`, and `status`.
- Preserve `openRun(run.run_id, run.project_id)` on row click.

**Non-Goals:**
- Adding backend endpoints or changing `/api/v1/orchestration/runs`.
- Changing `Backlog` or `Trabajo Actual` project scoping.

## Decisions

### 1. Reusable Theme Module (`ag-grid-theme.ts`)
- **Decision**: Export a shared `minimeAgGridTheme` (built with `themeQuartz.withParams(...)` in AG Grid v33+ or equivalent CSS class `ag-theme-minime` in `styles.css` depending on the installed AG Grid version) plus common `defaultColDef` / Spanish `localeText` overrides.
- **Rationale**: Keeps theming DRY and reusable across future grids in the app, ensuring filter popups, pagination controls, and rows share identical styling.

### 2. Data Sorting and Reactive Updates
- **Decision**: Compute `sortedAllRuns = computed(() => [...this.refresh.allRuns()].sort(...))` in `TrabajoComponent` so SSE updates to `allRuns` automatically refresh AG Grid without losing grid configuration.
- **Rationale**: Leverages Angular signals and existing `RefreshService.allRuns()` without extra API calls.

### 3. AG Grid Bundle & Tests
- **Decision**: Register only required AG Grid community modules (`ModuleRegistry.registerModules([AllCommunityModule])` or scoped `ClientSideRowModelModule`, `PaginationModule`, `TextFilterModule`, etc.) to minimize bundle growth.
- **Rationale**: Avoids unnecessary bundle bloat while keeping full client-side sorting, filtering, and pagination.

## Risks / Trade-offs

- **Existing test assertion**: `frontend/tests/dashboard-multi-project-layout.test.mjs` currently asserts `trabajoProjectSelector` in `TrabajoComponent`; this test will be updated in the same change to assert its removal in `Trabajo` while keeping it in `Backlog`.
