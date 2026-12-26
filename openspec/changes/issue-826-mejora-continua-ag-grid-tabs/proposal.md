# Proposal: Rediseñar Mejora Continua con agrupación de patrones, AG Grid y tabs Pendientes/Gestionadas (#826)

## Why
La vista actual de **Mejora Continua** (`/mejora-continua`) muestra todas las sugerencias de Watchdog como tarjetas sueltas una tras otra, exponiendo `Run <uuid>`, textos extensos repetidos y mezclando sugerencias pendientes con ya copiadas o descartadas. Esto dificulta identificar rápidamente patrones recurrentes y distinguir lo que falta por atender de lo ya gestionado.

## What Changes
- **Encabezado compacto y tabs con contador**: retirar el subtítulo descriptivo y el recuadro pesado de filtros; incorporar dos pestañas claras (**Pendientes** por defecto y **Gestionadas**) con conteo en vivo, conservando el filtro por proyecto y un filtro de estado dentro de **Gestionadas** (`Todas`, `Copiada como borrador`, `Descartada`).
- **Consolidación por patrón**: agrupar las sugerencias que comparten `project_id`, `root_cause`, `affected_component` y `suggestion_status` en una sola fila, mostrando el número de ocurrencias (`N casos`), el resumen más reciente y la fecha de última observación.
- **AG Grid paginado (10 filas/página)**: reemplazar las tarjetas `<article>` por `<ag-grid-angular>` con `minimeAgGridTheme` (lazy load en `frontend/src/app/app.routes.ts`) y columnas uniformes (`Patrón / Causa`, `Resumen`, `Componente`, `Etapa`, `Proyecto`, `Casos`, `Estado`, `Última observación`).
- **Modal de detalle accesible y acciones grupales**: al hacer clic en una fila se abre un modal con el resumen, sugerencia completa, evidencia formateada, lista de runs/fechas del grupo y los botones **Copiar borrador** y **Descartar** (solo para pendientes), actualizando todas las ocurrencias pendientes del grupo en el backend y manteniendo la regla de no crear ni editar Issues automáticamente.

## Capabilities

### Modified Capabilities
- `continuous-improvement-feed`: Agrupación de ocurrencias repetidas por patrón, separación en tabs Pendientes/Gestionadas, visualización en AG Grid paginado y gestión desde modal de detalle.

## Impact
- `frontend/src/app/app.routes.ts`: Lazy load de `MejoraContinuaComponent`.
- `frontend/src/app/features/mejora-continua/mejora-continua.component.ts`: Nuevo diseño con tabs, agrupación por patrón, AG Grid (`minimeAgGridTheme`) y modal `<dialog>`.
- `frontend/tests/mejora-continua-ag-grid.test.mjs`, `frontend/e2e/mejora-continua-ag-grid.spec.ts` y `frontend/e2e/watchdog-ui.spec.ts`: Cobertura unitaria y E2E actualizada.
