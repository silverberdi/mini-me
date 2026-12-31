# Spec Delta

## ADDED Requirements

### Requirement: Collapsible desktop navigation
The authenticated PWA SHALL allow the desktop sidebar to toggle between its existing expanded layout and a compact icon-only rail. The main content SHALL use the released horizontal space without introducing overflow. All eight destinations, existing routes, and active-state styling SHALL remain available.

#### Scenario: Collapse and expand
- **GIVEN** an authenticated operator at a viewport at least 640px wide with the sidebar expanded
- **WHEN** the operator activates the collapse control
- **THEN** the sidebar shrinks to a rail showing each existing navigation icon without its visible text
- **AND** all eight routes remain accessible with the selected route indicated
- **AND** the main content receives the released available width without horizontal overflow
- **WHEN** the operator activates the expansion control
- **THEN** the original icons and text labels are visible again.

### Requirement: Accessible and durable sidebar preference
The PWA SHALL provide a keyboard-accessible sidebar toggle with a Spanish accessible name and accurate expanded state. Compact links SHALL retain their accessible names and expose labels on hover and keyboard focus. The desktop choice SHALL persist locally across navigation and reload, defaulting to expanded and gracefully handling unavailable storage.

#### Scenario: Keyboard and persistence
- **GIVEN** a desktop operator with the sidebar expanded
- **WHEN** the operator activates the toggle with the keyboard
- **THEN** its accessible name indicates expansion and aria-expanded is false
- **AND** keyboard focus and link names remain available
- **WHEN** the operator navigates to another destination and reloads
- **THEN** the compact preference and route remain visible.

### Requirement: Mobile navigation independent of sidebar preference
The existing mobile drawer below 640px SHALL remain independent of the desktop preference and preserve its current labels, routes, close interactions and responsive behavior.

#### Scenario: Mobile drawer after desktop collapse
- **GIVEN** an operator with the compact desktop preference
- **WHEN** the viewport becomes narrower than 640px and the mobile drawer is opened
- **THEN** all eight icon and text destinations are visible with no horizontal overflow
- **AND** selecting a destination, pressing Escape, or activating the backdrop closes the drawer as before.


### Requirement: Desktop sidebar height is independent of page content
The desktop sidebar SHALL occupy the available viewport height below the header and remain visible as the main page scrolls. The expanded version footer SHALL stay at the bottom of the sidebar, independent of page height. If vertical space is insufficient, the navigation links SHALL scroll within the sidebar without losing the toggle or footer, and without altering mobile navigation.

#### Scenario: Long main page
- **GIVEN** the desktop sidebar is expanded and the main content extends below the viewport
- **WHEN** the operator scrolls the main page
- **THEN** the sidebar stays visible below the header at a stable viewport-bounded height
- **AND** the version footer remains visible at the bottom of the sidebar
- **AND** expanding or collapsing the sidebar does not change the independent scrolling behavior of the main content.

#### Scenario: Short desktop viewport
- **GIVEN** a desktop or tablet viewport too short to fit all sidebar links
- **WHEN** the operator scrolls inside the menu
- **THEN** all links are reachable without stretching the sidebar beyond the viewport
- **AND** the toggle and the expanded version footer remain available.
