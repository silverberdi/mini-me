# Design

## Context

### Hallazgos de Explore (caso real #830 / PR #833)
1. **Origen del atasco en #830** (`Run 59489742-8bdf-47a5-b894-da68914f885b`, worktree `/tmp/minime-830-accept-managed/worktrees/request-6-consultar-cuantas-unidades-de-un-product`, `HEAD = 3db26777e84353967a7209653bd479732b2bafd9`):
   - `Apply` completó y el Run pasó a `OrchestrationStage.RUNNING_TESTS` (`src/minime/services/orchestration_coordinator.py:6516-6518`).
   - `_run_automated_tests` (`orchestration_coordinator.py:11964, 12122-12150`) ejecutó `CandidateTestStrategyKind.PYTHON_PYTEST` usando `AgentProcessConfinement.prepare_candidate_test_environment()` (`src/minime/services/agent_confinement.py:1657-1701`), que **no** configura `PYTHONPYCACHEPREFIX` ni llama a `purge_transient_generated_artifacts` (a diferencia de `ChecksRunner` en `src/minime/services/checks_runner.py:183, 452`).
   - `_ensure_candidate_commit` (`orchestration_coordinator.py:13400-13491`) excluye `.pyc` y `__pycache__/` de `git add`, pero luego ejecuta `git status --porcelain --untracked-files=all` (`line 13484`), falla con `GitOperationError("Candidate commit did not leave a clean worktree.")`, y el coordinador (`lines 6570-6578`) devuelve `PAUSED` en `RUNNING_TESTS` dejando `current_candidate_sha = None` y `stop_details["test_evidence"]` guardado (`exit_code=0`, `9 passed`).
2. **Evaluación de `purge_transient_generated_artifacts`** (`src/minime/services/candidate_manifest.py:50-100`):
   - Ya es llamada por `ChecksRunner.run` (`checks_runner.py:452`) y `WorktreeManager` (`worktree_manager.py:4051`).
   - En su forma actual **no permite limitar el borrado a archivos verificados**: hace `wt.rglob` sobre `__pycache__`, `.pytest_cache`, `*.pyc`, `*.pyo`, `.coverage*`, usa `shutil.rmtree(..., ignore_errors=True)` y no valida symlinks ni confinamiento estricto por ruta.
3. **Autoridades existentes de reserva y exclusión mutua**:
   - `uow.claims` (`acquire_or_reacquire`, `validate_cas`, `release_claim`) ya gobierna recuperaciones concurrentes de Watchdog con token de fencing (`orchestration_coordinator.py:2034-2065`, `2187-2205`).
   - `DurableSequentialDispatcher.take` (`src/minime/cli/main.py:1379-1388`) serializa el despacho del Run en el scheduler.
   - `WatchdogRepository.save_diagnosis` (`src/minime/services/watchdog_repository.py:62-125`) usa `SELECT ... WITH FOR UPDATE` y clave única `(run_id, stage, candidate_generation, event_identity)` para garantizar un único registro en Mejora Continua (`/api/v1/admin/watchdog/diagnoses`, `suggestions_only=True`).

## Goals / Non-Goals

**Goals:**
- Vincular la validez de `test_evidence` al contenido exacto del worktree e índice (descontando únicamente caché transitoria en `__pycache__/`) y distinguir `pre_rescue_head_sha` de `post_rescue_candidate_sha`.
- Reservar la operación de rescate con `uow.claims` (fencing token) antes de cualquier borrado, revalidar bajo la reserva y resistir competencia entre workers, pérdida de reserva o reinicio entre borrado y reentrada.
- Reutilizar `purge_transient_generated_artifacts` con lista blanca estricta de rutas verificadas.
- Separar control de ejecución única (claim + checkpoint durable) del registro único en Mejora Continua (`watchdog_diagnoses`), marcado `recuperado` solo tras avance real a `VERIFYING`.

**Non-Goals:**
- Modificar `.gitignore`, `CandidateManifestService`, `_ensure_candidate_commit`, el `.pyc` rastreado del #831 ni la generación de caché en `_run_automated_tests`.
- Añadir nuevas tablas o APIs fuera de `watchdog_diagnoses`, `orchestration_claims`, `orchestration_stage_events` y `operator_actions`.

## Decisions

1. **Identidad de contenido del candidato probado vs congelado** (`src/minime/services/candidate_manifest.py` y `orchestration_coordinator.py`):
   - Al ejecutar `_run_automated_tests` en `RUNNING_TESTS`, calcular un digest determinista (`test_content_digest`) antes de congelar, compuesto por:
     - `pre_rescue_head_sha` (`git rev-parse HEAD`),
     - `index_tree_sha` (`git write-tree`, que captura exactamente el índice/staging),
     - el mapa ordenado `(ruta, sha256 | DELETED)` de todos los archivos modificados o no rastreados en el worktree según `git status --porcelain --untracked-files=all -z`, **descontando únicamente** los archivos `.pyc`/`.pyo` nuevos no rastreados bajo `__pycache__/`.
   - Persistir en `stop_details`: `test_worktree_path`, `test_head_sha` (`pre_rescue_head_sha`), `test_index_tree_sha` y `test_content_digest`.
   - **Cotejo en el rescate y entrada a Verify:**
     - Antes de limpiar, recalcular el digest actual del worktree/índice descontando únicamente las rutas `.pyc`/`.pyo` verificadas en `__pycache__/`. Si `test_content_digest` falta o difiere (p. ej. mismo `HEAD`, pero cambió el worktree o el índice), **no reutilizar las pruebas** y detenerse (`bloqueado`) sin borrar nada.
     - Tras limpiar y ejecutar `_ensure_candidate_commit`, la vía normal puede conservar `HEAD` (`post_rescue_candidate_sha == pre_rescue_head_sha`) o crear un commit nuevo (`post_rescue_candidate_sha != pre_rescue_head_sha`) si había cambios legítimos pendientes de commit. En ambos casos se verifica que `git status --porcelain --untracked-files=all` queda vacío y que el árbol del commit congelado (`git rev-parse <post_rescue_candidate_sha>^{tree}`) coincide con el snapshot de contenido cuyo digest fue probado (sin contenido nuevo ni divergente).

2. **Reserva con fencing antes del primer borrado y tolerancia a reinicios** (`uow.claims` + `stop_details`):
   - **Autoridad y dueño:** El worker/coordinador que ejecuta el rescate adquiere un claim durable en `uow.claims.acquire_or_reacquire(claim_key=f"watchdog-pycache-recovery:{run.run_id}:{stage}:{generation}", owner_instance_id=f"watchdog-pycache:{uuid4()}", lease_seconds=120)` dentro de transacción antes de tocar el worktree.
   - **Competencia y pérdida de reserva:**
     - Si otro worker ya posee el claim vigente, `acquire_or_reacquire` devuelve `None`: el segundo observador no borra nada, no crea ni dispara otra ejecución y deja intacto el estado.
     - Antes de borrar y antes de persistir el checkpoint/reentrada, el dueño verifica `uow.claims.validate_cas(claim_key, owner_instance_id, fence_token)`. Si pierde la reserva (lease expirado y tomado por otro), aborta inmediatamente (`RuntimeError` / retorno `PAUSED`) sin borrar ni mutar estado.
   - **Revalidación bajo reserva:** Con el claim adquirido, revalida etapa (`RUNNING_TESTS`), `current_candidate_sha is None`, `process_absence_proven`, `test_content_digest` y cada entrada de `git status --porcelain --untracked-files=all -z`.
   - **Checkpoint entre borrado y reentrada (reinicio seguro):**
     - Tras llamar a `purge_transient_generated_artifacts(worktree_path, target_paths=verified_paths)` y comprobar worktree limpio + `pre_rescue_head_sha` intacto, persiste en `stop_details["pycache_recovery"]` (bajo `validate_cas` + `uow.commit()`): `{"status": "CLEANED", "pre_rescue_head_sha": ..., "test_content_digest": ..., "purged_paths": ..., "claim_key": ..., "fence_token": ...}`.
     - Si el proceso se interrumpe después de limpiar y antes de entrar a `VERIFYING`, un nuevo worker adquiere el claim, observa `pycache_recovery.status == "CLEANED"`, verifica que el worktree sigue limpio y que el digest de contenido actual (`HEAD` + índice + árbol limpio) sigue coincidiendo con `test_content_digest`, y completa la reentrada a `_ensure_candidate_commit` → `VERIFYING` sin repetir borrados ni etapas previas.

3. **Reentrada normal, corte sin bucle y extensión de `purge_transient_generated_artifacts`**:
   - Extender `purge_transient_generated_artifacts(worktree_path, target_paths=None)` en `src/minime/services/candidate_manifest.py`: si `target_paths` se provee, valida cada ruta (no symlink en el archivo ni en componentes padres dentro del worktree, `resolve()` dentro de `wt`, extensión `.pyc`/`.pyo` dentro de `__pycache__/`, archivo regular, no rastreado) antes de borrar; si cualquiera falla, no borra nada.
   - En `src/minime/cli/main.py:1349-1354`, incluir `"running_tests"` en las etapas aceptadas para `accepted_recovery_action`.
   - En `orchestration_coordinator.py`, durante la reentrada con evidencia y contenido verificados, reutilizar `test_evidence` sin re-ejecutar `_run_automated_tests`. Si al congelar el candidato vuelve a aparecer `__pycache__/` o cualquier suciedad, marcar `pycache_recovery.status = "REAPPEARED_BLOCKED"` en `stop_details` y detenerse fail-closed sin bucle.

4. **Registro único en Mejora Continua vs ejecución única efectiva**:
   - **Ejecución única efectiva:** garantizada por `uow.claims` (fencing) + `stop_details["pycache_recovery"]` (máquina de estados finita: `CLEANED` → `RECOVERED` o `REAPPEARED_BLOCKED` / `BLOCKED`).
   - **Registro único en Mejora Continua:** persistido en `watchdog_diagnoses` mediante `WatchdogRepository.save_diagnosis` (transacción con `WITH FOR UPDATE` y `uq_watchdog_run_stage_generation_event` sobre `(run_id, stage, candidate_generation, event_identity)`), con `improvement_suggestion` no nulo y `evidence` conteniendo `project_id`, `run_id`, `stage`, `pre_rescue_head_sha`, `post_rescue_candidate_sha` (si avanzó), `cause`, `action`, `origin="watchdog"` y `outcome` (`pendiente` | `recuperado` | `bloqueado` | `no aplicable`).
   - Se actualiza a `outcome="recuperado"` (`update_diagnosis`) **únicamente después** de verificar `active_run.current_stage == OrchestrationStage.VERIFYING` y `active_run.current_candidate_sha == post_rescue_candidate_sha`.

## Risks / Trade-offs

- **Runs históricos sin `test_content_digest`:** Un Run previo a este cambio que solo tenga `test_evidence` textual sin `test_content_digest` no puede demostrar identidad de contenido del árbol/índice. Mitigación: fail-closed (`bloqueado` con razón explícita) en lugar de asumir que el contenido no cambió.
- **Consistencia de `candidate_sha` en `WatchdogRepository.save_diagnosis`:** Como `save_diagnosis` rechaza cambios en `candidate_sha` para un mismo `event_identity`, el campo `candidate_sha` del diagnóstico conserva el valor observado inicialmente (`None` antes de congelar) y tanto `pre_rescue_head_sha` como `post_rescue_candidate_sha` se registran en `evidence` y `action_result` al actualizar con `update_diagnosis`.
