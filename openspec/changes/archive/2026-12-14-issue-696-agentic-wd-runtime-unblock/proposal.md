# Proposal: WD agéntico (`minime-sre-unblocker`): detección de bucles y capacidades seguras de desbloqueo en runtime (Issue #696)

## Why
Hoy el Watchdog (`minime-sre-unblocker`) solo dispone de los Playbooks A, B y C y recibe contexto mínimo (`no_recent_activity`), por lo que ante bloqueos mecánicos reales (`multiplo#138`, `multiplo#144`) —como desfase de `source_base_sha` tras `POST_PR1_E2E_PENDING → IMPLEMENTING`, invocaciones huérfanas tras reinicio de `minime-scheduler`, o `doc-close-*` desfasados— se ve obligado a escalar a `NEEDS_HUMAN`.

## What Changes
1. Ampliar la skill canónica `minime-sre-unblocker` (`.agent/` y `.agents/`) con criterios explícitos anti-bucle y los Playbooks **D** (`reanchor_post_pr1_worktree`), **E** (`clear_orphaned_recovery_claim`) y **F** (`resync_doc_close_branch`).
2. Enriquecer el contexto diagnóstico enviado al WD en `src/minime/services/watchdog_service.py` (resumen de `pending_corrections`, `pr1_merge_commit_sha`, `partial_implementation_recovery`, `post_pr1_e2e_evidence`) y propagar el `playbook` elegido por el agente (`A`–`F`) en `OperatorActionRecord.parameters_json`.
3. Ejecutar en `src/minime/services/orchestration_coordinator.py` las autoridades acotadas al mismo Run/worktree cuando el WD agéntico elija `runtime_remediation` con Playbook `D`, `E` o `F` (y re-anclar limpiamente al devolver `POST_PR1_E2E_PENDING → IMPLEMENTING`, además de priorizar PRs abiertos `state=open` en `PR1_PENDING`).
4. Añadir pruebas unitarias/integración para la clasificación agéntica y ejecución de los Playbooks D, E y F preservando `NEEDS_HUMAN` ante bucles estructurales o decisiones humanas.
