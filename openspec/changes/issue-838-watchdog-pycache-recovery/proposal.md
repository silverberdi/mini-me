## Why

En ejecuciones reales con pruebas Python (caso observado en #830 / PR #833, Run `59489742-8bdf-47a5-b894-da68914f885b`), un Run puede completar `Apply` y pasar las pruebas en `RUNNING_TESTS` (`exit_code=0`), pero quedar detenido antes de congelar su candidato porque pytest dejó bytecode no rastreado en `__pycache__/` (`Candidate commit did not leave a clean worktree`). Hoy Watchdog no tiene una ruta determinista, reservada, ligada al contenido real e idempotente para rescatar ese mismo Run sin consumir modelos, sin borrar otros cambios y sin reejecutar etapas previas ni caer en bucles.

## What Changes

- Extender `purge_transient_generated_artifacts` (`src/minime/services/candidate_manifest.py`) con un modo opcional de rutas verificadas (`target_paths`) que valide tipo de archivo regular `.pyc`/`.pyo` bajo `__pycache__/`, ausencia de symlinks y confinamiento estricto dentro del worktree antes de borrar únicamente los archivos verificados.
- Vincular la evidencia de pruebas en `RUNNING_TESTS` al **contenido exacto** probado (árbol/índice/worktree descontando únicamente bytecode en `__pycache__/`, junto con `test_worktree_path` y `test_head_sha`), distinguiendo el `pre_rescue_head_sha` del `post_rescue_candidate_sha` congelado hacia `VERIFYING`; si no puede demostrarse identidad de contenido, no reutilizar las pruebas ni rescatar.
- Reservar el rescate **antes del primer borrado** mediante la autoridad existente de claims con fencing (`uow.claims.acquire_or_reacquire` + `validate_cas`) y revalidar todas las precondiciones bajo esa reserva; soportar recuperación tras reinicio entre limpieza y reentrada sin repetir borrados ni competir entre workers.
- Habilitar la reentrada normal del mismo Run en `RUNNING_TESTS` hasta congelar el candidato y avanzar a `VERIFYING` (sin repetir `Explore`, `Propose` ni `Apply` ni saltar controles), deteniéndose fail-closed sin bucle si la caché reaparece.
- Distinguir una única ejecución efectiva (controlada por claim/fencing y guarda durable) de un único registro en **Mejora Continua** (`watchdog_diagnoses`), marcado como `recuperado` únicamente tras verificar que el mismo Run avanzó.

### Non-Goals

- No cambiar `.gitignore`, reglas de congelación de candidato, el `.pyc` rastreado del #831 ni el origen de generación de caché en `_run_automated_tests`.
- No usar `git clean` global ni tocar symlinks, archivos rastreados o residuos ambiguos.
- No crear un nuevo Run, no repetir `Explore`/`Propose`/`Apply`, no consumir modelos para esta regresión y no tocar #831 ni producción.

## Capabilities

### New Capabilities

### Modified Capabilities

- `run-stall-watchdog`: Añadir recuperación mecánica reservada y acotada para `RUNNING_TESTS` bloqueado únicamente por bytecode no rastreado en `__pycache__/` tras pruebas exitosas, ligada a identidad verificada de contenido, con denegación ante residuos ambiguos o contenido divergente, recuperación tras reinicio, exclusión mutua ante concurrencia y registro único en Mejora Continua ligado al avance real del Run.

## Impact

- `src/minime/services/candidate_manifest.py`: extensión opcional de `purge_transient_generated_artifacts` para borrado acotado a rutas verificadas y helper de digest de contenido descontando caché transitoria.
- `src/minime/services/watchdog_service.py`: detección/elegibilidad determinista para caché posterior a pruebas en `RUNNING_TESTS` y registro único/actualización de resultado real en `watchdog_diagnoses` (Mejora Continua).
- `src/minime/services/orchestration_coordinator.py` y `src/minime/cli/main.py`: captura de identidad de contenido al ejecutar pruebas, reserva con `uow.claims` (`acquire_or_reacquire` / `validate_cas`) antes de borrar, checkpoint durable entre limpieza y reentrada, reentrada normal para `running_tests` y corte fail-closed si la caché reaparece.
- Pruebas enfocadas en entorno privado con PostgreSQL aislado y ejecutable controlado en la frontera de proveedor, sin consumo de modelos.
