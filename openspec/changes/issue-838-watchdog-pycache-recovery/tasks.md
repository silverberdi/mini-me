# Tasks

## 1. Identidad de contenido y limpieza acotada

- [ ] 1.1 Extender `purge_transient_generated_artifacts` en `src/minime/services/candidate_manifest.py` con parámetro opcional `target_paths: Sequence[str | Path] | None = None` que conserve el barrido previo cuando sea `None` y, cuando se especifiquen rutas, valide antes de borrar que cada ruta es un archivo regular `.pyc`/`.pyo` no rastreado dentro de `__pycache__/`, sin symlinks (ni en archivo ni en padres dentro del worktree) ni escapes fuera del worktree, eliminando solo esas rutas y los directorios `__pycache__` que queden vacíos.
- [ ] 1.2 Añadir un helper determinista de digest de contenido en `src/minime/services/candidate_manifest.py` (`compute_worktree_content_digest` o equivalente) que combine `HEAD` SHA, árbol del índice (`git write-tree`) y archivos modificados/no rastreados descontando únicamente bytecode no rastreado bajo `__pycache__/`.
- [ ] 1.3 Persistir `test_worktree_path`, `test_head_sha` (`pre_rescue_head_sha`), `test_index_tree_sha` y `test_content_digest` junto con `test_evidence` en `RUNNING_TESTS` (`src/minime/services/orchestration_coordinator.py`) y validar al entrar a `VERIFYING` que el árbol congelado (`post_rescue_candidate_sha`) corresponde exactamente al contenido probado.

## 2. Reserva con fencing, rescate y reentrada tolerante a reinicios

- [ ] 2.1 Añadir en `src/minime/services/watchdog_service.py` la inspección y elegibilidad determinista para Runs detenidos en `RUNNING_TESTS` sin `current_candidate_sha` y sin proceso activo: validar `test_evidence` (`exit_code=0`) e identidad de contenido (`test_content_digest` actual descontando solo la caché), e inspeccionar `git status --porcelain --untracked-files=all -z`; rechazar sin borrar nada ni mutar estado si el contenido difiere o si existe cualquier cambio rastreado, staged, symlink, ruta fuera del worktree o residuo ambiguo.
- [ ] 2.2 Adquirir reserva exclusiva en `uow.claims` (`acquire_or_reacquire` + `validate_cas`) antes de borrar cualquier archivo, revalidar todas las precondiciones bajo esa reserva y abortar sin mutaciones si otro worker posee el claim o si se pierde el fencing token.
- [ ] 2.3 Habilitar en `src/minime/cli/main.py` (`accepted_recovery_action`) y en `src/minime/services/orchestration_coordinator.py` la ejecución acotada de rescate para `running_tests`: ejecutar `purge_transient_generated_artifacts(..., target_paths=verified_paths)`, persistir checkpoint durable `pycache_recovery` (`CLEANED`) bajo reserva, verificar worktree limpio y `pre_rescue_head_sha` intacto, y reentrar el mismo Run (incluso tras reinicio entre limpieza y reentrada) hasta congelar `post_rescue_candidate_sha` y avanzar a `VERIFYING` sin repetir `Explore`, `Propose` ni `Apply` ni saltar controles.
- [ ] 2.4 Proteger la reentrada contra bucles en `src/minime/services/orchestration_coordinator.py`: reutilizar la evidencia de pruebas verificada por identidad de contenido durante la recuperación y detenerse fail-closed sin reintentos si la caché `__pycache__` reaparece antes de congelar el candidato.

## 3. Registro único en Mejora Continua

- [ ] 3.1 Persistir y actualizar un único registro en `watchdog_diagnoses` (`Mejora Continua`, con `improvement_suggestion` no nulo y deduplicado por `event_identity`) con proyecto, run, etapa, `pre_rescue_head_sha`, `post_rescue_candidate_sha`, causa, evidencia, acción, origen Watchdog y resultado real (`recuperado`, `bloqueado` o `no aplicable`), marcándolo como `recuperado` únicamente tras verificar que el mismo Run avanzó a `VERIFYING` con `current_candidate_sha` congelado.

## 4. Verificación enfocada en entorno privado

- [ ] 4.1 Añadir pruebas enfocadas en `tests/test_watchdog_pycache_recovery.py` y `tests/test_candidate_manifest_and_diagnostics.py` cubriendo: rescate exitoso con PostgreSQL aislado y ejecutable controlado en la frontera de proveedor sin consumo de modelos; mismo `HEAD` pero contenido distinto en worktree o índice (rechazo sin reutilizar pruebas ni borrar); rechazo ante archivo rastreado modificado, symlink, ruta fuera del worktree o residuo ambiguo; dos observadores concurrentes compitiendo por la reserva y pérdida de fencing; reinicio/interrupción entre borrado y reentrada; corte fail-closed sin bucle si la caché reaparece; e idempotencia con un único registro en Mejora Continua.
- [ ] 4.2 Ejecutar las pruebas acotadas `pytest tests/test_candidate_manifest_and_diagnostics.py tests/test_watchdog_pycache_recovery.py` y validar el estado OpenSpec con `openspec validate issue-838-watchdog-pycache-recovery --strict`.
