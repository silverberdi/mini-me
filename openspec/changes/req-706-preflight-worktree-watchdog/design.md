## Context

En `OrchestrationCoordinator` (`_handle_post_pr1_e2e_check`), al fallar el E2E post-PR1 el Run reancla `base_sha`, limpia `run.candidate_sha = None`, pero no limpia `run.current_candidate_sha` ni resuelve el worktree cuando `worktree_info` no fue pasado directamente. En consecuencia, `WorktreeManager.ensure_request_worktree` falla cada 30s antes de iniciar el `Apply`. Al mismo tiempo, `cli/main.py` solo imprime `Scheduler loop error: {exc}` a `stderr`, y `WatchdogService` reporta `child_process_state=UNKNOWN` y `process_absence_proven=False` aun cuando `attempt_id is None`.

## Goals / Non-Goals

**Goals:**
- Garantizar limpieza/reanclaje seguro del worktree y `current_candidate_sha` en la transición `POST_PR1_E2E_PENDING -> IMPLEMENTING` sin debilitar `WorktreeManager`.
- Persistir `last_preflight_error` en `run.stop_details` cuando el scheduler falla antes de iniciar etapa, deduplicado por mensaje para evitar escrituras redundantes.
- Corregir `WatchdogService` para reportar `child_process_state="NONE"` y `process_absence_proven=True` cuando `attempt_id is None` y no hay invocación pendiente, e incluir `last_preflight_error` en `run_context`.

**Non-Goals:**
- Relajar las validaciones de identidad o `HEAD` en `WorktreeManager.ensure_request_worktree`.
- Introducir tablas nuevas o motores paralelos de diagnóstico.

## Decisions

1. **Transición `POST_PR1_E2E_PENDING -> IMPLEMENTING` en `orchestration_coordinator.py`:**
   - Limpiar `run.current_candidate_sha = None` junto a `run.candidate_sha = None`.
   - Si `worktree_info` es `None`, consultar `uow.orchestration_worktree_ownerships.list_by_run(run.run_id)` para localizar la ruta/rama del worktree previo del proyecto y retirarlo limpiamente con `remove_clean_worktree_path(..., force=False)` (si existe y está limpio), manteniendo `fail-closed` si no es seguro limpiarlo.

2. **Observabilidad de preflight en `cli/main.py`:**
   - En el bloque `except Exception as exc:` del loop del scheduler, si existe un `active_run` en curso para `project_id`, abrir una sesión breve de UoW y guardar `stop_details["last_preflight_error"] = {"message": redact_secrets(str(exc))[:500], "stage": ..., "observed_at": ...}` solo si cambió el mensaje o etapa respecto al ya guardado (y limpiar `last_preflight_error` cuando una ejecución avanza sin error).

3. **Exactitud de `WatchdogService`:**
   - Cuando `attempt_id is None` y `not pending`, fijar `process_state = "NONE"` y `proven_absent = True`.
   - Agregar `"last_preflight_error"` a la tupla de claves incluidas en `run_context` en `WatchdogService`.
