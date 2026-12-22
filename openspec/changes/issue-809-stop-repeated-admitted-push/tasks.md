# Tasks

## 1. Evidencia durable, deduplicación y etiqueta legible en `stage_transitions`

- [x] 1.1 Implementar `_stage_transition_label()` y `_claim_stage_transition_notification()` en `src/minime/api/app.py` e integrarlos exclusivamente en la rama `stage_transitions` de `_execute_request_in_fresh_session()`, exigiendo `OrchestrationRun` persistido y transición durable comprobable, deduplicando por identidad de transición en `run.stop_details["notified_stage_transitions"]` (resistente a barridos y reinicios), mostrando `Admisión` en lugar de `OrchestrationStage.ADMITTED`, y preservando intactos `human_required` y `terminal_outcomes`.
- [x] 1.2 Crear `tests/test_stage_transition_push_dedup.py` cubriendo: (a) barridos sin run persistido o sin transición comprobable no emiten `stage_transitions`, (b) reentrega repetida y tras reinicio simulado emite como máximo 1 push con `Admisión`, (c) nueva etapa real sí emite su propio push, y (d) `human_required` y `terminal_outcomes` conservan sus avisos actuales; verificar ejecutando `pytest tests/test_stage_transition_push_dedup.py tests/test_proposal_review_notification_dedup.py tests/test_web_push.py`.
