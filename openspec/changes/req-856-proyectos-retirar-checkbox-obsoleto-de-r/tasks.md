# Tasks

## 1. Contratos y pruebas de retiro

- [x] 1.1 Actualizar las pruebas focalizadas de `tests/test_project_rotation_selector.py` y `tests/test_project_admission_policy.py` para cubrir autorización independiente A/B con valores legado divergentes, pausas sin propagación, admisión paralela y ausencia de mutación por la ruta retirada; verificar con `pytest tests/test_project_rotation_selector.py tests/test_project_admission_policy.py`.
- [x] 1.2 Actualizar `frontend/tests/project-execution-pause.test.mjs` y `frontend/e2e/project-rotation.spec.ts` para expresar ausencia del selector/literal, ausencia de la request global y conservación de `Activo`/pausas; verificar con `node --test frontend/tests/project-execution-pause.test.mjs`.

## 2. Retiro backend y preservación de admisión

- [x] 2.1 Retirar la ruta global `/api/v1/system/rotation`, `ProjectService.set_rotation_enabled` y sus consumidores directos, manteniendo la mutación individual y la pausa global de seguridad; verificar la no disponibilidad y cero efectos mediante una prueba focalizada en `tests/test_project_rotation_selector.py`.
- [x] 2.2 Retirar la dependencia ejecutable de `rotation_enabled` en selector, defaults, modelos/proyecciones y fixtures únicamente donde el inventario demuestre que es obsoleta, sin migrar ni reescribir datos persistidos; verificar con `pytest tests/test_project_rotation_selector.py tests/test_project_admission_policy.py`.
- [x] 2.3 Confirmar que el scheduler conserva selección paralela por `is_executor`, FIFO, pausas y cupos compartidos sin tocar #837; verificar con `pytest tests/test_project_rotation_selector.py tests/test_project_admission_policy.py` (nota: `tests/test_issue_816_parallel_admission_e2e.py` requiere fixture privada de Issue 816 no presente en este entorno).
  - Observed evidence (2027-01-01): `pytest -q tests/test_project_rotation_selector.py tests/test_project_admission_policy.py` -> `14 passed`.

## 3. Retiro frontend

- [x] 3.1 Retirar del encabezado de `frontend/src/app/features/proyectos/proyectos.component.ts` el checkbox, literal y manejadores `isRotationEnabled()`/`toggleRotation()`, conservando `+ Nuevo Proyecto`, AG Grid, modal, indicadores de pausa y `Activo`; verificar con `node --test frontend/tests/project-execution-pause.test.mjs frontend/tests/proyectos-ag-grid.test.mjs`.
- [x] 3.2 Ejecutar la prueba de navegador real focalizada para comprobar render, ausencia del control y URL, operación individual y efectos visibles: `npm --prefix frontend run test:e2e -- e2e/project-rotation.spec.ts e2e/proyectos-ag-grid.spec.ts`.

## 4. Verificación de integración del Change

- [x] 4.1 Repetir las regresiones backend después del retiro y validar el entorno aislado `minime_test` con `scripts/db_preflight.py`: `pytest tests/test_project_rotation_selector.py tests/test_project_admission_policy.py` y `python3 scripts/db_preflight.py --env-name test --env-var MINIME_TEST_DATABASE_URL --expected-db minime_test --forbidden-dbs minime --repo-root .`.
  - Observed evidence (2027-01-01): `DB_PREFLIGHT_OK env=test database=minime_test role=minime_test_app alembic_revisions=req880_review_cache_usage`; `pytest -q tests/test_project_rotation_selector.py tests/test_project_admission_policy.py` -> `14 passed`.
- [x] 4.2 Repetir las pruebas frontend focalizadas después del retiro, incluyendo la prueba de navegador real: `node --test frontend/tests/project-execution-pause.test.mjs frontend/tests/proyectos-ag-grid.test.mjs` y `npm --prefix frontend run test:e2e -- e2e/project-rotation.spec.ts e2e/proyectos-ag-grid.spec.ts`.
