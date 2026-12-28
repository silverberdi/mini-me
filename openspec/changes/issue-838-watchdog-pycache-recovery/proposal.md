## Why

En ejecuciones reales con pruebas Python (caso observado en #830 / PR #833, Run `59489742-8bdf-47a5-b894-da68914f885b`), un Run puede completar `Apply` y pasar las pruebas en `RUNNING_TESTS` (`exit_code=0`), pero quedar detenido antes de congelar su candidato porque pytest dejó bytecode no rastreado en `__pycache__/` (`Candidate commit did not leave a clean worktree`). Hoy Watchdog no tiene una ruta determinista, segura e idempotente para rescatar ese mismo Run sin consumir modelos, sin borrar otros cambios y sin reejecutar etapas previas ni caer en bucles.

## What Changes

- Añadir un playbook/recuperación mecánica acotada en Watchdog para Runs detenidos en `RUNNING_TESTS` tras pruebas exitosas cuando el único residuo en el worktree administrado es bytecode nuevo no rastreado dentro de `__pycache__/`.
- Extender `purge_transient_generated_artifacts` (`src/minime/services/candidate_manifest.py`) con un modo opcional de rutas verificadas (`target_paths`) que valide tipo de archivo, ausencia de symlinks y confinamiento estricto dentro del worktree antes de borrar únicamente los archivos verificados.
- Exigir precondiciones estrictas antes de limpiar: etapa `RUNNING_TESTS`, evidencia de pruebas exitosas (`exit_code=0`) ligada al mismo worktree y `HEAD` SHA, ausencia de proceso activo probada y ausencia total de archivos rastreados modificados, symlinks, rutas fuera del worktree o residuos ambiguos.
- Verificar worktree limpio y `HEAD` SHA intacto tras la limpieza, habilitar la reentrada del mismo Run por el flujo normal del scheduler/coordinador hasta congelar el candidato y avanzar a `VERIFYING` (sin repetir `Explore`, `Propose` ni `Apply` ni saltar controles), y detenerse fail-closed sin bucle si la caché reaparece.
- Persistir un único registro en **Mejora Continua** (`watchdog_diagnoses`) por proyecto/run/etapa/SHA con causa, evidencia, acción, origen Watchdog y resultado real (`recuperado`, `bloqueado` o `no aplicable`), marcándolo como `recuperado` únicamente tras verificar que el mismo Run avanzó.

### Non-Goals

- No cambiar `.gitignore`, reglas de congelación de candidato, ni el origen de generación de caché en `_run_automated_tests` (la prevención de caché se evalúa aparte).
- No usar `git clean` global ni tocar symlinks, archivos rastreados o residuos ambiguos.
- No crear un nuevo Run, no repetir `Explore`/`Propose`/`Apply`, no consumir modelos para esta regresión y no tocar #831 ni producción.

## Capabilities

### New Capabilities

### Modified Capabilities

- `run-stall-watchdog`: Añadir recuperación mecánica acotada para `RUNNING_TESTS` bloqueado únicamente por bytecode no rastreado en `__pycache__/` tras pruebas exitosas, con denegación ante residuos ambiguos, prevención de bucles si la caché reaparece y registro único en Mejora Continua ligado al avance real del Run.

## Impact

- `src/minime/services/candidate_manifest.py`: extensión opcional de `purge_transient_generated_artifacts` para borrado acotado a rutas verificadas dentro del worktree.
- `src/minime/services/watchdog_service.py`: detección/elegibilidad determinista para caché posterior a pruebas en `RUNNING_TESTS` y registro único/actualización de resultado real en `watchdog_diagnoses` (Mejora Continua).
- `src/minime/services/orchestration_coordinator.py` y `src/minime/cli/main.py`: ejecución del playbook/remediación acotada, verificación de worktree limpio + SHA intacto, habilitación de reentrada normal para `running_tests` y corte fail-closed si la caché reaparece.
- Pruebas enfocadas en entorno privado con PostgreSQL aislado y ejecutable controlado en la frontera de proveedor, sin consumo de modelos.
