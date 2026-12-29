# sequential-project-rotation Specification

## Purpose

Coordina la admisión autónoma de varios proyectos autorizados mediante una rueda Round Robin durable, pausas no interruptivas y un modo global explícito que conserva la seguridad del ciclo existente.

## Requirements

### Requirement: Circular admission across authorized projects
En modo paralelo, el scheduler SHALL considerar todos los proyectos utilizables, preparados, no pausados y autorizados con `execution_policy.is_executor=true`, ordenados por `project_id`, sin usar Round Robin para limitar el barrido a uno. Cada proyecto conserva FIFO remoto, un Run efectivo máximo y la autoridad durable de #753/#785. Cuotas y respaldo secuencial quedan fuera de este cambio.

#### Scenario: Three projects rotate one issue at a time
- **GIVEN** A, B y C están autorizados y cada uno tiene dos issues elegibles
- **WHEN** el scheduler evalúa el modo paralelo
- **THEN** cada proyecto conserva su primer issue delante del segundo

#### Scenario: Paused or blocked project is skipped without reordering its FIFO
- **GIVEN** B está pausado y A/C están autorizados
- **WHEN** el scheduler construye el barrido
- **THEN** no admite B y no altera su FIFO

#### Scenario: Two authorized projects admit their oldest issue
- **GIVEN** A y B están activos, preparados y autorizados, cada uno tiene dos issues abiertos ordenados por creación, y C no está autorizado
- **WHEN** el scheduler real ejecuta un barrido con capacidad para dos
- **THEN** persiste exactamente un Run `ADMITTED` para A1 y uno para B1
- **AND** A2, B2 y los issues de C permanecen pendientes
- **AND** ningún proyecto activo cambia por una rotación de turnos

#### Scenario: An active project does not block another authorized project
- **GIVEN** A1 tiene un Run activo o no puede continuar y B1 es el issue FIFO elegible de otro proyecto autorizado
- **WHEN** el scheduler repite la reconciliación
- **THEN** no admite A2 ni abandona A1
- **AND** puede admitir B1 sin esperar a A ni impedir el progreso de B

#### Scenario: Unauthorized projects are excluded
- **GIVEN** C está activo y preparado pero `execution_policy.is_executor=false`
- **WHEN** el scheduler construye los proyectos del barrido
- **THEN** C no se entrega al worker, no consulta su backlog para admisión y no crea un Run

#### Scenario: Repeated sweep is idempotent
- **GIVEN** A1 y B1 ya fueron admitidos por el primer barrido
- **WHEN** se repite el barrido o se recrea el consumidor
- **THEN** la autoridad durable adopta esos Runs existentes
- **AND** no crea Runs ADMITTED ni entregas duplicadas para A1 o B1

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
