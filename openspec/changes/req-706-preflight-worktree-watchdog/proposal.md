## Why

Cuando un Run regresa de `POST_PR1_E2E_PENDING` a `IMPLEMENTING`, la limpieza incompleta del candidato/worktree deja el `HEAD` del worktree desalineado respecto al `base_sha` reanclado; esto provoca que el scheduler falle en preflight cada 30 segundos sin crear `attempt_id` ni dejar evidencia durable en el Run, y que el Watchdog clasifique erróneamente la detención como `structural_improvement_required` pidiendo confirmar que no existe un proceso hijo vivo.

## What Changes

- Garantizar en `OrchestrationCoordinator` / `WorktreeManager` que al retornar de `POST_PR1_E2E_PENDING` a `IMPLEMENTING` tras reanclar `base_sha`, se limpie `current_candidate_sha` y el worktree quede limpiamente removido/reanclado para que el siguiente intento arranque sobre el `base_sha` vigente (o falle de forma explícita y durable si no puede limpiarse).
- Registrar de forma durable y acotada en el Run (`stop_details.last_preflight_error`, sin repetir ruido idéntico en cada tick) los errores de preflight/despacho del scheduler que ocurran antes de iniciar una etapa.
- Corregir `WatchdogService` para que cuando no exista `attempt_id` ni invocación pendiente, reporte ausencia de proceso confirmada (`process_absence_proven=True`, `child_process_state="NONE"`) e incluya `last_preflight_error` en el contexto entregado al diagnóstico agéntico.

## Capabilities

### Modified Capabilities
- `worktree-lifecycle`: Asegurar limpieza/reanclaje consistente del worktree y `current_candidate_sha` al volver de `POST_PR1_E2E_PENDING` a `IMPLEMENTING`.
- `run-stall-watchdog`: Registrar errores de preflight del scheduler en el Run y reportar `process_absence_proven=True` cuando no existe `attempt_id` ni invocación pendiente.

## Impact

- **Backend**: `src/minime/services/orchestration_coordinator.py`, `src/minime/cli/main.py`, `src/minime/services/watchdog_service.py`.
- **Pruebas**: Pruebas enfocadas en `tests/test_preflight_worktree_watchdog.py` verificando transición `POST_PR1_E2E_PENDING -> IMPLEMENTING` con worktree Git real, persistencia de `last_preflight_error` y observación del Watchdog con `attempt_id=None`.
