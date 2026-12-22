## MODIFIED Requirements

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
