# Tasks

## 1. Contratos y pruebas de retiro

- [x] 1.1 Actualizar las pruebas focalizadas de `tests/test_project_rotation_selector.py` y `tests/test_project_admission_policy.py` para cubrir autorización independiente A/B con valores legado divergentes, pausas sin propagación, admisión paralela y ausencia de mutación por la ruta retirada; verificar con `pytest tests/test_project_rotation_selector.py tests/test_project_admission_policy.py`.
- [x] 1.2 Actualizar `frontend/tests/project-execution-pause.test.mjs` y `frontend/e2e/project-rotation.spec.ts` para expresar ausencia del selector/literal, ausencia de la request global y conservación de `Activo`/pausas; verificar con `node --test frontend/tests/project-execution-pause.test.mjs`.

## 2. Retiro backend y preservación de admisión

- [x] 2.1 Retirar la ruta global `/api/v1/system/rotation`, `ProjectService.set_rotation_enabled` y sus consumidores directos, manteniendo la mutación individual y la pausa global de seguridad; verificar la no disponibilidad y cero efectos mediante una prueba focalizada en `tests/test_project_rotation_selector.py`.
- [x] 2.2 Retirar la dependencia ejecutable de `rotation_enabled` en selector, defaults, modelos/proyecciones y fixtures únicamente donde el inventario demuestre que es obsoleta, sin migrar ni reescribir datos persistidos; verificar con `pytest tests/test_project_rotation_selector.py tests/test_project_admission_policy.py`.
- [ ] 2.3 Confirmar que el scheduler conserva selección paralela por `is_executor`, FIFO, pausas y cupos compartidos sin tocar #837; verificar con `pytest tests/test_issue_816_parallel_admission_e2e.py`.
  - Apply evidence (2026-12-31): `pytest -q tests/test_issue_816_parallel_admission_e2e.py` exited 0 with `1 skipped` because the required private Issue 816 fixture variables are absent (`MINIME_ISSUE_816_DATABASE_NAME`, repositories, worktrees and expected issue numbers). The real E2E remains unverified and this task stays open.

## 3. Retiro frontend

- [x] 3.1 Retirar del encabezado de `frontend/src/app/features/proyectos/proyectos.component.ts` el checkbox, literal y manejadores `isRotationEnabled()`/`toggleRotation()`, conservando `+ Nuevo Proyecto`, AG Grid, modal, indicadores de pausa y `Activo`; verificar con `node --test frontend/tests/project-execution-pause.test.mjs frontend/tests/proyectos-ag-grid.test.mjs`.
- [x] 3.2 Ejecutar la prueba de navegador real focalizada para comprobar render, ausencia del control y URL, operación individual y efectos visibles: `npm --prefix frontend run test:e2e -- e2e/project-rotation.spec.ts e2e/proyectos-ag-grid.spec.ts`.

## 4. Verificación de integración del Change

- [ ] 4.1 Repetir las regresiones backend después del retiro y conservar evidencia de invocación, código de salida y efectos observados: `pytest tests/test_project_rotation_selector.py tests/test_project_admission_policy.py tests/test_issue_816_parallel_admission_e2e.py`.
  - Apply evidence (2026-12-31): exact command `pytest -q tests/test_project_rotation_selector.py tests/test_project_admission_policy.py tests/test_issue_816_parallel_admission_e2e.py` exited 0 with `14 passed, 1 skipped`; the required E2E was skipped for the missing private fixture, so this is not passing proof of the full regression. The repeated preflight `scripts/db_preflight.py --env-name test --env-var MINIME_TEST_DATABASE_URL --expected-db minime_test --forbidden-dbs minime --repo-root .` exited 0 (`DB_PREFLIGHT_OK`, database `minime_test`, role `minime_test_app`, revision `req880_review_cache_usage`), so the previously reported forbidden-database access is not present in this environment. Candidate-specific integration effects remain unverified because the real Issue 816 fixture is unavailable; this task stays open.
- [x] 4.2 Repetir las pruebas frontend focalizadas después del retiro, incluyendo la prueba de navegador real: `node --test frontend/tests/project-execution-pause.test.mjs frontend/tests/proyectos-ag-grid.test.mjs` y `npm --prefix frontend run test:e2e -- e2e/project-rotation.spec.ts e2e/proyectos-ag-grid.spec.ts`.
