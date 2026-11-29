# Spec Delta

## ADDED Requirements

### Requirement: Watchdog on-demand retry audit
The control plane SHALL persist an on-demand Watchdog retry as an immutable, transactional `OperatorActionRecord` bound to the current project, Run, stage, candidate, diagnosis identity, and actor. It SHALL expose the accepted or rejected action result without allowing a stale or ambiguous request to authorize another Run.

#### Scenario: Accepted Watchdog retry is durable
- **WHEN** the Watchdog proves a mechanical recovery and requests a retry for the current Run
- **THEN** PostgreSQL atomically records type `RETRY`, state `ACCEPTED`, and actor `system:watchdog_ondemand`
- **AND** the record contains the Run/stage/candidate identity and sanitized diagnosis reference

#### Scenario: Stale diagnosis is rejected
- **WHEN** the on-demand request refers to a changed Run, stage, candidate, or current gate
- **THEN** the action is rejected with a clear stale-state reason
- **AND** no retry, lifecycle transition, or scheduler wake-up is emitted

#### Scenario: Duplicate delivery returns prior result
- **WHEN** the same action identity is submitted again
- **THEN** the control plane returns the existing action result
- **AND** it creates no duplicate record or external wake-up effect
