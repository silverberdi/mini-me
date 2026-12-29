# Execution Operations Dashboard Specification

## Purpose

Provides a unified operations dashboard read model, REST APIs, and self-contained web interface for multi-project orchestration visibility, real-time pipeline tracking, candidate authority management, and secret-scrubbed diagnostic presentation.

## Requirements

### Requirement: Change and Run Observability
The system SHALL provide a unified dashboard read model exposing discovered and active changes, orchestration runs, and execution states without requiring direct database queries.

#### Scenario: Overview query with active changes
Given registered projects and changes in various lifecycle states
When an operator queries the dashboard overview
Then the system SHALL return summary statistics, active executions, attention items, and change list
And each change entry SHALL include project identity, change name, current orchestration run, active job, current stage, executor, generation, candidate SHA, and timestamp.

#### Scenario: Empty state query
Given no registered changes or active runs
When an operator queries the dashboard overview
Then the system SHALL return empty lists for active executions and attention items with valid system health metadata.

### Requirement: Pipeline Stage Projection
The system SHALL expose the 6 core pipeline phases (readiness, implementation, deterministic checks, complementary review, DeepSeek audit, and PR/merge) derived strictly from durable persisted evidence.

#### Scenario: In-progress implementation stage
Given an orchestration run currently in stage `IMPLEMENTING`
When pipeline progress is projected
Then readiness SHALL be `PASSED`
And implementation SHALL be `RUNNING`
And checks, review, audit, and PR/merge SHALL be `NOT_STARTED`.

#### Scenario: Failed checks stage
Given an orchestration run where deterministic checks failed
When pipeline progress is projected
Then checks SHALL be `FAILED`
And review, audit, and PR/merge SHALL be `BLOCKED` or `NOT_STARTED`.

### Requirement: Attention and Blocker Surface
The system SHALL prominently surface runs requiring operator attention, including `NEEDS_HUMAN`, `WAITING_CAPACITY`, and `RECOVERY_BLOCKED` states with root cause details and structured stop codes.

#### Scenario: Run stopped at NEEDS_HUMAN
Given an orchestration run stopped with `NEEDS_HUMAN` stop outcome
When dashboard overview or change detail is requested
Then the run SHALL be included in attention items
And the item SHALL include canonical reason, structured stop code, and retry viability.

### Requirement: Candidate Authority and Stale Evidence Isolation
The system SHALL display the authoritative candidate generation, candidate SHA, and base SHA, and SHALL isolate review and audit evidence to the exact candidate generation.

#### Scenario: Remediation candidate generation
Given a run has progressed to generation 2
And generation 1 had an earlier review or audit
When change details are projected for the current generation
Then the candidate authority SHALL display generation 2 and generation 2 candidate SHA
And generation 1 review or audit results SHALL NOT be presented as valid approvals of generation 2.

### Requirement: Deterministic Check Result Presentation
The system SHALL project all deterministic check results for the current candidate, including check name, exit code, duration in milliseconds, PASS/FAIL status, and short diagnostic snippets.

#### Scenario: Check execution results
Given deterministic checks executed for candidate SHA `c1`
When check results are projected
Then each check result SHALL display check name, execution duration, exit code, and PASS/FAIL status bound to SHA `c1`.

### Requirement: Complementary Review Presentation
The system SHALL display the complementary review status, reviewer role and model, verdict, material finding count, mixed-authorship status, and finding details for the active candidate.

#### Scenario: Completed review with findings
Given a completed review with 1 blocker finding and 1 minor finding
When review details are projected
Then the verdict SHALL be `CHANGES_REQUIRED`
And material finding count SHALL be 1
And each finding SHALL include location, violated requirement, and severity.

### Requirement: DeepSeek Audit Presentation
The system SHALL display the independent DeepSeek Direct audit status, risk rating, material finding count, and audit summary for the active candidate.

#### Scenario: Audit completed with low risk
Given an independent DeepSeek audit completed with risk `low` and 0 findings
When audit details are projected
Then the audit status SHALL be `AUDIT_COMPLETED`
And risk rating SHALL be `low`
And material finding count SHALL be 0.

### Requirement: GitHub and PR State Presentation
The system SHALL project bound GitHub Issue number, Pull Request number, PR URL, PR state, candidate SHA binding, and merge status when present.

#### Scenario: Bound PR state
Given an external PR action completed with PR number 42 and URL `https://github.com/silverberdi/mini-me/pull/42`
When change detail is projected
Then GitHub status SHALL include Issue number, PR number 42, PR URL, and merge state.

### Requirement: Chronological Transition History
The system SHALL provide a chronological event timeline for a selected run or change based on persisted orchestration events.

#### Scenario: Run event history
Given a run with persisted stage transition and check events
When the run event timeline is queried
Then events SHALL be ordered chronologically
And each event SHALL include timestamp, event type, stage transition, and sanitized summary.

### Requirement: Secret Redaction and Diagnostic Sanitization
The system SHALL sanitize all diagnostics, summaries, error messages, and event payloads before returning them via the dashboard API or UI.

#### Scenario: Error message with embedded API key
Given an error message or command diagnostic containing a secret key
When projected through the dashboard service
Then the secret key SHALL be redacted.

### Requirement: Standalone Dashboard Web Interface and Static Asset Delivery
The system SHALL serve a responsive, self-contained web interface with dark/light theme support, accessible badges, and auto-refresh capabilities via FastAPI at `/` and `/dashboard`.

#### Scenario: Accessing the web interface
Given the mini me daemon is running
When an operator accesses `/` or `/dashboard`
Then the server SHALL return the HTML application
And static assets under `/static/` SHALL be delivered without external network dependencies.

### Requirement: Liquidated provider cost presentation
The Dashboard SHALL present cost data only from verifiable liquidated entries in the durable PostgreSQL budget ledger, never by deriving a price from run tokens or by substituting synthetic values. Each presented cost point SHALL retain its ledger timestamp, provider identity, model identity when available, and USD amount at the ledger's precision, SHALL be attributable separately at minimum to DeepSeek Direct and OpenRouter, and SHALL reflect newly committed settlements on the existing dashboard refresh path.

#### Scenario: Display settled DeepSeek and OpenRouter costs
- **WHEN** the durable ledger contains liquidated cost entries for DeepSeek Direct and OpenRouter, including provider, model, amount, and timestamps
- **THEN** the Dashboard displays the real USD amounts in separate provider series or groups
- **AND** each displayed amount retains its recorded provider, model when available, timestamp, and ledger-compatible precision

#### Scenario: Preserve model breakdown when recorded
- **WHEN** liquidated ledger entries for one provider contain distinct model identities
- **THEN** the Dashboard keeps those model identities as a visible breakdown
- **AND** it does not merge the entries into an unattributed provider total when the model data is available

#### Scenario: Include verified-provider costs with unidentified models
- **WHEN** a liquidated ledger entry has a verified provider identity but its model is null or not recognized
- **THEN** the Dashboard includes its amount in that provider's total
- **AND** the model breakdown shows the amount under `Modelo no identificado`
- **AND** it does not attribute the amount to a specific model or another provider

#### Scenario: Do not infer a cost from run tokens
- **WHEN** a Run exposes token counts but the durable ledger has no liquidated price for that usage
- **THEN** the Dashboard does not calculate or display a USD cost from those tokens
- **AND** the usage is not attributed to DeepSeek Direct, OpenRouter, or any model by default

#### Scenario: Explicit no-data state
- **WHEN** no verifiable liquidated cost exists for the Dashboard query
- **THEN** the Dashboard cost payload has the structure `{ "status": "no_data", "providers": [], "series": [] }`
- **AND** the cost visualization displays an explicit “sin datos” state
- **AND** it does not display `0`, `CLI`, an estimate, or a provider/model attribution

#### Scenario: Exclude unknown provider identities
- **WHEN** the durable ledger contains an otherwise liquidated entry whose provider identity is unknown to the existing provider catalog
- **THEN** the entry is excluded from the Dashboard cost payload and provider aggregation
- **AND** the Dashboard does not relabel it as DeepSeek Direct, OpenRouter, or another known identity

#### Scenario: Timestamp-backed time series
- **WHEN** the Dashboard renders a time series of liquidated costs
- **THEN** every point is backed by an observable ledger timestamp and a defined aggregation granularity
- **AND** entries without the required verifiable timestamp are not silently assigned to an invented time bucket

#### Scenario: End-to-end ledger-to-dashboard representation
- **WHEN** PostgreSQL contains registered liquidated usage for DeepSeek Direct and OpenRouter
- **THEN** a real end-to-end verification observes the ledger records, invokes the Dashboard read path, and demonstrates the corresponding provider/model costs in the rendered visualization

#### Scenario: Newly settled cost appears after the existing refresh boundary
- **WHEN** a verified settlement is committed after a Dashboard query and the existing reactive refresh path becomes eligible
- **THEN** the next Dashboard projection reads the committed ledger entry and reports `status="available"` with its provider/model series
- **AND** the change does not alter the existing refresh TTL or introduce a second cost authority

### Requirement: Compact Active Change summary on Dashboard

The Dashboard SHALL render one compact card for each project whose authoritative project payload reports `status=ACTIVE`, using that project's own `active_run` identity when present. It SHALL NOT select a single global Run, infer activity from dates, or use the first Run from another project. The default “Trabajo activo” tab SHALL show the project grid. Each card SHALL show the project name, measured general progress only when evidence exists (including a real 0% with a bar), one Change/issue row with the actual stage at the right, and one issue-progress/status row. A project without an active Run SHALL show “Sin ejecución en curso”; a project without progress evidence SHALL show a dash and no empty progress bar. `WAITING_CAPACITY` SHALL be a technical wait and SHALL NOT be labeled “En curso” or human attention. An unresolved human intervention gate SHALL render exactly one “Requiere atención” link to that card’s own project and Run in Trabajo Actual. Dashboard SHALL not render a global human-attention banner. The “Telemetría y cuota” tab SHALL preserve the existing telemetry, charts, metrics, filters, and quota controls without changing their calculations.

#### Scenario: Render independent cards for active projects

- **GIVEN** four active projects and two active Runs belonging to two different projects
- **WHEN** the Dashboard loads the authoritative project and Run projections
- **THEN** it renders four cards in project order
- **AND** each Run appears only in its owning project card
- **AND** the inactive project is absent

#### Scenario: Responsive card grid

- **WHEN** the operator views the Dashboard at wide desktop, intermediate, and mobile widths
- **THEN** the cards use at most 3, 2, and 1 columns respectively
- **AND** additional projects continue on later rows without horizontal page overflow

#### Scenario: Distinguish human attention from technical waiting

- **GIVEN** one project has an authoritative unresolved `HUMAN_REQUIRED` gate and another is waiting for capacity
- **WHEN** the cards render
        - **THEN** only the first card shows a “Requiere atención” link to its own Run
- **AND** the waiting project shows its stage/status without an attention indicator

#### Scenario: No active Run or progress evidence

- **GIVEN** an active project has no authoritative `active_run`, or its progress source has no measured total
- **WHEN** the Dashboard renders that card
        - **THEN** it shows “Sin ejecución en curso” or a dash respectively
- **AND** it does not display a zero or guessed percentage

#### Scenario: Independent reconnection refresh

- **WHEN** a realtime refresh updates one project’s Run or gate
- **THEN** only that project card changes its own identity and state
- **AND** cards for other projects retain their own Run and evidence.

#### Scenario: Active Change is visible without a human gate

- **WHEN** an active project has an active Run and no human gate is present
- **THEN** its card displays the project name, Change name, current stage, execution status, and measured issue progress
- **AND** it does not display a human-attention indicator.

#### Scenario: Linked Request is available

- **WHEN** a project Run refers to a Request present in that project's loaded Requests
- **THEN** its card displays that Request number alongside the actual stage
- **AND** it does not use a Request from another project.

#### Scenario: Request details are unavailable

- **WHEN** a project Run has no linked Request or its Request is not present in the loaded data
- **THEN** its card still displays the available project, Change, stage, and status information
- **AND** it does not fabricate a Request number or title.

#### Scenario: No active Run

- **WHEN** an active project has no authoritative active Run
- **THEN** its card displays “Sin ejecución en curso”
- **AND** it does not borrow a Run from another project.

#### Scenario: Unknown stage

- **WHEN** a project Run reports a stage with no known presentation metadata
- **THEN** its card displays the reported stage and execution status
- **AND** it does not display a guessed stage progress value.

#### Scenario: Responsive Dashboard presentation

- **WHEN** the operator views the Dashboard on mobile, intermediate, or wide desktop
- **THEN** the project names, stages, statuses, and progress bars remain legible without horizontal page overflow.

#### Scenario: Existing work views remain authoritative

- **WHEN** the Dashboard cards are rendered
- **THEN** they consume the existing project, Run, Request, and progress projections
- **AND** they do not change the behavior of Trabajo, Trabajo Actual, or Backlog.

### Requirement: Dashboard renders temporal telemetry without weakening existing authorities
The Dashboard SHALL include the temporal multi-series telemetry projection and interactive controls defined by `temporal-multiseries-telemetry` while retaining the existing dashboard overview, verified liquidated-cost authority, secret sanitization, responsive delivery, and compact active-Run summary. The Dashboard SHALL NOT derive cost from tokens, create a second cost authority, or turn absent telemetry into normal-looking zero values.

#### Scenario: Existing dashboard and temporal telemetry coexist
- **WHEN** the operator loads the Dashboard with registered projects, an active Run, and historical telemetry
- **THEN** the Dashboard renders the temporal telemetry controls and series
- **AND** retains the compact active-Run summary and its direct Trabajo Actual link
- **AND** the telemetry projection uses the existing authenticated Dashboard read path and sanitized payloads

#### Scenario: Missing verified cost remains no-data
- **WHEN** the selected cost window has token usage but no verifiable liquidated ledger settlement
- **THEN** the temporal cost dimension renders an explicit no-data state
- **AND** it does not display a token-derived USD value, zero-as-substitute, or provider attribution

### Requirement: Watchdog context in Trabajo Actual
The existing `Diagnóstico & Supervisión` card SHALL show only server-confirmed activity timing and pulse state for the selected active run, a chronological timeline of that run's persisted Watchdog interventions, and a link to `/mejora-continua`. An authorized operator MAY request an immediate diagnosis through the existing Watchdog authority; the UI SHALL show accepted/running/completed/error states from API responses and SHALL NOT claim that a diagnosis or recovery succeeded before its result is persisted.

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

### Requirement: Effective model and invocation cost by stage
For each observable stage invocation, the system SHALL present the effective model and billing-provider identity when available, and SHALL present confirmed invocation-attributable cost or an explicit reason it is unavailable. It SHALL distinguish missing evidence from zero cost and SHALL NOT use an aggregate balance as invocation cost.

#### Scenario: Confirmed cost is available
- **GIVEN** a stage has observed effective model and verified invocation cost
- **WHEN** the operator views its run details or cost chart
- **THEN** the model and confirmed cost are shown with their stage attribution

#### Scenario: Cost evidence is unavailable
- **GIVEN** a stage has no verifiable invocation-attributable cost
- **WHEN** the operator views its run details or cost chart
- **THEN** the model is shown when known and the missing-cost reason is explicit, without displaying an inferred amount

### Requirement: Reconcilable settled cost stacked view with Chart.js
The Dashboard SHALL render settled ledger cost in USD using a shared Chart.js 4 component with stacked period bars, selectable breakdown by project OR effective provider/model (never both summed together), range total, and per-run/stage/retry detail. Charges from failed or cancelled runs SHALL be included, and unattributed charges SHALL appear under «Sin atribuir» without being confused with zero or missing data. Unmigrated views SHALL remain unchanged.

#### Scenario: Reconcile spend without duplicating charges
- **GIVEN** a ledger containing two projects, two effective models, a billed retry, a failed run with a charge, an explicit zero entry, and a charge without an attributable stage
- **WHEN** the operator filters the period and compares the stacked bars with the detail view
- **THEN** the range total, selected breakdown, and detail sum equal the unique settled ledger charges in scope
- **AND** unattributed amounts remain visible under «Sin atribuir» without being confused with zero or missing data

#### Scenario: Inspect without flicker on refresh
- **GIVEN** the Dashboard cost panel is rendered with controlled test data and a selected data point
- **WHEN** the operator inspects via pointer, touch, or keyboard and a background data refresh occurs
- **THEN** the Chart.js instance updates in place without flickering or losing the active selection while that point remains present
- **AND** an accessible textual alternative remains available and unmigrated Time and Quality views stay unchanged

### Requirement: Autonomy dimension renders with Chart.js preserving exact parity
The Dashboard SHALL render the `Calidad / Autonomía` dimension using the shared Chart.js 4 base directly on Angular 18.2 without wrappers, preserving exact percentage values (0–100%), global and per-project series, partial-coverage notices, series isolation/restore controls, and the autonomy outcome summary. Missing periods SHALL remain unplotted (`null`) rather than zero or verdicts, and Time and Cost views SHALL remain unchanged.

#### Scenario: Parity with autonomous recovery, recorded intervention, and missing period
- **GIVEN** the same controlled telemetry dataset containing autonomous recovery, a recorded intervention, and a period without evidence
- **WHEN** the Dashboard switches to `Calidad / Autonomía` rendered with Chart.js 4
- **THEN** the exact same percentages, global/project series, partial-coverage warning, and autonomy outcome summary appear
- **AND** missing periods are neither converted to zero nor reinterpreted as verdicts

#### Scenario: Selected point stays stable without flicker on refresh
- **GIVEN** the `Calidad / Autonomía` Chart.js view is displayed with a selected data point
- **WHEN** the operator inspects via pointer, touch, or keyboard and the view refreshes while that point remains present
- **THEN** the Chart.js instance updates in place without flickering or losing the selected point detail
- **AND** an accessible textual alternative remains available

### Requirement: Time dimension renders with Chart.js preserving exact parity
The Dashboard SHALL render `Tiempos de Entrega` (`time`) using the shared Chart.js 4 line component on Angular 18.2 without wrappers, preserving effective work, total elapsed time, and observed wait (`min`), filters, measure definitions, and partial-coverage notices. Missing periods SHALL remain `null` rather than zero or wait time, with no added percentiles or new aggregations, and Autonomy and Cost views SHALL remain unchanged.

#### Scenario: Parity with measured intervals and missing periods
- **GIVEN** the same controlled telemetry dataset with measured intervals and periods without evidence
- **WHEN** the Dashboard switches to `Tiempos de Entrega` rendered with Chart.js 4
- **THEN** the exact same values, series, periods, units (`min`), and coverage notices appear
- **AND** missing periods are neither converted to zero nor fabricated as wait time

#### Scenario: Selected time point stays stable without flicker on refresh
- **GIVEN** the `Tiempos de Entrega` Chart.js view is displayed with a selected data point
- **WHEN** the operator inspects via pointer, touch, or keyboard and the view refreshes while that point remains present
- **THEN** the Chart.js instance updates in place without flickering or losing the selected point detail
- **AND** an accessible textual alternative remains available

### Requirement: Request-scoped batch reads for Dashboard overview without cross-request cache
The Dashboard overview read path SHALL preload or reuse project, run, job, reservation, ledger, stage-event, and Watchdog-action reads within a single request scope instead of issuing repeated per-project or per-run queries in loops. It SHALL NOT cache projection state across separate requests, and SHALL produce identical `cost`, `settled_cost`, and `temporal_telemetry` outputs.

#### Scenario: Dashboard overview produces identical outputs without N+1 queries
- **GIVEN** an instrumented unit of work with multiple projects, runs, stage events, Watchdog actions, and `budget_ledger` entries
- **WHEN** the Dashboard overview is projected for all dimensions and `settled_cost`
- **THEN** `cost`, `settled_cost`, and `temporal_telemetry` (`autonomy`, `time`, `cost`) match the exact baseline output
- **AND** no per-run `list_by_run` or repeated per-run `list_by_project` loop queries occur

#### Scenario: Subsequent request observes newly committed data without stale cache
- **GIVEN** a first Dashboard overview request has completed
- **WHEN** a new run or `budget_ledger` entry is committed before a second Dashboard overview request
- **THEN** the second request reads fresh authoritative state and reflects the newly committed data immediately

### Requirement: Configuration comparison scatter projection
The system SHALL expose a read-only scatter projection joining each Run by ID to observed total duration (X), unique settled `budget_ledger` USD cost (Y), effective configuration (executor, provider, model), and `VERIFY` verdict (`approved_first_pass`, `approved_after_rework`, `rejected`, `no_verdict`). Runs with multiple distinct models SHALL be grouped as `Configuración mixta`, and runs lacking reliable cost or duration SHALL appear in an unplotted summary rather than at `(0, 0)`.

#### Scenario: Plot comparable runs and isolate mixed configuration
- **GIVEN** two comparable runs using distinct single-model configurations and one multi-model run in the same cohort
- **WHEN** the operator queries the configuration comparison projection
- **THEN** each plottable run appears as one point with observed duration and unique settled USD cost including billed retries without double counting
- **AND** the multi-model run is grouped under `Configuración mixta` without false attribution to a single model

#### Scenario: Preserve failed charges, zero settlements, and non-approved verdicts
- **GIVEN** a cheap run with `no_verdict`, a failed run with settled charges, and a run with no `budget_ledger` settlement
- **WHEN** the operator filters the comparison projection
- **THEN** the `no_verdict` run is not classified as approved or quality-failed, and the failed run remains visible with its settled cost
- **AND** the unsettled run is placed in the unplotted summary instead of inventing USD `0`

#### Scenario: Distinguish Verification rework from technical retries
- **WHEN** a run experiences technical process retries on `VERIFY` without a prior `VERIFY` rejection before approving
- **THEN** its Verification verdict is `approved_first_pass` rather than `approved_after_rework`
- **AND** merge status, PR state, or autonomy score are not used to derive the verdict

### Requirement: Explicit work cohort comparison and filtering
The system SHALL support filtering the comparison projection by period, project, effective configuration, and explicit work cohort, reporting `n` and coverage per configuration group. Configuration ranking or superiority claims SHALL be omitted unless a single explicit comparable cohort is selected and contains at least two distinct configurations.

#### Scenario: Explore runs without a common cohort
- **GIVEN** runs without a shared explicit benchmark scenario or verified equivalent work classification
- **WHEN** the operator opens the comparison view without selecting a common cohort
- **THEN** all matching plottable runs remain inspectable in the scatter plot and table
- **AND** no configuration ranking or superiority claim is displayed

#### Scenario: Compare configurations within an explicit cohort
- **GIVEN** runs tagged with the same explicit cohort across two or more effective configurations
- **WHEN** the operator filters by that cohort
- **THEN** the projection displays `n` and coverage for each configuration group within that cohort

### Requirement: Independent configuration comparison scatter view
The Dashboard SHALL render the configuration comparison scatter view independently of the three existing effectiveness charts (`Calidad / Autonomía`, `Tiempos de Entrega`, `Costo liquidado`), encoding Verification verdicts with distinct colors and point shapes and providing an accessible table with run ID, effective configuration, duration, cost, verdict, and evidence link.

#### Scenario: Render scatter chart and accessible table without altering existing charts
- **WHEN** the operator opens the Dashboard and inspects the configuration comparison view
- **THEN** the three existing effectiveness charts remain unchanged in behavior and authority
- **AND** the scatter view renders distinct colors and shapes per Verification verdict alongside an accessible table and unplotted summary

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
