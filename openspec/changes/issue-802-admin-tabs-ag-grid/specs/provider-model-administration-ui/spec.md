## MODIFIED Requirements

### Requirement: Provider and model administration view
The Angular application SHALL expose an administration view organized into two tabs: "Modelos" (default) and "Watchdog & Notificaciones". "Modelos" SHALL render the provider-model catalog in a themed AG Grid paginated at 10 rows per page with column filters and persisted operator enablement toggles, omitting the separate installed-harnesses card block. "Watchdog & Notificaciones" SHALL group uniform global Watchdog controls and Push notification preferences without simulating persisted state.

#### Scenario: Show harness diagnostics and model state
- **WHEN** the operator opens the administration view and the catalog is available
- **THEN** the "Modelos" tab displays catalog models in AG Grid with provider, harness, discovery status, optional diagnostic summary, and operator-enabled state clearly distinguished without rendering a separate installed-harnesses card block.

#### Scenario: Persist a model toggle
- **WHEN** the operator toggles a model and the enablement operation succeeds
- **THEN** the view reflects the returned persisted enabled state and version

#### Scenario: Keep model state after toggle failure
- **WHEN** the enablement operation fails or returns a version conflict
- **THEN** the view retains the last server-confirmed state and shows the failure without reporting success

#### Scenario: Mostrar catálogo de modelos en AG Grid dentro de la primera pestaña
- **GIVEN** the operator navigates to Administración
- **WHEN** the view renders
- **THEN** the "Modelos" tab is active by default showing the catalog in AG Grid paginated at 10 rows
- **AND** allows filtering and enabling or disabling models with the mini me visual theme
- **AND** does not display the "Harnesses instalados" section.

#### Scenario: Configurar Watchdog y Notificaciones en la segunda pestaña
- **GIVEN** the operator is on Administración
- **WHEN** the operator selects the "Watchdog & Notificaciones" tab
- **THEN** uniform Watchdog / SRE global controls and Push notification preferences are displayed
- **AND** Watchdog and Notification changes preserve their existing persistence.
