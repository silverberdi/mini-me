## ADDED Requirements

### Requirement: Invocación conforme de remove_clean_worktree_path en el coordinador
Todas las invocaciones de `OrchestrationCoordinator` a `WorktreeManager.remove_clean_worktree_path` (incluyendo `_evaluate_post_pr1_e2e_gate` y los playbooks `D` y `F`) SHALL pasar `(worktree_path, job_id, project_id)` sin argumentos no soportados (`force`), y verificar que el worktree limpio quede retirado sobre `WorktreeManager` real.

#### Scenario: Retiro de worktree limpio tras fallo post-PR1 con WorktreeManager real
- **WHEN** un Run regresa de `POST_PR1_E2E_PENDING` a `IMPLEMENTING` con un worktree limpio registrado en `orchestration_worktree_ownerships`
- **THEN** el coordinador invoca `remove_clean_worktree_path(wt_path, job_id, run.project_id)` sin `TypeError` y el worktree queda retirado del disco y de Git
