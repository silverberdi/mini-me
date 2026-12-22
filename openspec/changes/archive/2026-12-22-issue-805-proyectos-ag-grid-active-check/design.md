# Design: Scalable AG Grid for Proyectos with Direct Active Checkbox

## Context

`ProyectosComponent` (`frontend/src/app/features/proyectos/proyectos.component.ts`) currently renders a 3-column card grid over `refresh.projects()` and exposes two separate per-project controls: `toggleParticipation()` (`/api/v1/projects/{id}/participation?enabled=...`) and `toggleProjectPause()` (`/pause` / `/resume` inside the detail modal).

## Goals / Non-Goals

**Goals:**
- Replace the 3-column card grid with `ag-grid-angular` using `minimeAgGridTheme`, `paginationPageSize = 10`, `paginationPageSizeSelector = false`, `domLayout = 'autoHeight'`, and `getRowId = p => p.data.project_id`.
- Columns:
  1. **Proyecto** (`display_name || project_id`, showing `En foco` / `En ejecución` badge if applicable) — floating text filter.
  2. **Repositorio** (`repository || github_repo || 'No vinculado'`) — floating text filter.
  3. **Rama** (`base_branch || 'main'`).
  4. **Estado** (`ACTIVE` / `PAUSED` / `Pausa pendiente`) — floating text filter.
  5. **Activo** (interactive `ProjectActiveCellComponent` checkbox) — floating text filter (`Activo` / `Pausado`).
- Unified `toggleProjectActive(proj, event)` method:
  - Stops click propagation so toggling the checkbox never opens `showDetailModal`.
  - When checked (`true`): calls `/resume` if `proj.status === 'PAUSED'`, then `/participation?enabled=true` if `proj.execution_policy?.is_executor !== true`, and refreshes `refresh.refreshProjects()`.
  - When unchecked (`false`): calls `/pause` if `proj.status !== 'PAUSED'`, then `/participation?enabled=false` if `proj.execution_policy?.is_executor === true`, and refreshes `refresh.refreshProjects()`.
  - On any API error, restores server state via `refresh.refreshProjects()` and surfaces `actionMsg`.
- Lazy-load `ProyectosComponent` in `frontend/src/app/app.routes.ts` so AG Grid stays out of the initial bundle.

**Non-Goals:**
- Changing backend `/api/v1/projects/*` endpoints.
- Removing `toggleProjectPause()` inside the detail modal (kept intact for modal parity).

## Risks / Trade-offs

- **Two-call sequence on `toggleProjectActive`**: Executing `/resume` + `/participation` sequentially only calls the endpoint(s) whose state actually differs from the target boolean, keeping mutations minimal and deterministic.
