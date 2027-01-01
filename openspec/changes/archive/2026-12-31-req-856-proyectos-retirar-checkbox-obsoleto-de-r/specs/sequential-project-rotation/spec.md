# Spec Delta

## MODIFIED Requirements

### Requirement: Non-interruptive pause and global mode
The system SHALL preserve the legitimate system-level safety pause and each project's effective pause independently. It SHALL NOT expose or use a global rotation mode to authorize, pause, resume, cancel, or admit projects; legacy `rotation_enabled` values SHALL remain historical data and SHALL NOT be reinterpreted automatically.

#### Scenario: Pause requested during an effective run
- **GIVEN** a project has an effective run in flight
- **WHEN** the operator requests a pause
- **THEN** the run continues to normal closure
- **AND** the pause becomes effective before any subsequent admission for that project

#### Scenario: Global OFF preserves the effective executor
> [REMOVED] This legacy global-rotation scenario is retired; no global rotation control exists.
- **GIVEN** rotation is ON and A is executing while B and C participate
- **WHEN** the operator confirms OFF
- **THEN** A continues without cancellation
- **AND** B and C are effectively paused without changing onboarding or run progress
- **AND** no other project is admitted after confirmation

#### Scenario: Global ON does not restore mode-created pauses
> [REMOVED] This legacy global-rotation scenario is retired; no global rotation control exists.
- **GIVEN** B and C were paused by global OFF
- **WHEN** the operator confirms ON
- **THEN** B and C remain paused until explicitly reactivated
- **AND** no duplicate run is created

#### Scenario: Individual pause does not affect another project
- **GIVEN** A and B are authorized and active, with any legacy `rotation_enabled` values persisted
- **WHEN** the operator pauses A through its project-level control
- **THEN** only A's effective pause and authorization state change
- **AND** B remains authorized and active

#### Scenario: Legitimate global safety pause remains effective
- **GIVEN** the system-level safety pause is active
- **WHEN** the operator opens or refreshes Proyectos
- **THEN** the system-level paused indicator remains visible
- **AND** no removed rotation selector or endpoint is required to preserve that pause

### Requirement: Honest project and modal controls
The Proyectos view SHALL render projects in a themed AG Grid paginated at 10 rows with column filters, showing operational state and one unified `Activo` checkbox per row. It SHALL omit the obsolete global rotation switch while retaining the existing accessible detail modal and honest failed-mutation behavior.

#### Scenario: Project cards expose authorization and operation state
- **WHEN** the Proyectos AG Grid renders
- **THEN** rows display project identity, repository, branch, operational state (`ACTIVE`/`PAUSED`, `En ejecución`, `Pausa pendiente`, `Pausado`), and the unified `Activo` checkbox without a separate "Autorizar participación" button.

#### Scenario: Detail opens as an accessible modal
- **WHEN** the operator selects a project row outside the `Activo` checkbox
- **THEN** the existing detail opens in a modal with project title, close action, keyboard focus, and internal scroll
- **AND** closing preserves filters, list scroll, and list focus without a full page reload

#### Scenario: Rejected switch mutation is honest
- **WHEN** the backend rejects a project `Activo` mutation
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
- **THEN** the system updates administrative status and individual execution authorization on the backend without opening the detail modal
- **AND** retains the server-confirmed state with an error message if the backend fails.

#### Scenario: Abrir gestión detallada desde la fila
- **GIVEN** a project row in the Proyectos grid
- **WHEN** the operator clicks the row
- **THEN** the detailed management modal opens with existing actions and validations.

#### Scenario: Obsolete global selector is absent
- **GIVEN** an authenticated operator opens Proyectos Administrados
- **WHEN** the header renders
- **THEN** no checkbox or literal `Rotación automática` exists
- **AND** the interface does not invoke `/api/v1/system/rotation`

## ADDED Requirements

### Requirement: Legacy rotation control has no operational effect
The system SHALL retire the global rotation mutation route and SHALL reject requests to it without changing project authorization, pause, run, or historical configuration data.

#### Scenario: Retired endpoint cannot change configuration
- **GIVEN** A and B have persisted authorization, pause, and legacy rotation values
- **WHEN** a caller invokes `POST /api/v1/system/rotation`
- **THEN** the request is rejected as an unavailable route
- **AND** A, B, their pauses, and their active runs remain unchanged

#### Scenario: Legacy flag does not govern parallel admission
- **GIVEN** A and B are authorized and active with different legacy `rotation_enabled` values
- **WHEN** the scheduler evaluates admission with shared capacity for both
- **THEN** both projects remain eligible independently under `is_executor`, FIFO, pause, and capacity rules
- **AND** no project is reauthorized, paused, canceled, or duplicated because of the legacy values
