## ADDED Requirements

### Requirement: Stage bottleneck and wait breakdown projection
The system SHALL expose a read-only projection of observed minutes per stage in `min-run`, separating `effective_work`, `capacity_wait`, `human_approval_wait`, `other_observed_wait`, `uncovered_span` (when stage bounds are known), and `Espera de despacho`. Overlapping intervals within a Run SHALL be merged, contradictory or untimed intervals excluded, and unbounded stages reported as `sin medición` outside the total.

#### Scenario: Separate capacity wait, approval wait, and effective work by project
- **GIVEN** runs with observed intervals for effective work, capacity wait, and human approval wait across stages
- **WHEN** the operator filters stage bottlenecks by period and project
- **THEN** each observed interval is attributed to its category using only verified start/end timestamps and evidence sources
- **AND** granted authorizations without a prior wait-start interval are not counted as wait duration

#### Scenario: Merge overlapping intervals and exclude contradictory evidence
- **GIVEN** a run with duplicated or overlapping intervals in the same stage and one contradictory interval where end precedes start
- **WHEN** the projection aggregates observed minutes
- **THEN** overlapping intervals are merged so no time is double-counted
- **AND** the contradictory interval is flagged and excluded from the breakdown total rather than imputed as wait

#### Scenario: Label aggregates in min-run and separate dispatch wait
- **GIVEN** two concurrent runs traversing the same stage and one run with an observed pre-stage dispatch wait
- **WHEN** the operator inspects the stage bottleneck projection
- **THEN** stage totals are labeled in `min-run` with traceable per-run interval contributions
- **AND** pre-stage dispatch wait is reported in `Espera de despacho` rather than assigned to a fabricated stage

### Requirement: Independent stacked-bar bottleneck view on Dashboard
The Dashboard SHALL render an independent stacked-bar view of stage bottlenecks and waits in `min-run` using Chart.js 4 directly without modifying the existing `Calidad / Autonomía`, `Tiempos de Entrega`, or `Costo liquidado` charts. Selecting any stage bar SHALL display the contributing runs, intervals, evidence origins, coverage, and `sin medición` counts.

#### Scenario: Inspect stage bar detail and preserve existing charts
- **WHEN** the operator opens the stage bottleneck view and selects a stage bar
- **THEN** the Dashboard displays the stacked `min-run` breakdown, coverage, `sin medición` count, and the contributing runs and intervals for that stage
- **AND** the existing `Tiempos de Entrega`, `Calidad / Autonomía`, and `Costo liquidado` charts remain unchanged
