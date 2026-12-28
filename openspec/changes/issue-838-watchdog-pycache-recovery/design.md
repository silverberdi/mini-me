# Design

## Context

### Hallazgos de Explore (caso real #830 / PR #833)
1. **Origen del atasco en #830** (`Run 59489742-8bdf-47a5-b894-da68914f885b`, worktree `/tmp/minime-830-accept-managed/worktrees/request-6-consultar-cuantas-unidades-de-un-product`, `HEAD = 3db26777e84353967a7209653bd479732b2bafd9`):
   - `Apply` completó y el Run pasó a `OrchestrationStage.RUNNING_TESTS` (`src/minime/services/orchestration_coordinator.py:6516-6518`).
   - `_run_automated_tests` (`orchestration_coordinator.py:11964, 12122-12150`) ejecutó `CandidateTestStrategyKind.PYTHON_PYTEST` usando `AgentProcessConfinement.prepare_candidate_test_environment()` (`src/minime/services/agent_confinement.py:1657-1701`), que **no** configura `PYTHONPYCACHEPREFIX` ni llama a `purge_transient_generated_artifacts` (a diferencia de `ChecksRunner` en `src/minime/services/checks_runner.py:183, 452`).
   - `_ensure_candidate_commit` (`orchestration_coordinator.py:13400-13491`) excluye `.pyc` y `__pycache__/` de `git add`, pero luego ejecuta `git status --porcelain --untracked-files=all` (`line 13484`), falla con `GitOperationError("Candidate commit did not leave a clean worktree.")`, y el coordinador (`lines 6570-6578`) devuelve `PAUSED` en `RUNNING_TESTS` dejando `current_candidate_sha = None` y `stop_details["test_evidence"]` guardado (`exit_code=0`, `9 passed`).
2. **Evaluación de `purge_transient_generated_artifacts`** (`src/minime/services/candidate_manifest.py:50-100`):
   - Ya es llamada por `ChecksRunner.run` (`checks_runner.py:452`) y `WorktreeManager` (`worktree_manager.py:4051`).
   - En su forma actual **no permite limitar el borrado a archivos verificados**: hace `wt.rglob` sobre `__pycache__`, `.pytest_cache`, `*.pyc`, `*.pyo`, `.coverage*`, usa `shutil.rmtree(..., ignore_errors=True)` y no valida symlinks, tipo regular de archivo ni confinamiento de cada ruta resuelta dentro de `wt`.
3. **Bloqueos en la ruta Watchdog → Reentrada → Mejora Continua**:
   - `WatchdogObservationService.observe` (`src/minime/services/watchdog_service.py:137-382`) detecta el Run en `RUNNING_TESTS` sin proceso activo como `no_recent_activity`, pero el scheduler (`src/minime/cli/main.py:1244-1289`) exige `add_semantic_diagnosis` (invocación de modelo LLM; si falta o falla, `is_semantic_recovery_blocked` bloquea).
   - `main.py:1349-1354` filtra `accepted_recovery_action` solo para `{"explore", "propose", "proposal_review", "code_review"}`, ignorando `running_tests`.
   - `execute_watchdog_playbook` (`orchestration_coordinator.py:921-1030, 4528`) solo soporta playbooks `D`, `E`, `F`.
   - **Riesgo de bucle en reentrada**: en `orchestration_coordinator.py:6518-6531`, al reentrar directamente en `RUNNING_TESTS`, `outcome` es `None`, por lo que `if tests_ok is None:` vuelve a ejecutar `_run_automated_tests`, lo que recrearía `__pycache__/` y repetiría el fallo.
   - **Mejora Continua**: `/api/v1/admin/watchdog/diagnoses` (`src/minime/api/app.py:1137-1151`) consulta `uow.watchdog.list_diagnoses(..., suggestions_only=True)`, que filtra `WatchdogDiagnosisModel.improvement_suggestion.is_not(None)` (`src/minime/services/watchdog_repository.py:208-209`). Además `save_diagnosis` exige que `candidate_sha` no cambie respecto al `event_identity` persistido (`watchdog_repository.py:109-116`).

## Goals / Non-Goals

**Goals:**
- Recuperar de forma determinista y sin consumo de modelos un Run detenido en `RUNNING_TESTS` cuando solo lo bloquea bytecode no rastreado en `__pycache__/` tras pruebas exitosas.
- Reutilizar `purge_transient_generated_artifacts` añadiendo soporte opcional de borrado estricto por lista blanca de rutas verificadas.
- Garantizar la reentrada normal del mismo Run hasta congelar el candidato y avanzar a `VERIFYING`, deteniéndose fail-closed sin bucle si la caché reaparece.
- Persistir un único registro en Mejora Continua (`watchdog_diagnoses`) marcado como `recuperado` solo tras comprobar avance real del Run.

**Non-Goals:**
- Modificar `.gitignore`, `CandidateManifestService`, `_ensure_candidate_commit` ni la generación de caché en `_run_automated_tests`.
- Añadir nuevas tablas o APIs fuera de `watchdog_diagnoses` / `orchestration_stage_events` / `operator_actions`.

## Decisions

1. **Extensión retrocompatible de `purge_transient_generated_artifacts`** (`src/minime/services/candidate_manifest.py`):
   - Añadir parámetro opcional `target_paths: Sequence[str | Path] | None = None`.
   - Cuando `target_paths is None`, mantener exactamente el comportamiento actual para `ChecksRunner` y `WorktreeManager`.
   - Cuando `target_paths` se provee, validar cada ruta individualmente: rechazar (`ValueError` o fallo cerrado sin borrar nada) si es symlink (`is_symlink()` o cualquier componente padre dentro del worktree es symlink), si `resolve()` sale de `wt`, si no está dentro de un directorio `__pycache__`, si no tiene extensión `.pyc`/`.pyo`, si es un archivo rastreado por Git, o si no es archivo regular. Solo tras validar TODA la lista se eliminan esos archivos y los directorios `__pycache__` que queden vacíos.

2. **Inspección y precondiciones estrictas en Watchdog** (`src/minime/services/watchdog_service.py`):
   - Añadir un detector/evaluador determinista (Playbook `G` o `pycache_post_test_recovery` bajo `mechanical_remediation`) para Runs en `RUNNING_TESTS` sin `current_candidate_sha` y con `process_absence_proven=True`.
   - Verificar que `stop_details["test_evidence"]` existe y demuestra pruebas exitosas (`exit_code=0`, p. ej. `exit_code: 0` en el bloque de evidencia) y que el `HEAD` actual del worktree administrado coincide con el `HEAD` asociado a esa evidencia (persistiendo `test_worktree_path` y `test_head_sha` en `stop_details` al guardar `test_evidence` en `RUNNING_TESTS`, y permitiendo validar contra el worktree administrado del Run).
   - Inspeccionar `git status --porcelain --untracked-files=all -z` en el worktree administrado y verificar entrada por entrada con `lstat`/tipo: si hay cualquier entrada distinta de archivos regulares `.pyc`/`.pyo` nuevos y no rastreados bajo `__pycache__/` dentro del worktree (p. ej. modificaciones rastreadas, staging, symlinks, archivos fuera del worktree, archivos no bytecode dentro de `__pycache__/`), no borrar nada y registrar `bloqueado` (o `no aplicable` si no aplica la etapa/evidencia) sin mutar el Run.
   - Esta ruta determinista no requiere llamada a modelo LLM (funciona sin `provider_id` ni consumo de tokens).

3. **Ejecución acotada, reentrada normal y corte sin bucle** (`src/minime/services/orchestration_coordinator.py` y `src/minime/cli/main.py`):
   - En `main.py:1349-1354`, incluir `"running_tests"` en el conjunto de etapas elegibles para `accepted_recovery_action` (`RETRY` de Watchdog).
   - En `orchestration_coordinator.py`, al ejecutar la recuperación de Watchdog para `RUNNING_TESTS` (antes de congelar el candidato):
     - Re-verificar las precondiciones en el worktree administrado y el `HEAD` SHA.
     - Llamar a `purge_transient_generated_artifacts(worktree_path, target_paths=verified_paths)`.
     - Verificar `git status --porcelain --untracked-files=all` vacío y `git rev-parse HEAD` intacto.
     - Reutilizar la evidencia de pruebas ya verificada para ese mismo `worktree_path` y `HEAD` SHA en esa reentrada controlada (evitando re-ejecutar `_run_automated_tests` sobre el mismo SHA limpio) para proceder por la vía normal a `_ensure_candidate_commit` → `current_candidate_sha` → `VERIFYING`.
     - Si al intentar congelar (`_ensure_candidate_commit` o comprobación previa a `VERIFYING`) vuelve a aparecer `__pycache__/` o cualquier suciedad, marcar una guarda durable en `stop_details` (p. ej. `pycache_recovery_attempted_sha`) y detenerse fail-closed (`PAUSED` / `HUMAN_REQUIRED`) sin reintentar en bucle.

4. **Registro único en Mejora Continua y transición a `recuperado`** (`src/minime/services/watchdog_service.py` y `watchdog_repository.py`):
   - Persistir el diagnóstico en `watchdog_diagnoses` con `improvement_suggestion` descriptivo no nulo (para visibilidad en `/mejora-continua`), `root_cause="post_test_pycache_dirty"` (o equivalente en `evidence`), `affected_component="verification"`, `candidate_sha` consistente con `event_identity`, y `evidence` con `project_id`, `run_id`, `stage`, `worktree_head_sha`, `cause`, `action`, `origin="watchdog"`, y `outcome` (`"pending"` / `"bloqueado"` / `"no aplicable"`).
   - Actualizar el mismo registro (por `diagnosis["id"]` via `update_diagnosis`) a `outcome="recuperado"` y `status="RECOVERED"` **solo después** de comprobar que el Run avanzó a `VERIFYING` con `current_candidate_sha` congelado igual al `HEAD` intacto.
   - Deduplicación por `event_identity` (que incluye `run_id`, `stage`, `candidate_generation`, `worktree_head_sha` / `root_cause`) para que observar repetidamente el mismo incidente no repita la limpieza ni duplique filas en `watchdog_diagnoses`.

## Risks / Trade-offs

- **Evidencia de `HEAD` SHA en Runs previos al cambio**: `stop_details["test_evidence"]` en `CandidateTestStrategyKind.PYTHON_PYTEST` hoy no incluye explícitamente una línea `candidate_sha:` (a diferencia de `ChecksRunner`). Mitigación: persistir `test_head_sha` y `test_worktree_path` en `stop_details` al completar `_run_automated_tests` en `RUNNING_TESTS`, y para Runs que ya traigan `candidate_sha:` dentro de `test_evidence` extraerlo/validarlo también; si no puede probarse el mismo worktree y SHA, fail-closed (`bloqueado`).
- **Consistencia de `candidate_sha` en `WatchdogRepository.save_diagnosis`**: `save_diagnosis` falla si `candidate_sha` cambia para el mismo `event_identity`. Mitigación: mantener `candidate_sha` inmutable en el registro de diagnóstico (tal como estaba al observar) y registrar el `worktree_head_sha` verificado en `evidence` y `action_result`, actualizando el resultado mediante `update_diagnosis`.
