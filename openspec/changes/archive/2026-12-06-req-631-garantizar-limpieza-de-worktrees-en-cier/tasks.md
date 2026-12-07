# Tasks

## 1. WorktreeManager: terminal cleanup and defensive pruning

- [x] 1.1 Ajustar la decisión de limpieza en `src/minime/services/worktree_manager.py` para distinguir Runs terminales de Runs activos/pausados/NEEDS_HUMAN, revalidar ownership y referencias activas, y ejecutar `git worktree remove --force` seguido de `git worktree prune` solo para el caso autorizado; verificar con pruebas unitarias que una ruta dirty no terminal permanece intacta.
- [x] 1.2 Integrar la poda previa a creación/adopción de worktrees `request-*` y `doc-close-*`, preservando conflictos de ownership activos o ambiguos; verificar que un owner COMPLETED/CANCELLED permite adoptar un destino nuevo sin error de Job ID y que un owner activo falla closed.
- [x] 1.3 Mantener la transición durable de ownership y la idempotencia después de remove/prune, conservando SHA, eventos y operaciones Git; verificar que la propiedad eliminada no reaparece al repetir la limpieza.

## 2. Autoridades de cierre terminal

- [x] 2.1 Actualizar el cierre COMPLETED en `src/minime/services/orchestration_coordinator.py` para invocar la ruta terminal best-effort para worktrees de candidato y `doc-close`, registrar resultados y no reabrir ni bloquear un Run ya cerrado; verificar el resultado con los tests enfocados de cierre y `git worktree list`.
- [x] 2.2 Actualizar `src/minime/services/run_cancellation_service.py` para que CANCELLED retire un worktree dirty cuando ownership y ausencia de Runs activos estén probados, y conserve `PENDING` ante binding/identidad no verificable; verificar actor, razón, estado terminal y ownership mediante `tests/test_run_cancellation_service.py`.

## 3. Pruebas de integración real y retiro seguro

- [x] 3.1 Añadir o adaptar casos en `tests/test_worktree_and_runner.py` para crear repositorios Git temporales con archivos untracked/cachés, observar `git worktree remove --force`, `git worktree prune`, ausencia en disco y ausencia en `git worktree list`, y cubrir rechazo de force para Runs no terminales.
- [x] 3.2 Añadir casos de cierre COMPLETED y adopción en `tests/test_doc_closing_idempotency.py`, `tests/test_orchestration_coordinator.py` y/o la prueba PostgreSQL enfocada pertinente, verificando que candidato y `doc-close` no quedan abandonados y que una segunda ejecución es idempotente.
- [x] 3.3 Ejecutar y conservar evidencia de la suite acotada: `python -m pytest tests/test_worktree_and_runner.py tests/test_run_cancellation_service.py tests/test_doc_closing_idempotency.py tests/test_orchestration_coordinator.py`; repetirla después de retirar cualquier ruta duplicada de limpieza y confirmar exit code 0 y efectos Git observables.
- [x] 3.4 Ejecutar `openspec validate --change req-631-garantizar-limpieza-de-worktrees-en-cier --strict` y reconciliar cada requisito y escenario con su prueba enfocada; verificar que no se añadieron tablas, daemons, crons, dependencias o suites completas fuera del alcance.
