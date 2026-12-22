# Design: Detener los avisos repetidos de Admisión sin silenciar Mini me (#809)

## Contexto y causa raíz
En `src/minime/api/app.py`, `_execute_request_in_fresh_session()` evalúa `_should_publish_run_notification(worker_uow, result)` antes de publicar eventos SSE y Web Push.
1. Cuando `result.run_id` es `None` o no existe en `uow.orchestration_runs` (ej. `status="IDLE"` sin issues elegibles o `status="PAUSED"` sin run), `_should_publish_run_notification()` devuelve `True` sin persistir huella alguna.
2. Al no tener `human_payload` ni `status in ("COMPLETED", "FAILED", "BLOCKED")`, el flujo entra en la rama `else:` y llama `web_push_service.broadcast_to_active_operators(..., category="stage_transitions")` con `f"[{project_id}] Etapa actual: {stage_name}"`, donde `stage_name` es el enum `OrchestrationStage.ADMITTED` (`"OrchestrationStage.ADMITTED"`).

## Diseño
1. **Preservar `_should_publish_run_notification` para `run.transition`, `human_required` y `terminal_outcomes`**:
   No se modifica el contrato de `human_required`, `terminal_outcomes` ni `tests/test_proposal_review_notification_dedup.py`.
2. **Helper dedicado `_claim_stage_transition_notification(uow, result) -> str | None`**:
   - Requiere `run_id = getattr(result, "run_id", None)` no vacío y `run = uow.orchestration_runs.get_by_id(run_id)` existente.
   - Rechaza (`return None`) si `getattr(result, "status", None) == "IDLE"`.
   - Normaliza `stage_value = str(getattr(stage, "value", stage) or "").removeprefix("OrchestrationStage.")`.
   - Verifica evidencia durable: busca eventos en `uow.orchestration_stage_events.list_by_run(run_id)` cuyo `to_stage` coincida con `stage_value` (priorizando `STAGE_TRANSITION`) para construir `transition_identity = f"stage-transition:{run_id}:{stage_value}:{event_id}"`. Si no hay evento aún (ej. admisión inicial recién persistida en `OrchestrationRun`), solo acepta si `run_stage_value == stage_value` y usa `f"stage-transition:{run_id}:{stage_value}"`; si `run_stage_value != stage_value` y no hay evento, devuelve `None`.
   - Deduplicación durable sin migración de esquema: lee `details = dict(getattr(run, "stop_details", {}) or {})` y `notified = list(details.get("notified_stage_transitions") or [])`. Si `transition_identity in notified`, devuelve `None`. En caso contrario agrega `transition_identity` a `notified`, guarda `run` y hace `commit()` en `uow`, devolviendo `_stage_transition_label(stage_value)`.
3. **Etiqueta legible `_stage_transition_label(stage) -> str`**:
   Mapea `"ADMITTED": "Admisión"` y las demás etapas de `OrchestrationStage` a etiquetas legibles en español, evitando exponer `"OrchestrationStage.*"`.
4. **Uso en `_execute_request_in_fresh_session`**:
   La rama `else:` (antes de llamar `web_push_service.broadcast_to_active_operators(..., category="stage_transitions")`) invoca `stage_label = _claim_stage_transition_notification(worker_uow, result)` y solo envía el Web Push cuando `stage_label` no es `None`.
