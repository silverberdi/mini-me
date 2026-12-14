# agentic-watchdog-remediation Specification

## Purpose
TBD - created by archiving change issue-696-agentic-wd-runtime-unblock. Update Purpose after archive.

## Requirements

### Requirement: Agentic Watchdog MUST detect loops and choose bounded playbooks A–F
El Watchdog agéntico (`WatchdogService` + `minime-sre-unblocker`) SHALL recibir evidencia diagnóstica acotada del Run (incluyendo `pending_corrections`, `pr1_merge_commit_sha`, `partial_implementation_recovery` y `post_pr1_e2e_evidence`) y SHALL poder clasificar `runtime_remediation` con los playbooks `A`, `B`, `C`, `D`, `E` o `F`, o `structural_improvement_required` cuando detecte bucles repetidos no resolubles en runtime.

#### Scenario: Worktree desfasado tras devolución de `POST_PR1_E2E_PENDING`
- **WHEN** el WD agéntico observa un desfase de `source_base_sha` / `HEAD` tras devolución post-PR1 (`pr1_merge_commit_sha` presente y `current_candidate_sha` nulo) y emite `runtime_remediation` con `playbook: "D"`
- **THEN** `mini me` SHALL propagar `playbook: "D"` en la acción de recuperación y re-anclar el worktree, `orchestration_worktree_ownerships.source_base_sha` y `.minime_worktree_ownership.json` al `merge_commit_sha` / `origin/main` del mismo Run.

#### Scenario: Invocación huérfana tras reinicio sin proceso vivo
- **WHEN** el WD agéntico confirma ausencia de procesos hijos vivos (`process_absence_proven` / verificación en runtime) sobre un Run bloqueado en `partial_implementation_recovery` / `last_gate_resumption_claim` y emite `runtime_remediation` con `playbook: "E"`
- **THEN** `mini me` SHALL limpiar únicamente los marcadores ambiguos de recuperación del mismo Run y reanudar el stage.

#### Scenario: Rama `doc-close-*` huérfana o desfasada
- **WHEN** el WD agéntico emite `runtime_remediation` con `playbook: "F"` para un worktree `doc-close-*` desfasado frente a `origin/main` sin cambios de producto
- **THEN** `mini me` SHALL resincronizar dicho worktree `doc-close-*` con `origin/main`.

#### Scenario: Bucle estructural o decisión humana preservada
- **WHEN** el WD agéntico clasifica `structural_improvement_required` o `human_decision_required`
- **THEN** `mini me` SHALL bloquear la recuperación mecánica automática y preservar el gate `NEEDS_HUMAN`.
