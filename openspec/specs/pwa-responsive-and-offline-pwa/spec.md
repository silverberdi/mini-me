# pwa-responsive-and-offline-pwa Specification

## Purpose
TBD - created by archiving change 017-pwa-control-center. Update Purpose after archive.

## Requirements

### Requirement: Multi-Breakpoint Responsive Layout
The system SHALL offer the same five independent Spanish views on desktop, tablet and mobile with light/dark themes, keyboard and screen-reader access, visible focus, adequate contrast, touch targets and zoom/reflow. Desktop SHALL be a readable control center with proportionate scrolling regions; tablet SHALL support master/detail; mobile SHALL navigate focused views/details without horizontal content loss. Only two primary destinations SHALL remain across devices; missing backend authority SHALL remain disabled everywhere. A future Angular + TypeScript + Tailwind frontend SHALL preserve this responsive and accessible behavior before the legacy frontend can be retired. Within the «Trabajo actual» view, the current-work card SHALL place the «Volver a Trabajo» action below its supervision description, keep that action label on one line, and use the former primary visual space for a decorative illustration selected by the selected run's current stage. The card SHALL preserve its current textual stage/status communication, navigation behavior and supported viewport operation, and its redesigned total height SHALL NOT exceed the current card height for the same viewport width and content.

#### Scenario: View PWA on ultrawide desktop
- **WHEN** the application loads in a 2560px-wide viewport
- **THEN** the selected view uses the available width for readable content and contextual detail without horizontal overflow or excessive blank regions, preserving two primary destinations rather than restoring the retired Queue/Pipeline/Inspector composition.

#### Scenario: View PWA on mobile device
- **WHEN** the application loads in a 390px-wide viewport
- **THEN** it presents a focused single-column view with touch-friendly navigation, access to all five routes through two primary destinations and contextual links, and navigated detail without horizontal content loss.

#### Scenario: Desktop control center
- **WHEN** the operator uses 1440×900 or 1920×1080
- **THEN** only the selected view occupies the main area, readable gauges and contextual detail use available space without five stacked screens or large reserved empty panels.

#### Scenario: Tablet and mobile parity
- **WHEN** the operator uses tablet 1024×768 or 768×1024, or mobile 390×844 or 360×800
- **THEN** all five routes remain reachable, Proyectos uses master/detail on tablet and navigated detail on mobile, and authorized human attention is usable by touch.

#### Scenario: Accessible themes and reflow
- **WHEN** the operator switches theme, navigates by keyboard or screen reader, or zooms to 200–400 percent
- **THEN** controls, disabled reasons, error states and stage content remain readable with logical focus, text alternatives to charts and no essential content loss.

#### Scenario: Reorganized current-work card
- **WHEN** the «Trabajo actual» card is rendered with the same viewport width and content as the current card
- **THEN** «Volver a Trabajo» appears below «Supervisión detallada…», its label remains on one line, the card height does not exceed the current card height, and the navigation action still reaches Trabajo.

#### Scenario: Illustration follows selected run stage
- **WHEN** a selected run has one of ADMITTED, EXPLORING, PROPOSING, PROPOSAL_REVIEW, IMPLEMENTING, RUNNING_TESTS, VERIFYING, CODE_REVIEW, PREPARING_PR or COMPLETED as its current stage
- **THEN** the card displays the exact Issue-approved PNG assigned to that stage, at a coherent size and alignment, with decorative semantics, while the existing textual stage and status remain available.

#### Scenario: Missing or unrecognized stage
- **WHEN** no run is selected or the selected run has an unknown stage
- **THEN** the «Trabajo actual» card remains usable without a broken image, false stage assignment, navigation change or loss of its existing textual state communication.

### Requirement: W3C Web App Manifest and PWA Installability
The system SHALL provide a valid W3C Web App Manifest (`manifest.webmanifest`) specifying application name, short name, start URL, standalone display mode, background color, theme color, and multi-resolution icons (`192x192`, `512x512`), enabling browser installation as a standalone app. A future frontend migration SHALL preserve equivalent public-shell installability metadata without changing authenticated backend authority.

#### Scenario: Install PWA Control Center
- **WHEN** a modern web browser visits the root URL and checks PWA installability requirements
- **THEN** the manifest SHALL validate successfully and provide standalone display mode metadata.

### Requirement: Service Worker Static Shell Caching and Offline Resilience
The system SHALL cache only public static shell resources and SHALL NOT cache authenticated operational responses, decisions, credentials or Request bodies in service-worker storage or persistent browser stores. Network failure SHALL preserve a usable shell with explicit offline/stale status and observed timestamps; mutations SHALL be unavailable offline and SHALL NOT be queued for later replay. Reconnection SHALL refresh reads before permitting authority-dependent actions. A future Angular frontend and its service worker SHALL preserve these cache boundaries and SHALL not expose secrets or authenticated responses through offline behavior. The system SHALL reactively notify connected clients of newly released versions by emitting an `app.version` event over the Server-Sent Events stream (`/api/v1/events`) on connection and startup. The frontend SHALL automatically trigger a background Service Worker update check upon receiving a version change event or upon stream reconnection without requiring blind manual refreshes. When a new static shell version is ready, the PWA SHALL present a clear Spanish update notice with an operator action to load it; it SHALL NOT silently reload an active session.

#### Scenario: Backend disconnection handling
- **WHEN** the loaded application cannot reach the backend during the next polling cycle
- **THEN** the shell remains usable with an explicit Spanish disconnected status, any retained in-memory observations are labeled stale with their observation time, and mutations are blocked without queuing decisions or persisting operational data.

#### Scenario: Automatic reconnection recovery
- **WHEN** backend connectivity returns while the disconnected status is displayed
- **THEN** the single refresh lifecycle refreshes authoritative reads automatically, clears the disconnection indicator after successful recovery and permits actions only after current authority is verified, without replaying mutations.

#### Scenario: Disconnect and reconnect
- **WHEN** a loaded application loses and later regains API connectivity
- **THEN** it shows an offline state, labels any retained in-memory observations stale, blocks mutations and refreshes authority on reconnection without replaying decisions.

#### Scenario: Logout and service-worker update
- **WHEN** the operator logs out or the static shell version changes
- **THEN** authenticated in-memory content is cleared on logout, obsolete shell caches are retired on update, and cache inspection contains no operational API response or authenticated document.

#### Scenario: New shell version is ready
- **WHEN** the service worker confirms that a newer static shell version is ready
- **THEN** the PWA displays an accessible Spanish notice that a new version is available and an action to load it
- **AND** the active session remains on its current version until the operator chooses that action
- **AND** loading the update activates the ready shell and reloads the application.

#### Scenario: No usable service-worker update
- **WHEN** service-worker updates are unavailable or no newer shell version is ready
- **THEN** the PWA does not display a false update notice and the existing shell remains usable.

#### Scenario: Reactive version event triggers background update check
- **WHEN** the connected frontend receives an `app.version` event with a commit SHA different from its active version, or the SSE stream reconnects after a service restart
- **THEN** the frontend automatically invokes the Service Worker update check in the background without user intervention or page reload
- **AND** begins downloading new static assets without disrupting the active user session.

#### Scenario: Immediate Spanish update notice upon version readiness
- **WHEN** the Service Worker completes downloading the new version assets and emits `VERSION_READY`
- **THEN** the application presents a prominent Spanish update notice: "Hay una nueva versión de mini me disponible. [Recargar]"
- **AND** activating the update reloads the application into the latest version in a single step without requiring a prior blind refresh.

#### Scenario: Resilient offline behavior
- **WHEN** the network is disconnected or the backend is unreachable
- **THEN** the Service Worker update check fails gracefully without throwing unhandled exceptions or disrupting offline shell usage.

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
