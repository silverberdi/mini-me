## MODIFIED Requirements

### Requirement: Service Worker Static Shell Caching and Offline Resilience
The system SHALL cache only public static shell resources and SHALL NOT cache authenticated responses or credentials. Network failure SHALL preserve a usable shell with offline/stale status; reconnection SHALL refresh reads without replaying mutations. API version metadata SHALL be independent from PWA `version.json`/`ngsw.json`. A compatible API restart SHALL reconnect `/api/v1/events` and refresh data without changing the UI version or reloading; when a new PWA shell is ready, a Spanish update notice SHALL offer an operator reload action.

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

#### Scenario: Compatible API restart does not force PWA update
- **WHEN** the backend API restarts or deploys a compatible version while the PWA is open
- **THEN** the SSE stream reconnects and reconciles visible projections without changing the installed UI version or reloading the page
- **AND** the Service Worker does not display a false UI update notice when `ngsw.json` has not changed.

#### Scenario: PWA-only release offers update without API restart
- **WHEN** only the static PWA artifact changes (`ngsw.json` / `version.json`)
- **THEN** the Service Worker detects the new UI version and emits `VERSION_READY`
- **AND** the PWA displays the Spanish update notice with an operator action to reload into the new UI version.
