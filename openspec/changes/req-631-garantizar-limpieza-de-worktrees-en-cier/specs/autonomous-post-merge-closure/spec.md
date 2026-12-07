# Spec Delta

## MODIFIED Requirements

### Requirement: Resource Cleanup and Idempotent Execution
The orchestrator SHALL clean up candidate worktrees, branches, and locks, and handle repeated executions idempotently. Once the completed Run has verified PR2 merge, remote Issue closure, and terminal state, a dirty managed candidate or documentation worktree SHALL be force-removed and Git worktree metadata pruned when no other active Run references it. A cleanup policy denial SHALL trigger this terminal best-effort path and SHALL not leave the terminal worktree abandoned on disk.

#### Scenario: Clean Teardown and Idempotent Re-execution
- **GIVEN** a completed post-merge run,
- **WHEN** the cleanup steps execute,
- **THEN** the system SHALL:
  1. Remove the managed candidate worktree,
  2. Delete local candidate branches and remote candidate branches where permitted,
  3. Release all associated database and filesystem locks,
  4. On any subsequent invocation of post-merge reconciliation on the same change, return immediately with `already_closed=True` without making duplicate external mutations.

#### Scenario: Dirty completed worktree is removed after terminal closure
- **GIVEN** PR2 is merged, the remote Issue is closed, the Run is COMPLETED, and no other active Run references the candidate or documentation path
- **WHEN** post-merge cleanup encounters untracked files or a clean-removal `POLICY_DENIED`
- **THEN** it SHALL run `git worktree remove --force` and `git worktree prune`
- **AND** clear or mark deleted the durable ownership
- **AND** the paths SHALL be absent from disk and `git worktree list`.

#### Scenario: Cleanup failure does not reopen a completed Run
- **GIVEN** terminal cleanup cannot be authorized after ownership revalidation
- **WHEN** post-merge reconciliation finishes the terminal transition
- **THEN** the Run SHALL remain COMPLETED
- **AND** the cleanup result SHALL be recorded as pending or failed for safe recovery without deleting an active or ambiguous worktree.
