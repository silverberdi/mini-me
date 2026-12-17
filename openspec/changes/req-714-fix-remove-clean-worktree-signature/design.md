## Context

`WorktreeManager.remove_clean_worktree_path(self, worktree_path: str | Path, job_id: str, project_id: str | None = None)` solo acepta esos tres argumentos. En `orchestration_coordinator.py`, tres puntos llamaban `remove_clean_worktree_path(path, branch, force=True)`.

## Decisions

- Pasar `wt_job_id = getattr(ownership, "job_id", None) or getattr(run, "active_job_id", None) or run.run_id` y `run.project_id` en `_evaluate_post_pr1_e2e_gate`, y `getattr(run, "active_job_id", None) or run.run_id, run.project_id` en los playbooks `D` y `F`.
- En `tests/test_preflight_worktree_watchdog.py`, ejercitar `WorktreeManager` real (o verificar la firma exacta con `WorktreeManager.remove_clean_worktree_path` real sobre repo Git temporal).
