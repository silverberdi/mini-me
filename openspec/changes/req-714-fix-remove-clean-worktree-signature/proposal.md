## Why

`OrchestrationCoordinator` invoca `WorktreeManager.remove_clean_worktree_path(path, branch, force=True)` en la transición `POST_PR1_E2E_PENDING -> IMPLEMENTING` y en los playbooks `D` y `F`, pero la firma real de `WorktreeManager.remove_clean_worktree_path` es `(worktree_path, job_id, project_id=None)` y no acepta `force=True`, provocando un `TypeError` en producción que impide retirar el worktree previo.

## What Changes

- Corregir las tres llamadas a `remove_clean_worktree_path` en `src/minime/services/orchestration_coordinator.py` (líneas de playbooks `D`/`F` y `_evaluate_post_pr1_e2e_gate`) para pasar `(worktree_path, job_id, project_id)`.
- Actualizar `tests/test_preflight_worktree_watchdog.py` para usar `WorktreeManager` real (con repo Git y worktree temporal, sin mock de firma incompatible) y validar la limpieza real.

## Capabilities

### Modified Capabilities
- `worktree-lifecycle`: Alinear todas las llamadas del coordinador a `WorktreeManager.remove_clean_worktree_path(worktree_path, job_id, project_id)` y verificar el retiro contra `WorktreeManager` real.

## Impact

- **Backend**: `src/minime/services/orchestration_coordinator.py`.
- **Pruebas**: `tests/test_preflight_worktree_watchdog.py`.
