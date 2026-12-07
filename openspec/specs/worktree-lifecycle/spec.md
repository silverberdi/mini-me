# Worktree Lifecycle Specification

## Purpose

Manages the lifecycle of isolated Git worktrees for registered projects to ensure clean candidate workspace execution without mutating the primary repository worktree.

## Requirements

### Requirement: Isolated worktree creation
The system SHALL create a dedicated, isolated Git worktree for an execution job, based on the registered project's configured base branch.

#### Scenario: Worktree created for candidate branch
- **WHEN** an execution job is initiated for a validated project and change
- **THEN** a dedicated worktree directory is created under `.minime/worktrees/<job_id>` checking out a fresh candidate branch `minime/<change_id>-<job_id>` from the project's base branch.

### Requirement: Worktree safety and path isolation
The system SHALL ensure the worktree path is strictly within the project's configured boundary and does not collide with existing active worktrees.

#### Scenario: Existing or dirty worktree path prevented
- **WHEN** a job attempts to initialize a worktree path that already exists and is non-empty
- **THEN** the system SHALL reject reusing the dirty directory, log an error event, and fail the job initialization cleanly.

### Requirement: Candidate SHA capture
The system SHALL extract and record the candidate head commit SHA from the worktree upon completion of changes.

#### Scenario: Candidate head commit recorded
- **WHEN** the primary implementer completes execution in the worktree
- **THEN** the system SHALL query `git rev-parse HEAD` within the worktree and record the candidate head SHA in the job record.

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

### Requirement: Repository Git exclusions for generated caches
Before candidate changes are evaluated or committed, the system SHALL add standard generated build-cache patterns to the repository's effective `.git/info/exclude`. For linked worktrees, Git resolves this to shared repository metadata, so the exclusions apply to all worktrees of that clone. Git-based cleanliness and Commit Guardian checks SHALL honor the effective Git exclusion rules and SHALL NOT abort solely because matching generated files exist.

#### Scenario: Generated cache files do not block candidate commit
- **GIVEN** a managed worktree contains generated files under `.angular/cache/`, `.turbo/`, `.next/cache/`, or `node_modules/.cache/`
- **WHEN** the workspace guardian prepares the worktree and Commit Guardian evaluates untracked files
- **THEN** the patterns are present in the effective exclude file returned by Git for that worktree
- **AND** Git reports those files as ignored and Commit Guardian does not abort solely because they exist.

#### Scenario: Ordinary untracked files remain visible
- **GIVEN** a managed worktree contains an untracked file that does not match an approved local exclusion
- **WHEN** Commit Guardian evaluates the worktree
- **THEN** Git continues to report that file as untracked
- **AND** the existing commit safety policy applies to it.
