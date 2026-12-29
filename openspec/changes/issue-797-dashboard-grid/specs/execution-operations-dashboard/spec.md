## MODIFIED Requirements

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
