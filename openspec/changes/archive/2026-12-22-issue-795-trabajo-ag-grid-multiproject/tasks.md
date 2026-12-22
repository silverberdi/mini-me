# Tasks

## 1. Instalación y tema reutilizable de AG Grid

- [x] 1.1 Instalar `ag-grid-angular` y `ag-grid-community` en `frontend/package.json` y crear `frontend/src/app/shared/ag-grid-theme.ts` (y estilos globales en `frontend/src/styles.css` si aplica) alineados al tema de mini me (encabezados, filas, filtros, paginación y overlay vacío); verificar con `npm --prefix frontend run build`.

## 2. Reemplazo de tabla en Trabajo por AG Grid multiproyecto

- [x] 2.1 Actualizar `frontend/src/app/features/trabajo/trabajo.component.ts` para retirar el selector/badge de proyecto de la cabecera, ordenar `refresh.allRuns()` de más reciente a más antiguo, renderizar `ag-grid-angular` paginado a 10 registros por página, retirar las columnas `Run ID` y `Acción`, habilitar filtros en `Proyecto`, `Etapa (Stage)` y `Estado`, y conservar la navegación a `/trabajo-actual` al hacer clic en una fila; actualizar `frontend/tests/dashboard-multi-project-layout.test.mjs` y crear `frontend/tests/trabajo-ag-grid.test.mjs`, verificando con `node --test frontend/tests/dashboard-multi-project-layout.test.mjs frontend/tests/trabajo-ag-grid.test.mjs`.

## 3. Verificación E2E acotada

- [x] 3.1 Crear y ejecutar `frontend/e2e/trabajo-ag-grid.spec.ts` verificando: (a) ausencia de selector de proyecto en cabecera, (b) carga multiproyecto ordenada descendente, (c) paginación a 10 registros sin columnas `Acción` ni `Run ID`, (d) filtrado por Proyecto, Etapa y Estado, y (e) navegación a `/trabajo-actual` al hacer clic en una fila; ejecutar `npm --prefix frontend run test:e2e -- trabajo-ag-grid.spec.ts` y `npm --prefix frontend run build`.
