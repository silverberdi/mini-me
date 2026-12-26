# Tasks

## 1. Rediseño de Mejora Continua con agrupación, tabs y AG Grid

- [x] 1.1 Actualizar `frontend/src/app/features/mejora-continua/mejora-continua.component.ts` y `frontend/src/app/app.routes.ts` (lazy load) para: (a) compactar el header y agregar tabs **Pendientes** / **Gestionadas** con contadores y filtro por proyecto, (b) agrupar sugerencias repetidas por `(project_id, root_cause, affected_component, suggestion_status)` con conteo de casos, (c) reemplazar las tarjetas por `<ag-grid-angular>` (`minimeAgGridTheme`, paginado a 10 filas/página), y (d) abrir modal `<dialog>` al hacer clic en una fila con detalle completo, lista de runs y acciones grupales **Copiar borrador** / **Descartar**; crear `frontend/tests/mejora-continua-ag-grid.test.mjs` y verificar con `npm --prefix frontend test -- tests/mejora-continua-ag-grid.test.mjs` y `npm --prefix frontend run build`.

## 2. Verificación E2E acotada

- [x] 2.1 Crear `frontend/e2e/mejora-continua-ag-grid.spec.ts` y actualizar `frontend/e2e/watchdog-ui.spec.ts` para verificar: (a) consolidación de ocurrencias repetidas en una fila con conteo de casos, (b) separación en tabs **Pendientes** y **Gestionadas** con badges `Copiada como borrador` y `Descartada`, (c) apertura de modal al hacer clic en fila y manejo de fallo/éxito de portapapeles al copiar o descartar; ejecutar `npm --prefix frontend run test:e2e -- mejora-continua-ag-grid.spec.ts` y `npm --prefix frontend run build`.
