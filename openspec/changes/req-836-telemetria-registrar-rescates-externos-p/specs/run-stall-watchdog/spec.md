# Spec Delta

## ADDED Requirements

### Requirement: Watchdog origin remains authoritative
The system SHALL classify an intervention executed through Watchdog's authorized recovery path as Watchdog recovery, regardless of the configured provider or agent identity, and SHALL not classify it as an external rescue.

#### Scenario: Antigravity acting for Watchdog is not external
- **GIVEN** Antigravity performs a bounded recovery after Watchdog identifies an eligible technical stall
- **WHEN** the intervention outcome is recorded
- **THEN** the outcome is classified under Watchdog recovery
- **AND** it is excluded from confirmed external-rescue counts

#### Scenario: Provider identity does not determine origin
- **GIVEN** the same configured agent identity can execute work under Watchdog or an authorized external intervention path
- **WHEN** an outcome is classified
- **THEN** the classification uses the recorded authority and linked Run evidence
- **AND** it does not use the agent name as the origin signal

### Requirement: Watchdog and external records do not overwrite history
The system SHALL preserve Watchdog diagnoses/recovery facts and external intervention facts as distinct append-only evidence, and SHALL leave the Run state unchanged when an external audit record is registered.

#### Scenario: Distinct histories feed one projection
- **GIVEN** a Run has one Watchdog recovery and one external intervention attempt
- **WHEN** autonomy evidence is assembled
- **THEN** both facts remain separately identifiable with their own origin and result
- **AND** neither fact overwrites or rewrites the other

#### Scenario: External registration cannot invoke Watchdog
- **GIVEN** an authorized client submits an external intervention audit record
- **WHEN** the record is accepted
- **THEN** Watchdog is not started or invoked by that registration
- **AND** no scheduler, claim, stage, or Run transition is performed
