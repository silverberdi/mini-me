## MODIFIED Requirements

### Requirement: Service Worker Static Shell Caching and Offline Resilience
The system SHALL cache only public static shell resources and SHALL NOT cache authenticated responses or credentials. Network failure SHALL preserve a usable shell with offline/stale status; reconnection SHALL refresh reads without replaying mutations. API version metadata SHALL be independent from PWA `version.json`/`ngsw.json`. SSE `app.version` and reconnects SHALL only reconcile data without calling Service Worker update checks; an open PWA SHALL detect UI updates via visibility and bounded periodic checks.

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
- **WHEN** the PWA detects a newer UI shell build via `version.json` or `ngsw.json` without a backend restart
- **THEN** the frontend invokes the Service Worker update check in the background without user intervention or page reload
- **AND** begins downloading new static assets without disrupting the active user session.

#### Scenario: SSE reconnect or API version event reconciles data without SW check
- **WHEN** the connected frontend receives an `app.version` event from the backend or the `/api/v1/events` SSE stream reconnects after an API restart
- **THEN** the frontend reconciles visible operational projections and updates its API version signal without invoking `SwUpdate.checkForUpdate()` or reloading the page.

#### Scenario: Open PWA detects UI release via periodic and visibility check
- **WHEN** a new PWA static release is published while the PWA is open and API/SSE remain intact
- **THEN** the frontend checks `ngsw.json` via `SwUpdate.checkForUpdate()` on document visibility/focus regain and on a bounded 60-second interval
- **AND** presents the Spanish update notice upon `VERSION_READY` without silent reload.

#### Scenario: Immediate Spanish update notice upon version readiness
- **WHEN** the Service Worker completes downloading the new version assets and emits `VERSION_READY`
- **THEN** the application presents a prominent Spanish update notice: "Hay una nueva versión de mini me disponible. [Recargar]"
- **AND** activating the update reloads the application into the latest version in a single step without requiring a prior blind refresh.

#### Scenario: Resilient offline behavior
- **WHEN** the network is disconnected or the backend is unreachable
- **THEN** the Service Worker update check fails gracefully without throwing unhandled exceptions or disrupting offline shell usage.
