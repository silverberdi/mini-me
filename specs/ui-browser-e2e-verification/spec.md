# Spec Delta

## ADDED Requirements

### Requirement: Browser verifies rotation and modal journeys against the live stack
The existing real-browser E2E suite SHALL verify the Proyectos rotation switch, per-project authorization, non-interruptive pause visibility, modal interaction across relevant viewports, backend error feedback, and persistence after reload using the served Angular application, live FastAPI API, and ephemeral PostgreSQL.

#### Scenario: Confirmed mode and authorization survive reload
- **WHEN** a browser toggles rotation and a project's participation through the live UI and reloads Proyectos
- **THEN** the controls show the persisted confirmed values from the backend
- **AND** the browser evidence includes the requests, responses, and visible resulting state

#### Scenario: Modal is operable with internal scroll
- **WHEN** a browser opens project detail at desktop, tablet, or mobile viewport with overflowing content
- **THEN** the modal has a visible close control, keyboard-operable focus, and internal scrolling
- **AND** closing returns to the preserved list context
