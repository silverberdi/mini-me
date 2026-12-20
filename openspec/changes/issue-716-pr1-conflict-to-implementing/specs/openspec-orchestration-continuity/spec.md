## ADDED Requirements

### Requirement: PR1 merge conflict detection and automatic return to IMPLEMENTING
When evaluating an open PR1 in `PR1_PENDING`, the coordinator SHALL inspect the PR's mergeability state (`mergeable`, `mergeable_state` / `mergeStateStatus`) from GitHub before waiting indefinitely on CI or failing generically on merge. When GitHub reports a merge conflict (`mergeable is False`, `mergeable == "CONFLICTING"`, or `mergeable_state`/`mergeStateStatus` equal to `"dirty"`/`"DIRTY"`), the system SHALL NOT wait for an inactivity stall timeout or escalate a generic `structural_improvement_required` gate. Instead, within configured correction limits, it SHALL transactionally return the run to `IMPLEMENTING` with an actionable finding in `pending_corrections` instructing the implementer to sync the candidate branch with `origin/<base_branch>`, resolve conflicts, and revalidate before retrying PR1. If configured correction limits are exhausted, it SHALL escalate cleanly to `NEEDS_HUMAN`.

#### Scenario: Conflicting PR1 returns automatically to IMPLEMENTING
- **GIVEN** an active run in `PR1_PENDING` with an open `pr1_number` whose GitHub state reports `mergeable: false` and `mergeable_state: "dirty"` (or `CONFLICTING`/`DIRTY`)
- **AND** the run has remaining correction attempts within configured limits
- **WHEN** the coordinator evaluates `PR1_PENDING`
- **THEN** it transitions the run transactionally to `IMPLEMENTING`
- **AND** persists an actionable finding in `stop_details.pending_corrections` naming `origin/<base_branch>`, conflict resolution, and revalidation
- **AND** records the stage transition event without waiting for an inactivity timeout.

#### Scenario: Conflicting PR1 respects correction limits
- **GIVEN** an active run in `PR1_PENDING` with a conflicting PR1 whose configured correction limit is already exhausted
- **WHEN** the coordinator evaluates `PR1_PENDING`
- **THEN** it does not loop back to `IMPLEMENTING`
- **AND** escalates to `NEEDS_HUMAN` with the conflict details preserved.

#### Scenario: Unknown or clean mergeability does not trigger conflict return
- **GIVEN** an open PR1 whose GitHub state reports `mergeable: true` / `"clean"` or `mergeable: null` / `"unknown"`
- **WHEN** the coordinator evaluates `PR1_PENDING`
- **THEN** it does not return the run to `IMPLEMENTING` as a conflict and continues normal CI/merge evaluation.
