# Design: Issue #696

## Arquitectura (§4 Contrato Rector: Diagnóstico agéntico + Ejecución acotada)
1. **Cerebro agéntico (`minime-sre-unblocker` + `WatchdogObservationService`):**
   - El prompt del WD recibe un resumen acotado y redactado del estado del Run (`stage`, `candidate_sha`, `pr1_merge_commit_sha`, `pending_corrections`, `partial_implementation_recovery`, `post_pr1_e2e_evidence`) para distinguir entre:
     - **Bucle estructural / decisión humana:** p. ej. `pending_corrections` repetidos sobre el mismo requisito → `structural_improvement_required` (escala a `NEEDS_HUMAN` con RCA).
     - **Bloqueo técnico recuperable:** emite `runtime_remediation` con `playbook`:
       - `D`: re-anclar worktree / `source_base_sha` tras devolución post-PR1.
       - `E`: limpiar claim/recuperación parcial huérfana tras reinicio con ausencia de proceso probada.
       - `F`: resincronizar rama/worktree `doc-close-*` desde `origin/main`.
2. **Autoridad de ejecución acotada (`WatchdogService` + `NativeOrchestrationCoordinator`):**
   - `WatchdogService.create_mechanical_recovery_action` guarda `playbook` y `remediation_context` en `OperatorActionRecord.parameters_json`.
   - `NativeOrchestrationCoordinator` ejecuta el handler correspondiente al `playbook` (`D`, `E`, `F`) estrictamente ligado al `run_id` y `worktree` del Run actual, y también re-ancla `source_base_sha` automáticamente al devolver de `POST_PR1_E2E_PENDING -> IMPLEMENTING` (y consulta `state=open` antes de `state=all` en `PR1_PENDING` para evitar colisión con PRs ya fusionados en la misma rama).
