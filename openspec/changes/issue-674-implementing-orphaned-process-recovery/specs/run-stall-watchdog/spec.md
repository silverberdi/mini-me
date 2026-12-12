## ADDED Requirements

### Requirement: Orphaned IMPLEMENTING work with partial changes is actionable
When the Watchdog observes that an `IMPLEMENTING` stage process is proven absent and the managed worktree contains partial changes, it MUST preserve the worktree and expose a bounded recovery decision through the existing Run-bound human-gate path. The current question and options MUST identify the failed attempt and affected Run/worktree. The gate MUST offer resuming the same Run while preserving the partial worktree and keeping the Run stopped with the worktree preserved. If Run, attempt, or worktree ownership is ambiguous, the system MUST omit any resume action and preserve the worktree for human handling. It MUST NOT report `structural_improvement_required` without actionable options, discard partial changes, or treat the interrupted attempt as successful.

#### Scenario: Proven orphan leaves partial worktree changes
- **GIVEN** an `IMPLEMENTING` process is proven absent and the exact Run-owned worktree contains tracked or untracked partial changes
- **WHEN** the Watchdog records the orphan observation
- **THEN** it preserves the worktree and durable Run event evidence
- **AND** exposes the current gate with options to resume the same Run while preserving the worktree or keep the Run stopped while preserving it
- **AND** does not advance the Run or erase partial changes

#### Scenario: Orphaned implementation has a clean worktree
- **GIVEN** the `IMPLEMENTING` process is proven absent, the Run and candidate identity match, and the managed worktree has no partial changes
- **WHEN** canonical recovery evaluates the orphan
- **THEN** it may use the existing bounded recovery path for the same Run and stage
- **AND** records the abandoned attempt and recovery outcome in the existing Run event stream

#### Scenario: Orphan ownership or candidate evidence is ambiguous
- **GIVEN** the process is absent but the Run, attempt, candidate, or worktree ownership cannot be proven
- **WHEN** recovery is presented to the operator
- **THEN** the system preserves the worktree and presents only a hold/preserve action
- **AND** it does not dispatch implementation work or perform cleanup
