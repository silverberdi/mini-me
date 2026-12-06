## ADDED Requirements

### Requirement: Mobile operators can open and use the global navigation drawer
The authenticated PWA SHALL provide a mobile navigation control below 640px that opens a drawer containing the same eight destinations as the existing desktop sidebar: Dashboard, Backlog, Trabajo, Trabajo Actual, Mejora Continua, Proyectos, Administración and Conexiones MCP. The drawer SHALL use the existing routes and SHALL NOT change which destinations are primary. The control SHALL expose an accessible Spanish label and an `aria-expanded` value that reflects the drawer state. Selecting a destination, activating the outside backdrop, or pressing Escape SHALL close the drawer. At 640px and above, the desktop sidebar SHALL remain available and the mobile control SHALL NOT be shown. The mobile shell SHALL remain usable without horizontal overflow.

#### Scenario: Open the navigation drawer on mobile
- **GIVEN** an authenticated operator is using a viewport narrower than 640px
- **WHEN** the operator activates the mobile navigation control
- **THEN** the drawer displays all eight existing sidebar destinations with their current labels and routes
- **AND** the control exposes `aria-expanded="true"` and an accessible Spanish label
- **AND** Dashboard and Proyectos retain their existing primary-destination status.

#### Scenario: Selecting a destination navigates and closes the drawer
- **GIVEN** the mobile navigation drawer is open
- **WHEN** the operator selects any destination
- **THEN** the browser navigates to that destination's existing route
- **AND** the drawer closes and `aria-expanded` becomes `false`.

#### Scenario: Escape closes the mobile navigation drawer
- **GIVEN** the mobile navigation drawer is open
- **WHEN** the operator presses Escape
- **THEN** the drawer closes and the control exposes `aria-expanded="false"`.

#### Scenario: Outside activation closes the mobile navigation drawer
- **GIVEN** the mobile navigation drawer is open
- **WHEN** the operator activates the backdrop outside the drawer
- **THEN** the drawer closes and the control exposes `aria-expanded="false"`.

#### Scenario: Desktop navigation remains unchanged
- **GIVEN** the authenticated application is displayed at a viewport at least 640px wide
- **WHEN** the application shell is rendered
- **THEN** the existing desktop sidebar remains visible
- **AND** the mobile navigation control is not visible.

#### Scenario: Mobile navigation does not create horizontal overflow
- **GIVEN** the authenticated application is displayed at 360px or 390px wide
- **WHEN** the drawer is closed or open
- **THEN** the page remains operable without horizontal overflow or clipped navigation labels.
