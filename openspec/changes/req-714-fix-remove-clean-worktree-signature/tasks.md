## 1. Corrección de llamadas en OrchestrationCoordinator

- [x] 1.1 Corregir las tres llamadas a `remove_clean_worktree_path` en `src/minime/services/orchestration_coordinator.py` (playbooks `D`/`F` y `_evaluate_post_pr1_e2e_gate`) para pasar `(worktree_path, job_id, project_id)` sin `force=True`.

## 2. Verificación con WorktreeManager real

- [x] 2.1 Actualizar `tests/test_preflight_worktree_watchdog.py` para usar `WorktreeManager` real sobre repositorio Git temporal y ejecutar `.venv/bin/pytest tests/test_preflight_worktree_watchdog.py tests/test_post_pr1_e2e_gate.py tests/test_provider_authority_and_worktree_list.py -v`.
