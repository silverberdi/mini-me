# Spec Delta

## ADDED Requirements

### Requirement: External rescues are visible in temporal telemetry
The temporal projection SHALL expose confirmed external-rescue counts separately from Watchdog recoveries and ordinary governance authorizations, using only the authoritative #836 records linked to the same Run and stage.

#### Scenario: Count confirmed external rescues without relabeling other interventions
- **GIVEN** a queried window contains confirmed external-rescue records, Watchdog recoveries, and ordinary human authorizations
- **WHEN** the Dashboard builds the autonomy series
- **THEN** the point exposes the confirmed external-rescue count as its own outcome
- **AND** Watchdog recoveries and governance authorizations remain separately identifiable
- **AND** no intervention from another Run or stage is included

#### Scenario: No authoritative rescue records do not become inferred rescues
- **GIVEN** the queried window or project has no #836 external-rescue record
- **WHEN** the temporal series is constructed
- **THEN** the projection does not infer a rescue from logs, pull requests, actor identity, or temporal proximity
- **AND** it returns zero only when an authoritative measurement explicitly counted zero
- **AND** otherwise preserves the dimension or point as no-data

### Requirement: External rescue duration is isolated from effective work
The Time dimension SHALL expose accumulated external-rescue duration only from authoritative start and end timestamps, without adding that duration to effective agent work or inventing a duration from incomplete marks.

#### Scenario: Complete rescue interval contributes to observed time
- **GIVEN** a confirmed #836 rescue has valid start and end timestamps for a Run and stage
- **WHEN** the Time telemetry is projected for the containing window
- **THEN** the external-rescue duration is exposed as an identified time measure
- **AND** it contributes to observed waiting time
- **AND** it is excluded from effective agent work

#### Scenario: Incomplete rescue interval remains unmeasured
- **GIVEN** a confirmed external rescue is missing either its start or end timestamp, or the interval is contradictory
- **WHEN** the Time telemetry is projected
- **THEN** no duration is fabricated
- **AND** the affected duration is represented as incomplete/no-data coverage
- **AND** effective work and other measured waits are not changed by the missing interval

### Requirement: Reference Run rescues remain traceable
The temporal projection SHALL preserve distinct, Run-linked evidence for the three published #837 reference rescues without treating pull requests or narrative timestamps as the rescue authority.

#### Scenario: Published Run #837 rescue references are represented
- **GIVEN** Run `3fbbb8af-026b-40ca-a802-c78916e0da95` has the authoritative records corresponding to the IMPLEMENTING, CODE_REVIEW, and PR1_PENDING/DOC_CLOSING rescues
- **WHEN** the Dashboard queries the matching temporal window
- **THEN** it represents the three rescues by their recorded stages and measured intervals when complete
- **AND** it keeps PR #866, PR #871, PR #874, and authorization `a30c4fa7-9af1-4533-bccd-24b5f04aea25` as linked evidence/context rather than a substitute source
