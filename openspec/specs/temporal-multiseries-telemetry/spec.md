# temporal-multiseries-telemetry Specification

## Purpose

Define a trustworthy temporal telemetry contract that lets operators compare portfolio and project trends across autonomy, active machine delivery time, and liquidated cost without fabricating missing observations or conflating human waits with processing.

## Requirements

### Requirement: Temporal multi-series telemetry projection
The system SHALL expose a Dashboard telemetry projection over a bounded historical window, defaulting to the latest 30 calendar days, with a common daily or weekly time bucket and the selected operational dimension of autonomy, delivery time, or liquidated cost. The projection SHALL include one prominent `Global (Todos los proyectos)` scope and one scope for every registered project represented by verifiable observations, with stable project identity and an explicit no-data state when no observation exists for a bucket. The delivery-time dimension SHALL expose separately identified effective-work, total-elapsed, and observed-wait series for each represented scope; the human-gate wait SHALL remain identifiable within wait evidence. Each point SHALL expose its unit, source coverage, eligible-run count, and data quality so differently sourced or incomplete observations are not silently combined.

#### Scenario: Global and project trends share a time axis
- **WHEN** the selected window contains verifiable observations for two registered projects across multiple days
- **THEN** the Dashboard returns a common ordered bucket axis
- **AND** returns a Global scope aggregated across those projects plus one independently attributable scope per project
- **AND** does not place observations on unrelated run-order positions or an invented bucket

#### Scenario: Time dimension distinguishes its measures
- **WHEN** the selected window contains comparable completed Run observations for effective work, total elapsed time, and observed waits
- **THEN** the projection exposes separate identified time series for those measures for the Global and represented project scopes
- **AND** reports the human-gate wait as an identifiable wait category
- **AND** does not merge the three measures into one value

#### Scenario: Empty or incomplete historical data
- **WHEN** the selected window has no verifiable observations for a dimension or a bucket has no observation for a represented project
- **THEN** the projection identifies the dimension or bucket as having no data
- **AND** does not substitute zero, a fabricated percentage, an estimated cost, or a repeated last value

### Requirement: Continuous autonomy and active machine time
The system SHALL calculate autonomy for completed Runs from the proportion of traversed stages with complete, unambiguous outcome evidence. A traversed stage SHALL count as autonomous when authoritative persisted evidence shows that it completed without rescue by a human or another agent, or a technical blocker; successful deterministic Watchdog remediation without operator action SHALL count as autonomous for that stage. A required governance, scope, or authorization gate SHALL be reported separately and SHALL NOT reduce the autonomy numerator or denominator. A technical block resolved through operator action or another agent's rescue SHALL be reported as a rescue and its affected stage SHALL NOT count as autonomous. Incomplete, failed, cancelled, or evidence-ambiguous Runs SHALL NOT be silently classified as autonomous or rescued. Buckets with no eligible observations SHALL return explicit no-data, not zero or a fabricated percentage. Technical retries, loops, and rescue evidence MAY be reported separately but SHALL NOT be blended into the stage proportion as a synthetic per-Run binary score. The delivery-time dimension SHALL distinguish effective-work duration, total elapsed duration, and observed waiting duration from explicit persisted temporal evidence; human-gate wait SHALL be separately identifiable. It SHALL NOT treat unclassified residual time or stage durations of unknown coverage as measured effective work or wait.

#### Scenario: Aggregate autonomy uses completed-run stage evidence
- **WHEN** a time bucket contains completed Runs with complete evidence of the stages each Run traversed and whether each eligible stage completed autonomously
- **THEN** each Run's autonomy value is the percentage of its eligible traversed stages completed autonomously
- **AND** the bucket autonomy percentage is the bounded aggregate of those eligible Run stage proportions
- **AND** a Run successfully recovered by an eligible Watchdog playbook counts recovered stages as autonomous if no operator action was required

#### Scenario: Human gate response counts as operator intervention
- **WHEN** a completed Run required an operator to answer a human gate for a traversed stage
- **THEN** the response is recorded as an operator action and classified from the gate evidence as governance authorization or technical rescue
- **AND** a required governance authorization is reported outside the autonomy numerator and denominator
- **AND** a technical rescue makes its affected stage non-autonomous
- **AND** a governance wait is not mislabeled as a technical failure or retry

#### Scenario: Technical rescue is distinct from required authorization
- **WHEN** a completed Run has evidence that an operator or another agent had to resolve a technical block in a traversed stage
- **THEN** the affected stage is reported as a rescue outcome and is not counted in the autonomous numerator
- **AND** the Run contributes to the eligible denominator only when its stage and rescue evidence is complete and unambiguous

#### Scenario: Missing outcome evidence is not fabricated
- **WHEN** a Run is incomplete, failed, cancelled, or lacks unambiguous evidence for its traversed stages
- **THEN** it is excluded from the autonomy numerator and denominator
- **AND** a bucket with no eligible completed Runs is represented as no-data

#### Scenario: Retries and active machine time remain distinct
- **WHEN** a completed Run contains retries or same-work loops and has recorded active-work and wait intervals
- **THEN** retries and loops remain separately identifiable evidence rather than a fabricated per-Run autonomy percentage
- **AND** effective work sums only explicit active-work intervals while waits are reported separately

#### Scenario: Successful autonomous recovery remains autonomous
- **WHEN** a completed Run has evidence of a successful deterministic Watchdog remediation without operator or other-agent rescue
- **THEN** the affected stage remains autonomous
- **AND** the recovery is separately identifiable from clean execution

#### Scenario: Retries lower autonomy without binary collapse
- **WHEN** two time buckets have comparable completed-run counts and operator-rescue rates, but one has more technical retries or same-work loops
- **THEN** the autonomy percentage remains the observed aggregate of eligible traversed-stage proportions
- **AND** retry and loop evidence remains separately visible and is not converted into a fabricated per-Run 0% or 100% value

#### Scenario: Active machine time excludes human waits
- **WHEN** a Run has recorded active-work intervals and one or more explicit human-gate waiting intervals
- **THEN** its effective-work observation sums only active-work intervals
- **AND** its total elapsed observation uses the verified Run start and completion timestamps
- **AND** the human-gate waiting intervals contribute to observed waits and remain separately identifiable

#### Scenario: Unknown residual is not reported as measured wait
- **WHEN** total elapsed time exceeds the sum of known active-work and explicit wait intervals
- **THEN** the unmatched residual is reported as unclassified or incomplete coverage
- **AND** it is not presented as measured waiting time

#### Scenario: Governance gate is distinct from technical blocking
- **WHEN** a completed Run traversed six stages, one stage records a required proposal governance authorization, and the other five eligible stages completed autonomously
- **THEN** the Run autonomy value is 100 percent for its five eligible stages
- **AND** the projection reports the governance authorization separately from a technical block, failure, or rescue

### Requirement: Autonomy intervention outcome visibility
The autonomy projection SHALL distinguish eligible completed Runs and their traversed-stage outcomes across clean autonomous execution, autonomous SRE recovery, required governance authorization, technical blocking or failure, and rescue by an operator or another agent. It SHALL derive these categories only from complete, immutable intervention, stage, gate, and operator-action evidence linked to the Run; successful autonomous recovery SHALL remain autonomous in the aggregate. A required governance gate SHALL NOT be classified as rescue. Where out-of-band interventions cannot be linked by an authorized evidence source, the projection SHALL disclose that coverage limitation and SHALL NOT infer that no rescue occurred. Incomplete or contradictory evidence SHALL be excluded from classification and surfaced as unverified/no-data rather than guessed.

#### Scenario: Clean run and autonomous recovery are distinguished
- **WHEN** completed Runs have evidence respectively showing no intervention and a successful autonomous SRE intervention with no operator action
- **THEN** the projection exposes separate counts for clean completion and autonomous recovery
- **AND** both remain in the autonomous share under the autonomy definition

#### Scenario: Operator-needed run is identified
- **WHEN** a completed Run has evidence of operator action or another-agent rescue for a non-governance technical block
- **THEN** the projection identifies the affected stage as requiring rescue
- **AND** includes its non-autonomous stage outcome in the eligible completed-Run projection

#### Scenario: Intervention evidence is missing or contradictory
- **WHEN** a Run has an intervention record without a conclusive result, or its intervention and operator-action evidence conflict
- **THEN** the projection excludes it from the outcome categories and autonomy percentage
- **AND** reports it as unverified rather than inferring success or autonomy

#### Scenario: Governance authorization is visible independently
- **WHEN** a Run has a resolved proposal or scope-authorization gate and complete evidence for all other eligible autonomous stages
- **THEN** the projection reports the governance authorization as its own outcome
- **AND** does not classify that authorization as a technical block, rescue, or an all-or-nothing operator-needed Run

### Requirement: Proportional autonomy projection preserves bounded evidence
The system SHALL expose enough per-point autonomy evidence to explain the numerator, eligible denominator, and distinct governance, autonomous-recovery, technical-block, and rescue outcomes used for each temporal bucket, SHALL bound the resulting percentage to 0 through 100, and SHALL preserve explicit no-data for buckets without eligible stage evidence.

#### Scenario: Point explains proportional autonomy
- **WHEN** a project bucket contains two eligible completed Runs with stage proportions of 5/5 and 4/4
- **THEN** the point value is the documented aggregate of those proportions
- **AND** its evidence reports the eligible stage and Run counts and separately counted governance, recovery, technical-block, and rescue outcomes
- **AND** the value is between 0 and 100 inclusive

#### Scenario: No eligible stage evidence remains no-data
- **WHEN** all completed Runs in a bucket lack complete traversed-stage evidence
- **THEN** the bucket is marked no-data
- **AND** the projection does not substitute 0 percent

### Requirement: Interactive series visibility and isolation
The Dashboard SHALL provide an interactive legend for every visible Global or project scope and each independently identified time measure in the temporal dimensions. The operator SHALL be able to toggle any individual series, activate `Aislar`/Solo for exactly one selected series, restore the complete selection, and hover a legend chip or line so non-focused series are visibly attenuated without being removed from context.

#### Scenario: Toggle and Solo preserve series identity
- **WHEN** the operator toggles a project time measure and then activates `Aislar` for the Global effective-work series
- **THEN** the toggled project time measure becomes hidden
- **AND** only the Global effective-work series remains emphasized in Solo mode
- **AND** the legend preserves the identity and available visibility control for every series

#### Scenario: Hover attenuates without mutating selection
- **WHEN** the operator hovers a project line or its legend chip
- **THEN** the hovered series is emphasized and the other rendered series are attenuated
- **AND** the underlying toggle/Solo selection is unchanged when the hover ends

### Requirement: Dimension compatibility and current-work preservation
The Dashboard SHALL apply the same temporal axis, Global/project scope identity, legend controls, Solo mode, hover attenuation, and no-data semantics when the operator switches among `Calidad / Autonomía`, `Tiempos de Entrega`, and `Costo liquidado`. The time dimension SHALL expose the separately identified effective-work, total-elapsed, and observed-wait measures with comparable units and evidence quality. The change SHALL NOT alter the authoritative data, navigation, or presentation contract of the focalized Trabajo Actual summary.

#### Scenario: All three dimensions retain interaction behavior
- **WHEN** the operator switches through autonomy, delivery time, and liquidated cost
- **THEN** each dimension renders the Global and project scopes on the common temporal axis
- **AND** each dimension exposes toggle, Solo, hover attenuation, and explicit no-data behavior
- **AND** the time dimension exposes its three measures as independently toggleable series

#### Scenario: Trabajo Actual remains focalized
- **WHEN** the operator opens or refreshes the Dashboard while the temporal telemetry projection is loaded
- **THEN** the existing active-work summary continues to show only its authoritative Run/Request/stage information and navigation
- **AND** telemetry loading or interaction does not invent progress, replace its source, or change Trabajo Actual behavior

### Requirement: Reliable telemetry baseline and historical comparability
The system SHALL start a comparable autonomy/time series only from Runs whose persisted evidence satisfies the applicable measurement contract and SHALL identify that baseline through its verifiable source coverage and observation time. Existing historical event, gate, action, and duration records SHALL remain immutable. Historical Runs MAY be reclassified only when their persisted evidence conclusively supports the same autonomy and time definitions; all other historical observations SHALL remain available as history but be marked unverified, incomplete, or incomparable and excluded from the trusted aggregate.

#### Scenario: First contract-complete Run establishes the comparable baseline
- **WHEN** a completed Run is the first to contain complete, unambiguous evidence required for the autonomy and time measures
- **THEN** it is eligible for the trusted series from its observed completion time
- **AND** the projection exposes the source coverage and the beginning of the comparable series

#### Scenario: Historical data is preserved without unsupported backfill
- **WHEN** historical Runs have only ambiguous or incomplete intervention or duration evidence
- **THEN** their persisted records remain unchanged
- **AND** they are marked unverified or incomparable and excluded from trusted aggregates
- **AND** historical Runs with conclusive compatible evidence may be classified under the same definitions

#### Scenario: Measurement definitions change
- **WHEN** an observation uses a different measurement definition or incompatible source coverage from the selected series
- **THEN** it is not silently combined with the existing aggregate
- **AND** the projection identifies the incompatible or unavailable measurement coverage

### Requirement: Settled cost telemetry sums unique ledger entries without averaging
The `cost` temporal telemetry dimension SHALL aggregate unique settled `budget_ledger` charges in USD with decimal precision preserved until presentation, rather than averaging values or summing averages. It SHALL expose consistent range totals, selectable breakdown by project or effective provider/model, and run/stage/retry detail preserving period and project filters, without provider, model, executor, or project-name special cases.

#### Scenario: Period aggregation sums unique settled charges
- **GIVEN** multiple unique settled ledger charges within the same time bucket, including retry charges and failed or cancelled runs
- **WHEN** the system projects the `cost` dimension for that period
- **THEN** each bucket reports the exact decimal sum of unique settled charges in USD rather than an average
- **AND** no synthetic zero is emitted when no settled charge exists in scope

### Requirement: Batch loading for temporal telemetry dimensions
`TemporalMultiseriesTelemetryService` SHALL batch-load stage events, Watchdog actions, and `budget_ledger` entries per project/run set rather than querying `list_by_run` or `list_by_project` inside per-run loops, preserving identical series, points, exclusions, and decimal precision.

#### Scenario: Projecting all three dimensions avoids per-run repository loops
- **GIVEN** multiple runs across multiple projects with stage events, Watchdog actions, and settled ledger entries
- **WHEN** `autonomy`, `time`, and `cost` dimensions are projected
- **THEN** stage events, Watchdog actions, and ledger entries are loaded in bounded batch calls rather than once per run
- **AND** all projected points, values, and exclusion counts remain identical

### Requirement: External rescue outcomes in autonomy projection
The autonomy projection SHALL distinguish confirmed external rescues, Watchdog recoveries, governance authorizations, and unconfirmed attempts using only immutable evidence linked to the same Run and stage.

#### Scenario: Confirmed external rescue excludes only its stage
- **GIVEN** a completed Run has a confirmed external rescue for one traversed stage and autonomous evidence for two other stages
- **WHEN** autonomy is projected
- **THEN** the rescued stage is excluded from the autonomous numerator
- **AND** the other stages remain eligible for the autonomous numerator
- **AND** the projection does not collapse the whole Run to zero percent

#### Scenario: Watchdog recovery remains distinct
- **GIVEN** a Run has a successful deterministic Watchdog recovery without an external intervention
- **WHEN** autonomy outcomes are projected
- **THEN** the recovery is shown as Watchdog recovery
- **AND** it is not labeled as an external rescue or attributed to the Watchdog agent identity as an external actor

### Requirement: Actor and coverage disclosure
The autonomy projection SHALL show an actor breakdown for confirmed external rescues when supported and SHALL disclose incomplete or unverified coverage when out-of-band interventions cannot be observed through the authorized registry.

#### Scenario: Actor breakdown uses recorded evidence
- **GIVEN** two confirmed external rescues have distinct recorded actors and linked result evidence
- **WHEN** the corresponding autonomy bucket is projected
- **THEN** the bucket exposes the confirmed rescue count grouped by those actors
- **AND** it keeps governance and Watchdog outcomes in separate categories

#### Scenario: Missing out-of-band coverage is explicit
- **GIVEN** the system cannot observe interventions outside the authorized registry for a Run or bucket
- **WHEN** the autonomy projection is requested
- **THEN** it marks coverage as incomplete or unverified
- **AND** it does not infer that no external rescue occurred

### Requirement: No retrospective or temporal rescue attribution
The autonomy projection SHALL NOT infer an external rescue from agent identity, event absence, temporal proximity, or a record belonging to another Run or stage.

#### Scenario: Nearby unrelated event is not attributed
- **GIVEN** an intervention record occurs near a Run transition but lacks a same-Run and same-stage result link
- **WHEN** the projection evaluates that transition
- **THEN** it leaves the transition unconfirmed or unverified
- **AND** it does not change the autonomous count or credit the actor

#### Scenario: Replayed record preserves the metric
- **GIVEN** a confirmed external rescue record is submitted again with the same idempotency ID
- **WHEN** the projection is recomputed
- **THEN** the event and rescue count remain single
- **AND** no additional stage is removed from the autonomous numerator
