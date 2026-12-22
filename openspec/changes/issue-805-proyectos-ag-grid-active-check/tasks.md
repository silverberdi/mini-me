# Tasks

## 1. Reemplazo de tarjetas en Proyectos por AG Grid y check único Activo

- [x] 1.1 Actualizar `frontend/src/app/features/proyectos/proyectos.component.ts` y `frontend/src/app/app.routes.ts` (lazy load) para: (a) compactar el header retirando la tarjeta exterior y el subtítulo, (b) reemplazar la grilla de tarjetas por `ag-grid-angular` (`minimeAgGridTheme`, paginado a 10 proyectos/página, filtros en Proyecto, Repositorio, Estado y Activo), (c) implementar `ProjectActiveCellComponent` y `toggleProjectActive()` unificando activación y participación (`/resume`/`/pause` + `/participation`) sin abrir el modal al pulsar el check, y (d) abrir el modal de detalle al hacer clic en la fila; crear `frontend/tests/proyectos-ag-grid.test.mjs` y verificar con `npm --prefix frontend test -- tests/proyectos-ag-grid.test.mjs` y `npm --prefix frontend run build`.

## 2. Verificación E2E acotada

- [x] 2.1 Crear y ejecutar `frontend/e2e/proyectos-ag-grid.spec.ts` verificando: (a) paginación a 10 proyectos sin tarjetas ni botón "Autorizar participación", (b) filtrado por Proyecto/Estado/Activo, (c) activar/desactivar mediante el checkbox `Activo` sin abrir el modal (incluyendo rechazo honesto ante fallo del backend), y (d) apertura del modal de detalle al hacer clic en la fila; ejecutar `npm --prefix frontend run test:e2e -- proyectos-ag-grid.spec.ts` y `npm --prefix frontend run build`.
