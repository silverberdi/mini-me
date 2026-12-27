# Tasks

## 1. Focused proof

- [ ] 1.1 Add `tests/test_issue_817_closure_scheduler_e2e.py` using the real scheduler, existing dispatcher, disposable PostgreSQL, isolated private repository fixtures, and controlled external executor; verify two independent PR1 → native Sync/Archive → PR2 → issue-closure runs.
- [ ] 1.2 Assert from fresh PostgreSQL sessions that run IDs, PRs, branches, worktrees, candidates, native stage attempts, and closure evidence remain project-scoped, and that a project-specific gate does not block the other project.

## 2. Idempotence and correction

- [ ] 2.1 Repeat the scheduler sweep and verify no duplicate PR, Sync/Archive, issue closure, transition, or cleanup is created.
- [ ] 2.2 If the focused test identifies a runtime defect, apply only the first confirmed project-binding/concurrency fix and rerun this file against the same disposable database profile; otherwise leave runtime unchanged.
- [ ] 2.3 Run strict OpenSpec validation and the focused test file with exit code 0, recording the exact candidate SHA and evidence identifiers.

## Workflow follow-up

After review, use the native Sync/Archive and documentation PR workflow already owned by the orchestrator; do not include post-PR closure stages as Apply/Verify tasks.
