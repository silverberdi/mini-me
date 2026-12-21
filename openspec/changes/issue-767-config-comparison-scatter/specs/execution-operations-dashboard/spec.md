## ADDED Requirements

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
