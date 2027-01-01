# Spec Delta

## ADDED Requirements

### Requirement: Dashboard renders external-rescue telemetry distinctly
The Dashboard SHALL render the external-rescue count and measured duration as identified telemetry while preserving existing chart dimensions, project/window filters, and explicit no-data states.

#### Scenario: Temporal charts show rescue count and time
- **GIVEN** the Dashboard receives temporal autonomy and Time projections containing confirmed external rescues
- **WHEN** the operator opens or refreshes the telemetry charts
- **THEN** the charts expose the external-rescue count and the measured external-rescue duration with clear labels
- **AND** the values remain distinct from Watchdog recovery, governance authorization, and effective agent time
- **AND** existing series identity and filters remain stable

#### Scenario: Dashboard shows no-data without rescue records
- **GIVEN** the selected project or window has no authoritative external-rescue measurement
- **WHEN** the telemetry charts render
- **THEN** they show no-data for the missing measurement
- **AND** they do not display an inferred zero, duration, or rescue derived from logs or pull requests

### Requirement: Stage bottlenecks distinguish external-rescue waiting
The stage bottleneck projection SHALL identify measured waiting attributed to external rescue separately from ordinary human approval wait, active effective work, capacity wait, and uncovered spans.

#### Scenario: Rescue wait is separate from human approval and active work
- **GIVEN** a stage has authoritative external-rescue intervals, human approval intervals, and active execution intervals
- **WHEN** the Dashboard computes the stage bottleneck breakdown
- **THEN** the stage exposes external-rescue wait as its own category
- **AND** the external-rescue wait is not included in human approval wait or effective work
- **AND** interval overlap is reconciled without double counting

#### Scenario: Missing or absent rescue evidence degrades cleanly
- **GIVEN** a stage has no #836 rescue record, or a rescue record lacks a complete measurable interval
- **WHEN** the bottleneck projection is calculated
- **THEN** no external-rescue wait is invented
- **AND** measured zero is shown only when the authoritative evidence measured zero
- **AND** otherwise the category remains uncovered/no-data while other verified categories are preserved

### Requirement: Dashboard preserves reference rescue distinctions
The Dashboard SHALL make the three reference rescue stages from Run `3fbbb8af-026b-40ca-a802-c78916e0da95` distinguishable in bottleneck evidence when their authoritative records are present.

#### Scenario: Reference stages remain separately attributable
- **GIVEN** the authoritative records for rescues in IMPLEMENTING, CODE_REVIEW, and PR1_PENDING/DOC_CLOSING are available
- **WHEN** the operator inspects the stage bottleneck view
- **THEN** each rescue is attributable to its recorded stage and measured interval
- **AND** cleanup details, fix PR references, and the CODE_REVIEW authorization remain contextual evidence
- **AND** none is relabeled as a Watchdog recovery or ordinary human approval wait
