# Spec Delta

## MODIFIED Requirements

### Requirement: Safe worktree cleanup
The system SHALL provide deterministic worktree pruning and directory cleanup upon job completion or cancellation. For a terminal COMPLETED or CANCELLED Run, when the managed ownership matches the target and no other active Run references the path, cleanup SHALL be allowed to remove a dirty worktree with force and SHALL prune stale Git worktree metadata. Cleanup SHALL clear the corresponding durable ownership after the path and Git registration are removed. For any non-terminal Run, a dirty worktree SHALL be preserved and SHALL NOT be removed with force.

#### Scenario: Worktree cleaned up after final state
- **WHEN** a job reaches a terminal state (or cleanup is explicitly requested)
- **THEN** the system SHALL run `git worktree remove` and delete temporary workspace artifacts while preserving recorded candidate commit SHAs in the Git object database.

#### Scenario: Terminal dirty worktree is forcibly removed
- **GIVEN** a COMPLETED or CANCELLED Run owns a dirty managed worktree and no other active Run references its canonical path
- **WHEN** terminal cleanup is evaluated
- **THEN** the system SHALL execute `git worktree remove --force` followed by `git worktree prune`
- **AND** the worktree SHALL be absent from disk and `git worktree list`
- **AND** its durable ownership SHALL be marked deleted or removed.

#### Scenario: Non-terminal dirty worktree is preserved
- **GIVEN** a Run is active, paused, or in NEEDS_HUMAN and its managed worktree is dirty
- **WHEN** cleanup is evaluated
- **THEN** the system SHALL preserve the worktree and ownership
- **AND** SHALL NOT execute a force removal.

#### Scenario: Policy denial does not leave a terminal orphan
- **GIVEN** terminal cleanup of a dirty worktree is rejected by the clean-removal policy with `POLICY_DENIED`
- **WHEN** the terminal authority performs best-effort cleanup
- **THEN** it SHALL retry through the terminal force-removal path only after revalidating terminal ownership and absence of active references
- **AND** SHALL report the cleanup result without reverting the terminal Run.

## ADDED Requirements

### Requirement: Defensive terminal orphan pruning
Before creating or adopting a `request-*` or `doc-close-*` worktree path, the system SHALL inspect an existing directory and prune it only when its durable owner is terminal COMPLETED/CANCELLED or no active Run is associated with the path. It SHALL preserve and fail closed for active, ambiguous, or unverifiable ownership.

#### Scenario: Terminal orphan is pruned before admission
- **GIVEN** an existing target directory belongs to a terminal Run or has no active Run association
- **WHEN** a new Run prepares or adopts the target path
- **THEN** the prior directory and stale Git registration SHALL be removed safely before the new worktree is created or linked
- **AND** the new Run SHALL not fail because the old Job ID differs from the expected Job ID.

#### Scenario: Active or ambiguous worktree is preserved
- **GIVEN** an existing target directory is owned by an active Run, has conflicting owners, or lacks sufficient durable identity evidence
- **WHEN** a new Run prepares or adopts the target path
- **THEN** the system SHALL preserve the directory and reject the operation with a deterministic conflict
- **AND** SHALL NOT use force removal.
