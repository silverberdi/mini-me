# Spec Delta

## ADDED Requirements

### Requirement: Operator-triggered catalog refresh in the authenticated PWA
The authenticated administration UI SHALL expose a deliberate catalog-refresh action that invokes exactly one existing `POST /api/v1/admin/providers/refresh` request per activation, displays real server outcomes, and SHALL NOT alter operator enablement or project configuration.

#### Scenario: Refresh from the Models tab
- **GIVEN** an authenticated operator is on Administración / Modelos y Proveedores, tab Modelos
- **WHEN** the operator activates the accessible «Refrescar catálogo» action beside «Catálogo de Modelos»
- **THEN** the UI sends exactly one authenticated `POST /api/v1/admin/providers/refresh`, disables the action while it is pending, displays progress, and updates the AG Grid from the authorized catalog returned or reloaded after discovery

#### Scenario: Successful or partial discovery result
- **GIVEN** the refresh endpoint returns a successful response containing provider discovery statuses
- **WHEN** the refresh request completes
- **THEN** the UI reports an understandable result using the statuses actually returned by the server, preserves filters, pagination, and existing toggles, and does not enable models or change project profiles on its own

#### Scenario: Refresh failure or expired session
- **GIVEN** the refresh endpoint returns an HTTP error, an expired-session response, or one or more unavailable providers
- **WHEN** the refresh request completes
- **THEN** the UI explicitly reports failure or partial availability without fabricating success or exposing secrets, preserves the previous catalog where appropriate, re-enables the action so the operator can retry, and creates no run

#### Scenario: Repeated activation is guarded
- **GIVEN** a catalog refresh request is pending
- **WHEN** the operator clicks the refresh action again
- **THEN** the UI does not send a second refresh request and keeps the action disabled until the first request settles

#### Scenario: Other administration behavior is unaffected
- **GIVEN** the catalog contains enabled and disabled models and saved project profiles
- **WHEN** the operator performs a catalog refresh
- **THEN** only discovery evidence is refreshed through the supported endpoint, no periodic refresh or connection test is started, no model inference is invoked, and existing AG Grid filters, pagination, toggles, enablement policy, and project state remain usable and unchanged
