## 1. Orphan evidence and worktree classification

- [x] 1.1 Trace the `IMPLEMENTING` invocation, process-absence evidence, managed worktree identity, and existing continuation limits; classify clean versus tracked/untracked partial work without changing current `APPLY` restoration behavior.
- [x] 1.2 Add focused Watchdog coverage for proven orphaned `IMPLEMENTING` attempts with a clean worktree, tracked partial changes, untracked partial changes, and ambiguous ownership; assert that partial files are preserved and no Run advances without an authoritative result.

## 2. Actionable run-bound recovery

- [x] 2.1 Route dirty partial `IMPLEMENTING` work through the existing human-gate path with current options to resume the same Run while preserving the worktree or keep it stopped with the worktree preserved; keep ambiguous identity fail-closed with no resume option.
- [x] 2.2 Bind resume authorization to the current gate, Run, prior attempt, and worktree/candidate identity; consume it once, resume the same stage, and apply existing bounded progress/retry controls.
- [x] 2.3 Add focused coordinator/API/gate-projection tests for successful same-Run resumption, stale or mismatched authorization, changed worktree identity, exhausted recovery, and no-progress/regression outcomes.

## 3. Durable recovery evidence

- [x] 3.1 Record the orphan observation, partial-worktree identity, operator decision, and resumed attempt/result in the existing Run event stream with idempotent event identity; verify duplicate observation does not dispatch duplicate work.
- [x] 3.2 Add a focused PostgreSQL E2E case for `orphaned_stage_process` in `IMPLEMENTING` with partial worktree changes, proving the gate/action, preserved files, durable events, and same-Run resumed effect; retain coverage for clean-worktree and existing `APPLY` recovery.

## 4. Focused verification

- [x] 4.1 Run the relevant Watchdog and coordinator suites: `pytest tests/test_watchdog_service.py tests/test_watchdog_auto_recovery.py tests/test_watchdog_dirty_worktree_recovery_e2e.py`.
- [x] 4.2 Run the focused PostgreSQL E2E case with the project's disposable migrated test database configured: `pytest tests/test_watchdog_postgres_e2e.py -k orphaned_implementing_partial_worktree`; capture the observed invocation, result, durable event records, and worktree effects, and report unavailable database/runtime evidence without substituting mocks for E2E proof.
