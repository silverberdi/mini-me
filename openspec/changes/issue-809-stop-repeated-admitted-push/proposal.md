# Proposal: Detener los avisos repetidos de Admisión sin silenciar Mini me (#809)

## Why
En barridos donde un proyecto no tiene un `OrchestrationRun` persistido (por ejemplo, `IDLE` sin issues elegibles o `PAUSED` sin `run_id`) o no existe una transición durable comprobable, `_should_publish_run_notification` en `src/minime/api/app.py` devuelve `True` y `_execute_request_in_fresh_session` cae en la rama `else:` emitiendo notificaciones Web Push `stage_transitions` repetidas con el texto interno `OrchestrationStage.ADMITTED` (`[proyecto] Etapa actual: OrchestrationStage.ADMITTED`). Además, cuando sí existe un `run_id`, la huella actual no deduplica por identidad de transición persistida de avance de etapa entre barridos o reinicios.

## What Changes
- Exigir evidencia durable (`OrchestrationRun` persistido con `run_id` válido, estado distinto de `IDLE` y transición comprobable vía `OrchestrationStageEvent` o `current_stage` persistida) exclusivamente antes de emitir notificaciones Web Push de categoría `stage_transitions`.
- Deduplicar en el emisor por identidad durable de la transición (`transition_identity` persistida en `run.stop_details["notified_stage_transitions"]`), garantizando como máximo un aviso por transición incluso entre barridos y reinicios del servidor, sin deduplicar etapas reales nuevas.
- Formatear el nombre de la etapa con etiquetas legibles para el operador (mostrando `Admisión` en lugar de `OrchestrationStage.ADMITTED`).
- Mantener intactos los avisos de atención humana (`human_required`), resultados terminales (`terminal_outcomes`), el scheduler y su lógica de admisión.

## Capabilities

### New Capabilities
- `stage-transition-push-dedup`: Emisión de avisos Web Push `stage_transitions` condicionada a evidencia durable, deduplicada por identidad de transición entre barridos/reinicios y con etiquetas legibles.

## Impact
- `src/minime/api/app.py`: Nuevos helpers `_stage_transition_label()` y `_claim_stage_transition_notification()` usados en `_execute_request_in_fresh_session`.
- `tests/test_stage_transition_push_dedup.py`: Pruebas unitarias y de integración controlada cubriendo barridos sin run/transición, reentrega tras reinicio, avance a nueva etapa, etiqueta `Admisión` y preservación de `human_required` y `terminal_outcomes`.
