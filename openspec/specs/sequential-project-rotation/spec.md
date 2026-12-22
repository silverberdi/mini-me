# sequential-project-rotation Specification

## Purpose

Coordina la admisión autónoma de varios proyectos autorizados mediante una rueda Round Robin durable, pausas no interruptivas y un modo global explícito que conserva la seguridad del ciclo existente.

## Requirements

### Requirement: Circular admission across authorized projects
The scheduler SHALL consider only projects that are administratively usable, prepared, globally permitted, not effectively paused, locally unblocked, and authorized with `execution_policy.is_executor=true`. It SHALL order those projects circularly by `project_id`, admit at most one eligible GitHub issue per turn, and preserve each project's FIFO by GitHub creation time with stable ID tie-break. It SHALL never admit a later issue from a project while its earlier eligible issue is blocked.

#### Scenario: Three projects rotate one issue at a time
- **GIVEN** projects A, B, and C are authorized and each has two eligible GitHub issues
- **WHEN** six runs complete through the normal lifecycle
- **THEN** the admission order is A1, B1, C1, A2, B2, C2
- **AND** no two effective runs overlap

#### Scenario: Paused or blocked project is skipped without reordering its FIFO
- **GIVEN** B is paused or its oldest issue is locally blocked
- **WHEN** the scheduler reaches B's turn
- **THEN** it admits no B issue and may continue to the next eligible project
- **AND** B's issue order and state remain unchanged

### Requirement: Durable turn continuation without a rotation queue
After restart or completion, the scheduler SHALL reconcile an interrupted run through the existing coordinator and exclusion authority before fresh admission. When no active run exists, it SHALL obtain the latest project using `SELECT project_id FROM orchestration_runs ORDER BY created_at DESC LIMIT 1` and choose the next authorized project in the circular order. It SHALL use no new rotation table, cursor, column, entity, or parallel scheduler.

#### Scenario: Restart resumes after the last durable project
- **GIVEN** the latest completed or interrupted run belongs to A and no run is active
- **WHEN** the service recovers and admits work
- **THEN** it starts with the next eligible authorized project after A
- **AND** a recoverable interrupted run is reconciled before any new admission

#### Scenario: No project can progress
- **GIVEN** every candidate is paused, empty, blocked, or capacity-ineligible
- **WHEN** one complete rotation has been evaluated
- **THEN** the scheduler calls `wakeup.wait(poll_interval)` and re-evaluates later
- **AND** it does not busy-loop or stop the service

### Requirement: Non-interruptive pause and global mode
The system SHALL persist the global rotation mode in the existing operational configuration with OFF as the installation default. Turning a project pause on during an effective run SHALL defer its effect until normal closure; reactivation before closure SHALL cancel only that pending pause. Turning global rotation OFF SHALL keep an effective run running, leave an explicit existing pause intact, and effectively pause other participants without canceling work or onboarding state. Turning it ON SHALL not automatically undo those pauses.

#### Scenario: Pause requested during an effective run
- **GIVEN** a project has an effective run in flight
- **WHEN** the operator requests a pause
- **THEN** the run continues to normal closure
- **AND** the pause becomes effective before any subsequent admission for that project

#### Scenario: Global OFF preserves the effective executor
- **GIVEN** rotation is ON and A is executing while B and C participate
- **WHEN** the operator confirms OFF
- **THEN** A continues without cancellation
- **AND** B and C are effectively paused without changing onboarding or run progress
- **AND** no other project is admitted after confirmation

#### Scenario: Global ON does not restore mode-created pauses
- **GIVEN** B and C were paused by global OFF
- **WHEN** the operator confirms ON
- **THEN** B and C remain paused until explicitly reactivated
- **AND** no duplicate run is created

### Requirement: Honest project and modal controls
The Proyectos view SHALL render projects in a themed AG Grid paginated at 10 rows with column filters, showing operational state and one unified `Activo` checkbox per row (resuming + enabling participation when checked, pausing + disabling when unchecked) alongside the header global rotation switch. Clicking a row SHALL open the existing accessible detail modal while failed mutations SHALL retain the last confirmed backend state and display an error.

#### Scenario: Project cards expose authorization and operation state
- **WHEN** the Proyectos AG Grid renders
- **THEN** rows display project identity, repository, branch, operational state (`ACTIVE`/`PAUSED`, `En ejecución`, `Pausa pendiente`, `Pausado`), and the unified `Activo` checkbox without a separate "Autorizar participación" button.

#### Scenario: Detail opens as an accessible modal
- **WHEN** the operator selects a project row outside the `Activo` checkbox
- **THEN** the existing detail opens in a modal with project title, close action, keyboard focus, and internal scroll
- **AND** closing preserves filters, list scroll, and list focus without a full page reload

#### Scenario: Rejected switch mutation is honest
- **WHEN** the backend rejects a global-mode or project `Activo` mutation
- **THEN** the UI renders the last confirmed value and a visible error
- **AND** it does not report the requested value as persisted

#### Scenario: Mostrar proyectos en AG Grid paginado a 10 registros
- **GIVEN** multiple registered projects exist
- **WHEN** the operator navigates to Proyectos
- **THEN** a themed AG Grid renders paginated at 10 projects per page with column filters
- **AND** omits individual project cards and the "Autorizar participación" button.

#### Scenario: Activar o desactivar un proyecto directamente desde el grid
- **GIVEN** a project visible in the Proyectos grid
- **WHEN** the operator checks or unchecks its `Activo` checkbox
- **THEN** the system updates administrative status and rotation participation on the backend without opening the detail modal
- **AND** retains the server-confirmed state with an error message if the backend fails.

#### Scenario: Abrir gestión detallada desde la fila
- **GIVEN** a project row in the Proyectos grid
- **WHEN** the operator clicks the row
- **THEN** the detailed management modal opens with existing actions and validations.
