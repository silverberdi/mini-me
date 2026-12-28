# Tasks

## 1. Limpieza acotada y verificación de artefactos

- [ ] 1.1 Extender `purge_transient_generated_artifacts` en `src/minime/services/candidate_manifest.py` con parámetro opcional `target_paths: Sequence[str | Path] | None = None` que conserve intacto el barrido previo cuando sea `None` y, cuando se especifiquen rutas, valide antes de borrar que cada ruta es un archivo regular `.pyc`/`.pyo` no rastreado dentro de `__pycache__/`, sin symlinks ni escapes fuera del worktree, eliminando solo esas rutas y los directorios `__pycache__` que queden vacíos.
- [ ] 1.2 Registrar `test_worktree_path` y `test_head_sha` junto con `test_evidence` al guardar resultados exitosos en `RUNNING_TESTS` (`src/minime/services/orchestration_coordinator.py`) para comprobar que la evidencia de pruebas corresponde exactamente al mismo worktree y `HEAD` SHA.

## 2. Detección, rescate y reentrada Watchdog sin bucles

- [ ] 2.1 Añadir en `src/minime/services/watchdog_service.py` la inspección y elegibilidad determinista para Runs detenidos en `RUNNING_TESTS` sin `current_candidate_sha` y sin proceso activo: validar evidencia de pruebas exitosas (`exit_code=0`) en el mismo worktree y `HEAD` SHA e inspeccionar `git status --porcelain --untracked-files=all -z` entrada por entrada; rechazar sin borrar nada ni mutar estado si existe cualquier cambio rastreado, staged, symlink, ruta fuera del worktree o residuo ambiguo.
- [ ] 2.2 Habilitar en `src/minime/cli/main.py` (`accepted_recovery_action`) y en `src/minime/services/orchestration_coordinator.py` la ejecución acotada de rescate para `running_tests`: invocar `purge_transient_generated_artifacts(..., target_paths=verified_paths)`, verificar worktree limpio (`git status --porcelain --untracked-files=all` vacío) y `HEAD` SHA intacto, y reentrar el mismo Run por la vía normal hasta congelar el candidato y avanzar a `VERIFYING` sin repetir `Explore`, `Propose` ni `Apply` ni saltar controles.
- [ ] 2.3 Proteger la reentrada contra bucles en `src/minime/services/orchestration_coordinator.py`: reutilizar la evidencia de pruebas verificada para ese mismo worktree y `HEAD` SHA durante la recuperación y detenerse fail-closed sin reintentos si la caché `__pycache__` reaparece antes de congelar el candidato.

## 3. Registro único en Mejora Continua

- [ ] 3.1 Persistir y actualizar un único registro en `watchdog_diagnoses` (`Mejora Continua`, con `improvement_suggestion` no nulo y deduplicado por `event_identity`) con proyecto, run, etapa, SHA, causa, evidencia, acción, origen Watchdog y resultado real (`recuperado`, `bloqueado` o `no aplicable`), marcándolo como `recuperado` únicamente tras verificar que el mismo Run avanzó a `VERIFYING` con `current_candidate_sha` congelado.

## 4. Verificación enfocada en entorno privado

- [ ] 4.1 Añadir pruebas enfocadas en `tests/test_watchdog_pycache_recovery.py` y `tests/test_candidate_manifest_and_diagnostics.py` cubriendo: rescate exitoso con PostgreSQL aislado y ejecutable controlado en la frontera de proveedor sin consumo de modelos; rechazo sin borrado ante archivo rastreado modificado, symlink, ruta fuera del worktree o residuo ambiguo; corte fail-closed sin bucle si la caché reaparece; e idempotencia ante observación repetida con un único registro en Mejora Continua.
- [ ] 4.2 Ejecutar las pruebas acotadas `pytest tests/test_candidate_manifest_and_diagnostics.py tests/test_watchdog_pycache_recovery.py` y validar el estado OpenSpec con `openspec validate issue-838-watchdog-pycache-recovery --strict`.
