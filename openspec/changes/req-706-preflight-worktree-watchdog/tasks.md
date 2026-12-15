## 1. Consistencia de Worktree y Candidato Post-PR1

- [x] 1.1 En `src/minime/services/orchestration_coordinator.py`, limpiar `run.current_candidate_sha = None` al regresar de `POST_PR1_E2E_PENDING` a `IMPLEMENTING` y resolver el worktree previo desde `orchestration_worktree_ownerships` cuando `worktree_info` sea `None` para retirarlo limpiamente si está limpio.

## 2. Observabilidad de Preflight y Semántica de Watchdog

- [x] 2.1 En `src/minime/cli/main.py`, registrar `stop_details.last_preflight_error` (redactado y deduplicado por mensaje/etapa) cuando el loop del scheduler capture una excepción sobre un Run activo, y limpiarlo al completarse un ciclo sin error.
- [x] 2.2 En `src/minime/services/watchdog_service.py`, establecer `child_process_state="NONE"` y `process_absence_proven=True` cuando `attempt_id is None` y no existan invocaciones pendientes, e incluir `last_preflight_error` en `run_context`.

## 3. Verificación Enfocada

- [x] 3.1 Crear y ejecutar `tests/test_preflight_worktree_watchdog.py` con `.venv/bin/pytest` verificando: transición `POST_PR1_E2E_PENDING -> IMPLEMENTING` sobre repo Git/worktree real sin error de `HEAD`, persistencia acotada de `last_preflight_error` y observación del Watchdog con `attempt_id=None`.
