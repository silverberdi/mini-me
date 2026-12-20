# Proposal

## Why

En la ejecución piloto de `Pilopia/multiplo#254` (`req-254-pilopia-usar-el-svg-oficial-del-footer-d`, run `a05c4b02-18d8-4a18-8b45-fcbef1b7ed82`), el `tasks.md` generado en `PROPOSE` incluyó la tarea `3.3`:

> `Ejecutar las suites declaradas npm run test y npm run test:e2e con red externa bloqueada...`

Esto provocó que en `APPLY` y `VERIFY` (y en el `apply-test-gate`) se ejecutara la **regresión E2E completa** del repositorio (`95` tests en Chromium: `request-83..86`, `request-145`, `request-149`, `request-150`, etc.) para un cambio puntual al SVG del footer, disparando latencia innecesaria, consumo de tokens y un `PROVIDER_TIMEOUT` (`1014007 ms`).

Las primeras pruebas E2E de implementación (`APPLY` / `VERIFY`) **siempre** deben ejecutarse **únicamente sobre lo solicitado en el Change**, nunca una regresión completa del repositorio.

## What Changes

- **Generación y validación en `PROPOSE`:**
  - Reforzar las instrucciones de `PROPOSE` (`orchestration_coordinator.py` y `openspec/config.yaml`) para prohibir tareas de `tasks.md` que invoquen suites globales del repositorio (`npm run test:e2e`, `npm run test`, `npm test`, `pytest` sin ruta acotada, etc.) en lugar de archivos/specs acotados al Change.
  - Añadir una guarda determinista sobre `tasks.md` generado/revisado en `PROPOSE` que detecte comandos de suite global sin acotación y rechace/devuelva el artefacto para acotarlo antes de aprobar `PROPOSE`.
- **Prompts y selector de pruebas en `APPLY` / `VERIFY`:**
  - Alinear los prompts de `APPLY` y `VERIFY` en `orchestration_coordinator.py` para exigir ejecución acotada únicamente a las pruebas/specs unitarias y E2E de lo solicitado en el Change.
  - En `CandidateTestResolver`, cuando existan archivos de prueba Node/JS cambiados o añadidos en el candidato (sin `project.checks` explícitos), priorizar la ejecución acotada de esos archivos de prueba en lugar de disparar `npm run test:e2e` global.
- **Coherencia con `AGENTS.md`:**
  - Actualizar la regla en `AGENTS.md` para que aplique de forma general a las E2E iniciales de implementación (`APPLY` / `VERIFY`), no solo a "Changes verticales acotados".

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `openspec-propose-task-scope`: prohibir y rechazar en `PROPOSE` tareas de `tasks.md` que declaren suites globales del repositorio en `APPLY`/`VERIFY`.
- `openspec-native-apply-and-verify`: acotar prompts de `APPLY`/`VERIFY` y la selección automática de pruebas Node/JS en `APPLY` únicamente a los archivos/specs pertinentes al Change.

## Impact

- Código y configuración: `AGENTS.md`, `openspec/config.yaml`, `src/minime/services/orchestration_coordinator.py`, `src/minime/services/candidate_test_resolver.py`.
- Pruebas: nuevas pruebas unitarias acotadas en `tests/test_change_scoped_e2e_policy.py` cubriendo rechazo de suites globales en `tasks.md`, prompts de `PROPOSE`/`APPLY`/`VERIFY`, y selección acotada en `CandidateTestResolver`.
- Sin cambios de esquema PostgreSQL ni migraciones Alembic.
