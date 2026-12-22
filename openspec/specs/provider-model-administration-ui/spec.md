# provider-model-administration-ui Specification

## Purpose

Give operators one Angular administration view for observing provider harnesses and models and configuring role assignments for a selected project through the existing project APIs.

## Requirements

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

### Requirement: Global Watchdog settings in provider administration
The existing provider/model administration view SHALL expose the persisted global Watchdog provider/model, inactivity threshold, and operating mode from the Watchdog configuration API. The Watchdog model selector SHALL be transversal and independent of the focused project. Its choices SHALL be the union of (a) models enabled and available in the administration provider/model registry and (b) Codex and Antigravity models currently exposed as selectable stage models by the global agent catalog. The API SHALL accept and validate selections against those same sources and SHALL NOT accept an arbitrary model merely because its provider name is Codex or Antigravity.

#### Scenario: Load and save Watchdog settings
- **WHEN** an authorized operator opens provider administration and saves valid Watchdog settings
- **THEN** the view displays the server-confirmed provider/model, threshold, and mode
- **AND** refresh preserves the persisted values

#### Scenario: Show the transversal stage-capable model choices
- **WHEN** the operator opens the global Watchdog selector, regardless of the currently focused project
- **THEN** it includes enabled and available models from the administration registry
- **AND** it includes the Codex and Antigravity models currently exposed by the global agent catalog for stage assignment
- **AND** it does not depend on a particular project's profiles or include models absent from both sources

#### Scenario: Save a stage-capable Codex or Antigravity model
- **WHEN** the operator selects a Codex or Antigravity model exposed by the global agent catalog
- **THEN** the API validates the exact provider, harness, and canonical model identity against that catalog and persists the selection
- **AND** the selection remains global and is shown after refresh

#### Scenario: Save is rejected
- **WHEN** the API rejects an unavailable model or invalid threshold
- **THEN** the view retains the last server-confirmed settings and displays the returned error
- **AND** it does not claim the rejected settings were saved
