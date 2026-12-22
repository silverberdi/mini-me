# Proposal: Scalable AG Grid for Proyectos with Direct Active Checkbox

## Why

The **Proyectos** view (`frontend/src/app/features/proyectos/proyectos.component.ts`) currently renders a 3-column grid of large cards (`grid-cols-1 md:grid-cols-2 lg:grid-cols-3`) that becomes overwhelming as the number of managed repositories grows, and exposes a separate *"Autorizar participación / Retirar de rotación"* button alongside the administrative `ACTIVE`/`PAUSED` status, creating a confusing double-approval UX.

## What Changes

- Compact the **Proyectos** header by removing the outer card and descriptive subtitle while keeping the global `Rotación automática` switch and `+ Nuevo Proyecto`.
- Replace the project card grid with **AG Grid** (`minimeAgGridTheme`, lazy-loaded via `app.routes.ts`), paginated at **10 projects per page**, with floating filters on **Proyecto**, **Repositorio**, **Estado**, and **Activo**.
- Unify project activation and rotation participation in a single **Activo** checkbox inside the grid: checking it resumes the project and enables rotation (`/resume` + `/participation?enabled=true`); unchecking it pauses the project and disables rotation (`/pause` + `/participation?enabled=false`), removing the separate *"Autorizar participación / Retirar de rotación"* button.
- Preserve opening the existing project detail/management modal (`openProjectDetail()`) on row click without triggering modal open when toggling the checkbox.
- Update `sequential-project-rotation` spec and add scoped unit and Playwright E2E tests.

## Capabilities

### New Capabilities
- *(none)*

### Modified Capabilities
- `sequential-project-rotation`: Update `Honest project and modal controls` so **Proyectos** renders a themed, 10-row paginated AG Grid with a unified `Activo` checkbox per project while preserving modal detail management and honest error handling.

## Impact

- **Frontend Feature**: `frontend/src/app/features/proyectos/proyectos.component.ts`, `frontend/src/app/app.routes.ts` (lazy-load `ProyectosComponent`).
- **Tests**: `frontend/tests/proyectos-ag-grid.test.mjs`, `frontend/e2e/proyectos-ag-grid.spec.ts`.
