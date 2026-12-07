# Spec Delta

## MODIFIED Requirements

### Requirement: Operator can cancel an eligible active Run
Mini Me SHALL expose authenticated API and CLI operations to cancel a specific active Run when no stage job is active. A successful cancellation SHALL set the Run outcome to `CANCELLED`, clear its human gate, set it inactive, retain its existing stop details, and record the operator, reason, and time. The transition SHALL release the project's active Run slot and use the existing worktree ownership and cleanup rules. If the cancelled Run owns a dirty worktree and no other active Run references it, cancellation SHALL complete terminal force cleanup and Git pruning; if ownership or authorization cannot be verified, the Run SHALL still become CANCELLED while cleanup remains explicitly pending and the ownership record is retained for safe recovery.

#### Scenario: Cancel an active Run with no job
- **GIVEN** the Run is active and has no active stage job
- **WHEN** an authenticated operator cancels that Run with a reason
- **THEN** the Run becomes inactive with outcome `CANCELLED` and no human gate
- **AND** its prior stop details remain available with cancellation actor, reason, and time recorded
- **AND** the project can admit its next eligible Issue
- **AND** worktree cleanup follows the repository's durable ownership checks.

#### Scenario: Cancel removes a dirty owned worktree
- **GIVEN** the Run is CANCELLED, owns a dirty worktree, and no other active Run references its path
- **WHEN** cancellation cleanup runs
- **THEN** the system SHALL run `git worktree remove --force` and `git worktree prune`
- **AND** the path SHALL be absent from disk and its ownership SHALL be cleared or marked deleted.

#### Scenario: Reject cancellation for the wrong project or Run
- **GIVEN** the Run does not belong to the requested project
- **WHEN** an operator requests cancellation
- **THEN** Mini Me returns not found or conflict without mutating the Run or its job.

#### Scenario: Reject an executing or terminal Run
- **GIVEN** the Run has an active stage job or has a terminal outcome
- **WHEN** an operator requests cancellation
- **THEN** Mini Me fails closed with a clear conflict and preserves the Run, job, gate, and workspace.

#### Scenario: Handle a repeated cancellation safely
- **GIVEN** the same cancellation request was already accepted
- **WHEN** it is submitted again with the same idempotency key
- **THEN** Mini Me returns the recorded result without adding another transition or cleanup
- **AND** a different request cannot cancel an inactive or terminal Run.
