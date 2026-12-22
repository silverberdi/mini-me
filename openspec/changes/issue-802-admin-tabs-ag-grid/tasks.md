# Tasks

## 1. Rediseño de Administración en 2 tabs, AG Grid para Modelos y Watchdog uniforme

- [x] 1.1 Actualizar `frontend/src/app/features/admin-models/admin-models.component.ts` y `frontend/src/app/app.routes.ts` (lazy load) para: (a) compactar el header y retirar la sección "Harnesses instalados", (b) organizar en 2 tabs (`Modelos` y `Watchdog & Notificaciones`), (c) renderizar Modelos con `ag-grid-angular` (`minimeAgGridTheme`, paginación de 10 registros, filtros y toggle accesible `Habilitado`/`Deshabilitado`), y (d) uniformar los controles de Watchdog (`h-10`, bordes, fondo y foco); actualizar `frontend/tests/provider-model-admin.test.mjs` y crear `frontend/tests/admin-models-ag-grid.test.mjs`, verificando con `npm --prefix frontend test -- tests/provider-model-admin.test.mjs tests/admin-models-ag-grid.test.mjs` y `npm --prefix frontend run build`.

## 2. Verificación E2E acotada

- [x] 2.1 Actualizar `frontend/e2e/admin-models-toggle.spec.ts`, `frontend/e2e/watchdog-ui.spec.ts` y `frontend/e2e/notices-and-admin-notifications.spec.ts` para la nueva estructura de 2 tabs y AG Grid, y crear/ejecutar `frontend/e2e/admin-models-ag-grid.spec.ts` verificando las 2 pestañas, paginación de 10, filtros, ausencia de Harnesses, Watchdog uniforme y toggle de modelo; ejecutar `npm --prefix frontend run test:e2e -- admin-models-ag-grid.spec.ts admin-models-toggle.spec.ts` y `npm --prefix frontend run build`.
