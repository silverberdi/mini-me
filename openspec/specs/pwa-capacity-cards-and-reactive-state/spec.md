# pwa-capacity-cards-and-reactive-state Specification

## Purpose
Mejora la PWA con una representación compacta y accesible de capacidad y una única proyección reactiva del estado operativo, manteniendo coherencia entre Dashboard, Trabajo, Trabajo actual, Backlog y refresco manual.

## Requirements

### Requirement: Compact capacity cards
The PWA SHALL display each verified provider/model capacity in the same compact, accessible analog-gauge card structure, with its active model, primary value, status (`Normal`, `En ventana`, or `Crítico`), reset time when known, and an explicit unknown state when not verified. A finite provider-reported `remaining_percent` SHALL control both the gauge arc and the central percentage value. If no verified percentage exists but a verified USD balance does, the card SHALL calculate `balance / 20 * 100`, clamp the displayed projected percentage and arc to 0–100%, and show that projected percentage as the central value. The actual balance and the explicit visual-only nature of the USD 20 reference SHALL remain available in the card's secondary detail. A balance in another currency SHALL NOT be converted into a percentage without a defined reference; it may appear only as secondary detail with a neutral central value and arc. When neither a verified percentage nor a supported USD balance exists, the gauge SHALL show an explicit unknown value and neutral arc. All four provider cards SHALL use the same shared gauge structure and precedence rules; provider-specific data acquisition SHALL NOT create provider-specific rendering branches.

#### Scenario: Provider-reported percentage is the primary value
- **WHEN** a verified observation includes a finite `remaining_percent`
- **THEN** the center displays that percentage with a percent sign
- **AND** the arc represents the same percentage
- **AND** any balance remains secondary detail

#### Scenario: Responsive verified provider percentage
- **WHEN** a verified provider observation includes a finite `remaining_percent` on desktop or mobile
- **THEN** the card presents its provider/model, reported remaining percentage, status, and reset countdown when known within the shared analog-gauge structure
- **AND** the reported percentage controls the arc even when a monetary balance is also present

#### Scenario: Responsive verified quota card
- **WHEN** a verified five-hour observation is available on desktop or mobile
- **THEN** the card presents its provider/model, primary percentage when available, status, and reset countdown within the shared analog-gauge structure

#### Scenario: USD balance projects to a central percentage
- **WHEN** a verified observation has `balance: 10.00`, `currency: USD`, and `remaining_percent: null`
- **THEN** the center displays `50%`
- **AND** the arc represents 50%
- **AND** the actual `$10.00 USD` balance remains secondary detail
- **AND** the detail identifies USD 20 as a visual reference, not provider-reported quota or a spending limit

#### Scenario: Verified monetary balance is the primary DeepSeek value
- **WHEN** a verified DeepSeek observation contains `balance: 20.18`, `currency: USD`, and `remaining_percent: null`
- **THEN** the capacity card displays a projected percentage in the center of its gauge
- **AND** it presents the actual `$20.18 USD` only in secondary detail

#### Scenario: Projected percentage is consistent and clamped
- **WHEN** a verified observation has a USD balance greater than or equal to 20 and no verified percentage
- **THEN** the center displays at most `100%`
- **AND** the arc is full and does not exceed 100%
- **AND** the actual observed balance remains unchanged in secondary detail

#### Scenario: Monetary balance does not invent a gauge denominator
- **WHEN** DeepSeek reports a USD balance without a provider-reported maximum limit or verified percentage
- **THEN** the card uses only the explicitly agreed USD 20 display reference for its projected percentage
- **AND** it identifies the reference as visual only, not as a provider limit or spending policy
- **AND** it does not infer a provider quota or alter the actual balance

#### Scenario: Zero USD balance
- **WHEN** a verified observation has `balance: 0.00`, `currency: USD`, and no verified percentage
- **THEN** the center displays `0%`
- **AND** the arc is empty
- **AND** the actual `$0.00 USD` balance remains in secondary detail

#### Scenario: Unsupported currency does not invent a percentage
- **WHEN** a verified observation has a monetary balance in a currency other than USD and no verified percentage
- **THEN** the balance and currency may appear in secondary detail
- **AND** the center and arc remain neutral/unknown

#### Scenario: Unknown quota is truthful and consistent
- **WHEN** no verified percentage or supported monetary balance is available
- **THEN** each provider card displays the same unknown value and neutral gauge treatment
- **AND** it shows no fabricated balance or progress

#### Scenario: Missing monetary balance remains truthful
- **WHEN** a DeepSeek observation has no verified `balance` and no verified `remaining_percent`
- **THEN** the card displays an explicit unavailable/unknown state and does not invent a monetary value, percentage, or maximum

#### Scenario: Shared percentage presentation works on mobile
- **WHEN** provider capacity cards render at mobile and desktop viewport sizes
- **THEN** the central percentage remains readable without horizontal overflow
- **AND** the secondary balance/reference detail remains accessible without relying on hover

#### Scenario: Balance remains legible without hover
- **WHEN** a verified monetary balance is displayed on desktop, touch, or mobile
- **THEN** the balance, currency, and projection explanation are readable in secondary detail without requiring a mouse hover

#### Scenario: Shared gauge remains usable on mobile
- **WHEN** the Dashboard displays provider capacity cards on a mobile viewport
- **THEN** all four cards retain the same gauge dimensions and readable primary percentages without horizontal overflow
- **AND** the secondary balance/reference detail remains accessible without relying on hover

### Requirement: Separated and truthful capacity detail floating panel
The PWA SHALL present the available detail for each Codex, Antigravity, DeepSeek, and OpenRouter capacity card in a shared, readable floating panel associated with that card. The panel SHALL be visually separated from the gauge arc, central value, and provider label, and SHALL NOT cover them. Secondary detail currently rendered persistently below a card SHALL be presented inside that card's floating panel instead. The panel SHALL show only values available in the existing provider observation, clearly distinguish provider-reported values from visual projections, and omit unavailable fields rather than inventing data.

#### Scenario: Each provider card exposes its own readable detail
- **GIVEN** the Dashboard displays the four provider capacity cards
- **WHEN** the user points to or focuses any one card
- **THEN** a readable floating panel for that card presents only its corresponding observation details
- **AND** the panel is visually consistent across Codex, Antigravity, DeepSeek, and OpenRouter

#### Scenario: Floating panel does not cover the gauge
- **GIVEN** a capacity card has a visible detail panel
- **WHEN** the panel is displayed above or near the card
- **THEN** the panel remains separated from the arc, central value, and provider label
- **AND** those primary elements remain readable and unobscured

#### Scenario: DeepSeek and OpenRouter secondary detail moves into the panel
- **GIVEN** DeepSeek or OpenRouter has secondary balance or reference detail available
- **WHEN** its capacity card detail is presented
- **THEN** the detail appears inside that provider's floating panel
- **AND** the same detail is not rendered persistently below the card

#### Scenario: Available fields are distinguished without inference
- **GIVEN** an observation may contain a model, reported percentage, observed balance, visual reference, state, source, observation date, or other optional fields
- **WHEN** the floating panel is rendered
- **THEN** it includes only fields present in that observation
- **AND** it labels a visual USD reference as a projection rather than provider-reported data
- **AND** it does not display missing values or estimates as observed provider data

#### Scenario: Existing primary gauge presentation is preserved
- **GIVEN** a capacity card has its current percentage, colors, label, and gauge behavior
- **WHEN** the floating detail presentation is improved
- **THEN** the primary percentage, colors, label, quota logic, and calculations remain unchanged
- **AND** only the detail presentation and its placement are changed

#### Scenario: Detail remains usable at supported responsive sizes
- **GIVEN** the Dashboard is rendered in a real browser at desktop or mobile width
- **WHEN** the user points to or focuses a capacity card
- **THEN** the floating panel remains readable within the viewport without obscuring the card's primary content
- **AND** the card does not require horizontal overflow to expose its primary value or label

### Requirement: Single reactive run projection
The PWA SHALL derive `activeRun`, `nextEligible`, and related view state from one current server snapshot so an active Run cannot also be shown as next work.

#### Scenario: Active work excluded from next work
- **WHEN** a Run is active or transitioning stages
- **THEN** Dashboard, Trabajo, Trabajo actual, and Backlog identify the same Run consistently and exclude its Request from Siguiente Trabajo

#### Scenario: Snapshot updates all views
- **WHEN** a refreshed server snapshot changes a Run stage or eligibility
- **THEN** all affected views reactively update without duplicate local copies or contradictory status labels

### Requirement: Explicit complete refresh
The navigation refresh action SHALL revalidate all observable data from the server, expose a transient synchronization indicator, and report failure without presenting stale data as current.

#### Scenario: Manual refresh succeeds
- **WHEN** the operator activates Refrescar
- **THEN** all observable collections are revalidated, the synchronization indicator is shown transiently, and the displayed timestamp reflects the completed refresh

#### Scenario: Manual refresh fails
- **WHEN** the server cannot be reached during refresh
- **THEN** the PWA marks the observation stale/offline, preserves the last timestamp, and does not claim synchronization success

### Requirement: Accessible light theme
The affected navigation, text, cards, focus indicators, and status badges SHALL meet WCAG AA contrast and remain operable in both light and dark themes.

#### Scenario: Light theme remains legible
- **WHEN** the operator selects light mode
- **THEN** sidebar, text, cards, controls, and focus states remain readable and distinguishable at the supported responsive breakpoints

### Requirement: Real-time reactive updates via EventSource
The PWA `RefreshService` SHALL subscribe to the existing authenticated Server-Sent Events stream `/api/v1/events` and immediately refresh server-backed state for runs, gates, projects, and Requests when their relevant events arrive without running a global blind periodic timer. Successful project or global pause/resume operations SHALL publish `project.pause_changed`; successful Request creation, deactivation, and reactivation SHALL publish `request.created`, `request.deactivated`, and `request.reactivated`; acceptance of an operator gate response SHALL publish `run.gate_acknowledged` before the coordinator's subsequent agent work completes. Run transitions and capacity updates SHALL continue to use the existing stream. Scheduler-originated Run transition events SHALL reach the API across process boundaries and be broadcast to connected authenticated SSE clients so the existing client refreshes the authoritative Run projection. Persisting a new active human gate, replacing the active gate, or resolving it SHALL also publish the existing bounded PostgreSQL Run notification and be relayed through the existing `run.transition` SSE event even when `current_stage` is unchanged; notification delivery SHALL occur only after commit, and the event SHALL NOT contain gate text or options. After the SSE stream reconnects, the PWA SHALL refresh the authoritative Run projection for the selected project before marking that observation current. When the API's PostgreSQL listener recovers after interruption, it SHALL publish a `run.resync` event so still-connected clients refresh their selected project's authoritative Run projection. If the server detects that a Run transition could not be delivered to a subscriber, it SHALL make the loss observable to that subscriber and cause its SSE connection to reconnect so the same authoritative refresh occurs; other subscribers SHALL remain connected. Events SHALL identify the affected scope/entity without carrying secrets or replacing authoritative API projections. A pending gate SHALL appear in Trabajo actual within five seconds of its durable `HUMAN_REQUIRED` transition when the authenticated SSE/API path is available. Following a reconnect, a still-pending gate SHALL reappear within five seconds after the authoritative Run refresh succeeds. The gate SHALL remain available through navigation and refresh until the API projection confirms its durable resolution. The PWA SHALL NOT use a periodic unprompted global interval timer to re-fetch state while operators are interacting with configuration screens or forms.

#### Scenario: Run transition updates UI without polling delay
- **WHEN** an SSE event arrives indicating a run stage transition or `HUMAN_REQUIRED`
- **THEN** `RefreshService` updates its signals immediately, reflecting the new stage and rendering human gate cards without waiting for a polling interval

#### Scenario: Scheduler transition reaches connected clients across processes
- **WHEN** the scheduler process persists a Run stage transition while one or more authenticated clients are connected to the API SSE stream
- **THEN** each connected client receives a transition event identifying the affected project and Run
- **AND** the client refreshes the authoritative Run projection and displays the persisted stage without a page reload or periodic polling

#### Scenario: Human gate change notifies clients when the stage is unchanged
- **GIVEN** the scheduler and API run as separate processes and an authenticated client is connected to the existing SSE stream
- **WHEN** the scheduler commits creation, replacement, or resolution of the active human gate without changing `current_stage`
- **THEN** PostgreSQL delivers the existing bounded Run notification after commit and the API relays `run.transition`
- **AND** the client fetches the authoritative Runs projection and displays or clears the current gate without manual reload
- **AND** the notification contains no question or option text

#### Scenario: Run state reconciles after SSE reconnection
- **WHEN** an authenticated client's SSE connection is re-established after interruption
- **THEN** the client refreshes the authoritative Run projection for its selected project
- **AND** it marks that observation current only after the refresh succeeds
- **AND** it does not start a periodic global polling timer

#### Scenario: API listener recovery reconciles connected clients
- **WHEN** the API's PostgreSQL listener reconnects after an interruption while a browser SSE stream remains connected
- **THEN** the API broadcasts `run.resync` on the authenticated stream
- **AND** the client refreshes the authoritative Run projection for its selected project

#### Scenario: Lost Run transition triggers only the affected client's reconciliation
- **WHEN** the server cannot enqueue a Run transition for one client's SSE subscriber
- **THEN** it marks that subscriber's stream for reconnection instead of silently dropping the transition
- **AND** the affected client reconnects and refreshes its authoritative Run projection
- **AND** other SSE subscribers remain connected

#### Scenario: Project or global pause changes
- **WHEN** an existing project or system pause/resume endpoint successfully changes execution pause state
- **THEN** an SSE event identifies the affected project or system scope and the PWA refreshes project state without waiting for polling

#### Scenario: Request is created, deactivated, or reactivated
- **WHEN** an existing Request mutation endpoint successfully creates, deactivates, or reactivates a Request
- **THEN** the matching SSE event identifies the affected project and Request and the PWA refreshes the authoritative Request projection

#### Scenario: Gate response is accepted before coordinator work completes
- **WHEN** the existing response endpoint accepts an operator answer for a current human gate
- **THEN** `run.gate_acknowledged` is published immediately with the affected Run identity, before subsequent coordinator work completes

#### Scenario: SSE disconnects or loses an event
- **WHEN** the EventSource stream is disconnected or an event is dropped
- **THEN** EventSource reconnects automatically, the PWA reconciles the authoritative Run projection before marking it current, and no global periodic polling disrupts configuration views

#### Scenario: Absence of unprompted periodic timer
- **WHEN** the operator is on any screen of the PWA
- **THEN** no background global interval timer triggers unrequested HTTP requests across all collections

#### Scenario: Scheduler-created human gate appears without manual reload
- **GIVEN** the scheduler and API run as separate processes and an authenticated operator has Trabajo actual open for the affected project
- **WHEN** the scheduler commits a Run transition to `HUMAN_REQUIRED`
- **THEN** the existing PostgreSQL/SSE path causes the UI to display the current Run, stage, and gate within five seconds without a page reload
- **AND** the displayed gate content comes from the authoritative Run projection.

#### Scenario: Pending gate returns after reconnect and survives navigation
- **GIVEN** a Run has a durably pending `HUMAN_REQUIRED` gate
- **WHEN** the operator reconnects the SSE stream, navigates away and back, or reloads Trabajo actual
- **THEN** the client refreshes the authoritative Run projection and displays the same current gate within five seconds after a successful refresh
- **AND** the gate is not discarded until the API confirms its durable resolution.

### Requirement: Isolated on-demand configuration view lifecycle
Configuration views including `Proyectos` and `Admin Modelos` SHALL load authoritative collections strictly upon component mounting (`ngOnInit`) or following an explicit user mutation (saving, updating, or toggling). Background refresh events SHALL NOT reset form inputs, active modal dialogs, or dropdown selections while an operator is interacting with configuration views.

#### Scenario: Form stability during configuration editing
- **WHEN** an operator has an edit modal, create form, or model dropdown open in the Proyectos or Admin Modelos view
- **THEN** no background timer or SSE event overwrites the local component form signals, closes dialogs, or resets user selection

#### Scenario: Explicit mutation triggers scoped revalidation
- **WHEN** the operator submits a project configuration change or model enablement toggle successfully
- **THEN** the component revalidates its target collection and reflects the updated settings without re-triggering full-app polling

### Requirement: Optimistic human gate resolution
When the operator submits a clarification or resolution for an active `HUMAN_REQUIRED` gate, the PWA SHALL apply an optimistic update immediately hiding or resolving the gate card and displaying inline processing feedback without waiting for subsequent background network round-trips.

#### Scenario: Immediate human gate dismissal upon action
- **WHEN** the operator submits a valid clarification response or action for an active gate
- **THEN** the modal or attention banner is dismissed immediately and the UI communicates processing state without remaining visible for several seconds

### Requirement: Decoupled historical metrics caching
Historical cost series and analytics in the `Dashboard` SHALL be cached in-memory and revalidated on-demand or through an amortized window of at least 5 minutes, preventing high-frequency metric queries from saturating the network or degrading real-time run observation.

#### Scenario: Dashboard metrics reuse cached series
- **WHEN** navigating to or viewing the Dashboard within the amortized cache window
- **THEN** previously fetched cost series are rendered without executing immediate redundant HTTP requests to `/api/v1/dashboard/overview`

### Requirement: Independent Dashboard and Backlog refresh
The PWA SHALL update Dashboard data from projects, Runs, dashboard overview, and provider quotas as each corresponding response becomes available, without waiting for remote GitHub Request queries. A remote Request failure or delay SHALL NOT prevent successful local data from appearing or being refreshed. The PWA SHALL avoid duplicate in-flight Requests and Run queries for the same project/resource scope during navigation and event-driven refreshes, while keeping the remote ticket source authoritative for Backlog contents and preserving the existing stale/offline and complete-refresh indicators. Cancelling one caller of a shared GET SHALL NOT cancel the observation while another active caller still depends on it; the underlying request SHALL be cancelled when its last subscriber leaves.

#### Scenario: Local Dashboard data appears while GitHub is delayed
- **GIVEN** the local projects, Run, overview, and quota endpoints respond while the selected project's GitHub Request query remains pending
- **WHEN** the Dashboard refreshes
- **THEN** the corresponding local signals update and the charts, meters, and quota cards render without waiting for the Request query
- **AND** the pending or unavailable Request data is not presented as a successful current Backlog observation

#### Scenario: Remote Request failure does not block local refresh
- **GIVEN** the selected project's remote Request query fails
- **WHEN** local Dashboard endpoints return successfully
- **THEN** their data updates independently
- **AND** Backlog continues to identify remote coverage as unavailable or stale rather than empty and current

#### Scenario: Navigation reuses an in-flight Request observation
- **GIVEN** a refresh for a project's remote Requests is still in flight
- **WHEN** Dashboard refresh or navigation to Backlog requests the same project and scope
- **THEN** the PWA does not issue a duplicate concurrent Request query for that scope
- **AND** the resulting observation updates the authoritative Request projection when it completes

#### Scenario: Run refresh does not duplicate the same scope
- **GIVEN** a Run event or navigation causes refreshes for the same selected project and scope
- **WHEN** an equivalent Run query is already in flight
- **THEN** the PWA reuses that observation instead of issuing a duplicate query
- **AND** it preserves distinct project-scoped and global Run projections where both are required

#### Scenario: Cancelling one refresh preserves a shared GET for another caller
- **GIVEN** an event-driven refresh and a full refresh share one in-flight Request query for the same project
- **WHEN** the full refresh is cancelled or superseded
- **THEN** the Request query remains available to the event-driven refresh
- **AND** the underlying network request is cancelled only if no active caller remains

### Requirement: Shared gate presentation follows accepted resumption
After the API accepts a response to a current human gate and the authoritative Run projection confirms that the same Run has resumed, the PWA SHALL remove the resolved gate from shared attention surfaces, including Dashboard and Trabajo actual, without waiting for the resumed stage to finish. A rejected response or a still-pending current gate SHALL remain visible with its current question and options; the PWA SHALL NOT hide a newer gate because an earlier response was accepted.

#### Scenario: Accepted response resumes the same Run
- **GIVEN** an operator submits a valid response for the current gate and the same Run resumes
- **WHEN** the authoritative Run projection reports the resumed state
- **THEN** the resolved gate disappears from Dashboard and Trabajo actual immediately
- **AND** the resumed Run remains visible as active work without waiting for its stage to complete

#### Scenario: Response is rejected or a gate remains pending
- **GIVEN** a gate response is rejected, or the authoritative projection still reports a current human gate
- **WHEN** the UI refreshes after the response attempt
- **THEN** the current gate remains visible and actionable with its current question and options
- **AND** the UI does not substitute or retain a superseded gate

### Requirement: Committed budget reservation changes reach active UI through SSE
Each material budget-reservation create/update committed SHALL emit a bounded transaction-bound notification scoped to its project and Run/reservation. Authenticated SSE clients SHALL reload authoritative budget usage; Trabajo actual SHALL show the active Run's persisted status and recorded reserved/consumed values without estimates. Rollbacks and no-op saves SHALL emit no update. Payloads SHALL omit amounts, tokens, credentials, provider responses, and gate content.

#### Scenario: A committed reservation change refreshes the affected project
- **GIVEN** PostgreSQL, the API, and the browser client run as separate processes
- **AND** an authenticated browser is observing the affected project
- **WHEN** the scheduler commits a reservation creation or an update to its status or consumed usage
- **THEN** the API relays a bounded SSE event identifying the affected project and Run/reservation
- **AND** the browser reloads the authoritative budget usage projection and Trabajo actual displays the committed reservation state and recorded values without reloading the page

#### Scenario: Rollback and no-op reservation writes do not notify
- **WHEN** a reservation change is rolled back or a save does not change persisted reservation state
- **THEN** no budget update is delivered to connected clients

#### Scenario: Reservation notifications recover through reconnect
- **GIVEN** the API PostgreSQL listener is interrupted while a browser remains connected
- **WHEN** the listener reconnects
- **THEN** the browser refreshes the authoritative budget usage projection for its selected project before marking that observation current
- **AND** unrelated SSE subscribers remain connected

#### Scenario: Reservation notifications contain only refresh identity
- **WHEN** a reservation change is relayed to an authenticated SSE client
- **THEN** the event contains only bounded scope identifiers required to select the projection
- **AND** it contains no reservation amount, token count, credential, provider response, or gate text
### Requirement: PWA state converges from authoritative snapshots and events

La PWA SHALL combinar snapshots de PostgreSQL proyectados por la API con eventos SSE reales, preservar la identidad por proyecto/run y descartar respuestas obsoletas sin requerir recarga manual.

#### Scenario: External transition updates the dashboard automatically
- **GIVEN** otro proceso persiste una transición de run o proyecto y publica el aviso real
- **WHEN** el navegador recibe el evento SSE
- **THEN** las tarjetas, barras, «Trabajo actual» y estado del run muestran la transición coherente sin recargar la página

#### Scenario: Reconnection converges without regression
- **GIVEN** el navegador pierde y restablece SSE durante una transición
- **WHEN** obtiene un snapshot de reconciliación y eventos posteriores
- **THEN** converge al estado durable más reciente, no retrocede por una respuesta vieja y conserva la separación entre proyectos

### Requirement: Reactive refresh latency and failures are measurable

El transporte de estado SHALL registrar timestamps sanitizados de commit, NOTIFY, SSE y actualización DOM cuando estén disponibles, y SHALL mostrar error o stale honesto sin inventar progreso.

#### Scenario: LAN update meets the measured target
- **GIVEN** una transición de estado ocurre en el entorno LAN autorizado
- **WHEN** se mide el recorrido desde commit hasta DOM
- **THEN** se reportan p50, p95 y condiciones de la medición, verificando el objetivo comprometido de p95 ≤2 s sin presentarlo como garantía universal

#### Scenario: Unavailable transport is visible and recoverable
- **GIVEN** SSE, API o una consulta de estado falla
- **WHEN** la PWA actualiza su estado de conectividad
- **THEN** muestra stale/error de forma visible, conserva el último snapshot válido y reintenta la reconciliación según el mecanismo existente sin polling global a ciegas

### Requirement: Snapshot and event ordering is monotonic per project and run

La PWA SHALL ordenar snapshots y eventos por una versión o secuencia durable asociada a la identidad de proyecto/run, no por reloj del cliente, posición de array o igualdad de IDs aislada.

#### Scenario: Older response cannot regress a newer run
- **GIVEN** una respuesta o evento posterior ya actualizó un proyecto/run
- **WHEN** llega una respuesta anterior o sin versión durable suficiente
- **THEN** se descarta o se marca no autoritativa y la vista conserva el estado más reciente conocido sin atribuir progreso ficticio

#### Scenario: Reconnection uses the authoritative snapshot before events
- **GIVEN** SSE se desconecta durante varias transiciones
- **WHEN** se restablece la conexión
- **THEN** la PWA aplica primero un snapshot scoped autoritativo y después solo eventos compatibles con su versión, manteniendo separados los proyectos
