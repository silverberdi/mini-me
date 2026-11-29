# Spec Delta

## ADDED Requirements

### Requirement: On-demand retry scheduler convergence
An accepted on-demand Watchdog retry SHALL enter the existing canonical recovery authority and scheduler reconciliation path. The notification SHALL be a wake-up hint only; it SHALL not dispatch a parallel scheduler, bypass claims/fencing, mutate Run state directly, or replay a retry whose durable action has already been accepted.

#### Scenario: Accepted retry resumes through the next scheduler cycle
- **WHEN** an accepted on-demand retry is followed by `notify_scheduler_wakeup`
- **THEN** the existing scheduler observes the durable action and re-evaluates the same Run in its next cycle
- **AND** recovery uses the existing claim, fencing, candidate, and idempotency checks

#### Scenario: Wake-up delivery is repeated
- **WHEN** the same accepted diagnosis causes more than one wake-up notification
- **THEN** reconciliation remains idempotent
- **AND** it does not dispatch a second agent or create a second retry

#### Scenario: Canonical authority denies recovery
- **WHEN** the Run, candidate, claim, or gate no longer satisfies recovery preconditions
- **THEN** the scheduler records the denial and preserves the current human gate or recovery hold
- **AND** it does not bypass the denial because the original request was forced
