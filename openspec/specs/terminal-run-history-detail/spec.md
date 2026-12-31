# terminal-run-history-detail Specification

## Purpose

Define a trustworthy read-only detail for terminal Runs opened from Trabajo → Historial, preserving project/run isolation and exposing only measured temporal, intervention, stage, evidence, token, and liquidated-cost facts.

## Requirements

### Requirement: Terminal Run detail is project- and Run-scoped
The system SHALL expose a read-only detail only for a selected terminal Run and SHALL reject or show no data for an active, missing, or cross-project identity.

#### Scenario: Open completed, failed, or cancelled Run
- **WHEN** the operator opens a terminal Run from Trabajo → Historial
- **THEN** the detail shows only that Run and its owning project
- **AND** it renders the terminal outcome without changing the history, Run, or active-work projections.

#### Scenario: Active or cross-project identity is requested
- **WHEN** the requested Run is active, missing, or does not belong to the selected project
- **THEN** the detail does not expose another Run's data and reports an explicit unavailable/not-found state.

### Requirement: Summary reports measured time and intervention coverage
The detail SHALL show total duration, effective time, observed wait, confirmed interventions, and evidence quality using measured values only; missing or incomplete units SHALL be labeled `sin dato` or `parcial`, and zero SHALL mean measured zero.

#### Scenario: Terminal Run has reconciled intervals
- **WHEN** a terminal Run has reliable, conciliable temporal evidence
- **THEN** the summary shows total, effective, wait, and known residual durations with their sources
- **AND** human-gate wait remains distinguishable from other wait.

#### Scenario: Telemetry is absent or partial
- **WHEN** the Run lacks an interval, attribution, or complete intervention evidence
- **THEN** the affected summary field is `sin dato` or `parcial`
- **AND** absence of an intervention is not presented as a confirmed no-intervention fact.

### Requirement: Stage table preserves observed facts and evidence
The detail SHALL list recorded stages with result, effective time, observed wait, retries, relevant event, and links to available evidence; an unexecuted stage SHALL NOT be shown as completed.

#### Scenario: Run has recorded stages and evidence
- **WHEN** the operator opens the stage section of a terminal Run
- **THEN** each recorded stage shows its observed result, durations, retry count, relevant event, and available evidence link
- **AND** missing stage measurements remain unavailable rather than inferred.

#### Scenario: Stage has intervention evidence
- **WHEN** a stage contains confirmed human wait, normal approval, diagnostic action, Watchdog recovery, or external rescue evidence
- **THEN** the table labels the specific event and its source
- **AND** it does not duplicate or relabel an unconfirmed attempt as an external rescue.

### Requirement: External rescues use the #836 authority only
The detail SHALL read external-rescue facts from the source introduced by #836 when present and SHALL not implement, infer, duplicate, or require #836 for this Change.

#### Scenario: #836 source is available
- **WHEN** a terminal Run has a linked external-rescue fact from the #836 source
- **THEN** the detail shows that confirmed rescue once with its source and affected stage.

#### Scenario: #836 source is absent or incomplete
- **WHEN** no authoritative #836 rescue fact can be linked
- **THEN** the detail does not claim an external rescue or a confirmed absence of rescue
- **AND** it discloses the intervention coverage limitation.

### Requirement: Confirmed usage is attributed and deduplicated
The detail SHALL show tokens and liquidated cost only from confirmed Run-linked usage, grouped by effective provider and model, and SHALL not derive prices from tokens, balances, profiles, or estimates.

#### Scenario: Two models and a billed retry exist
- **WHEN** the Run has confirmed usage for two effective models and a retry sharing an already-settled usage identity
- **THEN** the detail preserves each effective provider/model breakdown
- **AND** the total equals the confirmed ledger sum without counting the repeated identity twice.

#### Scenario: Usage or settlement is unavailable
- **WHEN** tokens, attribution, amount, or liquidation is missing or unverifiable
- **THEN** the affected field is `sin dato` or `parcial`
- **AND** the detail does not display an invented zero, price, provider, model, or global balance.

### Requirement: Work-versus-wait bar is conditional and honest
The detail SHALL render at most one stacked work/wait bar only when intervals are reliable and conciliable, SHALL show known unclassified residual time, and SHALL omit the bar when data cannot support it.

#### Scenario: Reliable intervals reconcile
- **WHEN** measured work, wait, and residual intervals reconcile for the selected Run
- **THEN** the detail may display one bar with work, wait, and known-unclassified portions
- **AND** it displays no invented percentage or autonomy trend.

#### Scenario: Intervals are unreliable or have gaps
- **WHEN** interval coverage is missing, contradictory, or not conciliable
- **THEN** the detail omits the stacked bar
- **AND** it does not fill gaps with zero or a guessed percentage.

### Requirement: Historial detail does not widen product scope
The Change SHALL remain disabled to active execution and SHALL not add history columns, live metrics, model calls, production access, scheduler behavior, or changes to Trabajo actual, Dashboard global, #830, or #831.

#### Scenario: Operator views the new detail
- **WHEN** the operator opens a terminal Run detail from Trabajo → Historial
- **THEN** the view reuses existing read authorities and local/private fixtures only
- **AND** it performs no provider invocation, mutation, production call, or active-Run transition.

#### Scenario: Existing Trabajo surfaces are loaded
- **WHEN** the operator uses the existing history table, current-work view, or Dashboard
- **THEN** their existing columns, active-run behavior, and live metrics remain unchanged
- **AND** the new detail is limited to its summary and stage table.
