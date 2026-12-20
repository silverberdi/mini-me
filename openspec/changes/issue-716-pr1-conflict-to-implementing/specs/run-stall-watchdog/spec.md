## ADDED Requirements

### Requirement: Watchdog inspects PR1 conflict state before structural escalation
When diagnosing a run in `PR1_PENDING` that has an open `pr1_number` and `attempt_id: None`, the Watchdog/SRE Unblocker SHALL inspect the PR's mergeability state (`mergeable` / `mergeable_state` / `mergeStateStatus`) via the configured GitHub adapter when available. If PR1 is in merge conflict (`CONFLICTING`/`DIRTY`/`mergeable: false`), it SHALL NOT emit a generic `structural_improvement_required` classification solely for `attempt_id: None` and SHALL surface or trigger the conflict remediation path back to `IMPLEMENTING`.

#### Scenario: Watchdog diagnoses conflicting PR1 without structural escalation
- **GIVEN** a run in `PR1_PENDING` with `pr1_number` set and `attempt_id: None`
- **AND** GitHub reports `mergeable: false` / `mergeable_state: "dirty"` for that PR
- **WHEN** Watchdog evaluates the run
- **THEN** it does not classify the stall as `structural_improvement_required`
- **AND** identifies the PR1 merge conflict for automatic return to `IMPLEMENTING`.
