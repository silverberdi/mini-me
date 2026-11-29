# Spec Delta

## MODIFIED Requirements

### Requirement: Watchdog context in Trabajo Actual
The existing `Diagnóstico & Supervisión` card SHALL show only server-confirmed activity timing and pulse state for the selected active run, a chronological timeline of that run's persisted Watchdog interventions, and a link to `/mejora-continua`. An authorized operator MAY request an immediate diagnosis through the existing Watchdog authority; the UI SHALL show accepted/running/completed/error states from API responses, SHALL distinguish automatic resumption from a human-required decision with the specific returned reason, and SHALL NOT claim that a diagnosis or recovery succeeded before its result is persisted.

#### Scenario: Show current run supervision
- **WHEN** Trabajo Actual displays an active run with persisted activity and Watchdog records
- **THEN** the card presents the current stage's elapsed time, latest observed activity, and interventions for that run
- **AND** links to the improvement feed
- **AND** does not mix records from another project, run, stage, or candidate

#### Scenario: Request immediate diagnosis
- **WHEN** an authorized operator requests diagnosis for the selected active run
- **THEN** the API routes the request through existing claim and recovery authorities
- **AND** the card reflects the returned accepted or final state without bypassing a human gate

#### Scenario: No active run or no Watchdog evidence
- **WHEN** there is no active run or no persisted Watchdog record for it
- **THEN** the card shows the existing no-active-run or no-intervention state
- **AND** it does not fabricate a health score, pulse, diagnosis, or timeline entry

#### Scenario: Mechanical resumption is explicit
- **WHEN** the forced diagnosis is accepted and the retry is durably persisted
- **THEN** Trabajo Actual states that the Run was resumed automatically and shows the returned action/result identity
- **AND** it does not report success before the persisted accepted result is available

#### Scenario: Human intervention is explicit
- **WHEN** the diagnosis identifies a substantive review rejection, unresolved conflict, or another non-recoverable condition
- **THEN** Trabajo Actual states that automatic resumption is unavailable
- **AND** it displays the specific sanitized reason and the need for operator intervention
