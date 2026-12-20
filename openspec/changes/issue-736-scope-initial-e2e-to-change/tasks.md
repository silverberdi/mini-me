# Tasks: issue-736-scope-initial-e2e-to-change

## 1. Política y reglas de OpenSpec
- [x] 1.1 Actualizar `AGENTS.md` para establecer que toda E2E inicial de implementación (`APPLY`/`VERIFY`) y toda tarea de verificación en `tasks.md` debe acotarse únicamente a los archivos o specs solicitados en el Change (sin restringirlo solo a "Changes verticales acotados").
- [x] 1.2 Actualizar `openspec/config.yaml` para alinear la regla general de acotación de `tasks.md` y corregir el quoting YAML de la línea afectada para eliminar el warning del CLI `openspec`.

## 2. Guardia en PROPOSE y prompts de APPLY/VERIFY
- [x] 2.1 Actualizar el prompt de `PROPOSE` en `src/minime/services/orchestration_coordinator.py` para prohibir suites completas sin acotación en `tasks.md` y exigir comandos acotados a los archivos/specs del Change.
- [x] 2.2 Implementar validación determinística de `tasks.md` en `PROPOSE` que rechace comandos de suite completa sin acotación (`npm run test:e2e`, `npm run test`, `npm test`, `pytest` sin ruta) y acepte comandos debidamente acotados.
- [x] 2.3 Actualizar los prompts de `APPLY` y `VERIFY` en `src/minime/services/orchestration_coordinator.py` para instruir explícitamente que las pruebas iniciales de implementación y verificación pre-PR se acoten al alcance solicitado en el Change.

## 3. Acotación en CandidateTestResolver
- [x] 3.1 Actualizar `CandidateTestResolver.resolve` en `src/minime/services/candidate_test_resolver.py` para que, en ausencia de `project_checks` explícitos y cuando `changed_paths` incluya archivos de prueba JS/Node, seleccione una ejecución acotada a esos archivos en lugar de la suite completa del repositorio.

## 4. Verificación acotada al Change
- [x] 4.1 Agregar pruebas unitarias en `tests/test_change_scoped_e2e_policy.py` cubriendo: rechazo de `tasks.md` con suites globales, aceptación de `tasks.md` con comandos acotados, contenido de prompts de `PROPOSE`/`APPLY`/`VERIFY`, y selección acotada en `CandidateTestResolver.resolve`.
- [x] 4.2 Ejecutar `.venv/bin/ruff check src/minime/services/orchestration_coordinator.py src/minime/services/candidate_test_resolver.py tests/test_change_scoped_e2e_policy.py`.
- [x] 4.3 Ejecutar `.venv/bin/pytest tests/test_change_scoped_e2e_policy.py -q`.
- [x] 4.4 Ejecutar `openspec validate issue-736-scope-initial-e2e-to-change --strict`.
