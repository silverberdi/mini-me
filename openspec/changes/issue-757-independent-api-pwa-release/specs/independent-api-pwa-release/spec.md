# independent-api-pwa-release Specification

## Purpose
Define independent packaging, versioning, same-origin routing, deployment, and rollback for the FastAPI backend and Angular PWA within the same monorepo and domain.

## ADDED Requirements

### Requirement: Independent API and PWA Artifacts in Same Monorepo
The system SHALL build, version, publish, and roll back the FastAPI backend artifact and the Angular PWA static artifact independently from the same monorepo without separating repositories or databases.

#### Scenario: Build and release backend artifact independently
- **WHEN** a release targets only the backend artifact
- **THEN** the build produces a backend artifact with its own version metadata without requiring a PWA rebuild or changing the PWA static asset hashes.

#### Scenario: Build and release PWA artifact independently
- **WHEN** a release targets only the Angular PWA artifact
- **THEN** the build produces a static PWA artifact with its own `version.json` and `ngsw.json` without restarting `minime-api` or `minime-scheduler`.

### Requirement: Same-Origin Routing and Session Continuity
The system SHALL serve the API and the PWA under the same origin and domain, preserving `/api/*`, `/health*`, OAuth callbacks, `/api/v1/events`, Web Push, session cookies, and PWA installability metadata.

#### Scenario: Publicar solo backend con PWA instalada
- **GIVEN** an installed and open PWA with a valid authenticated session
- **WHEN** a compatible API-only version is published
- **THEN** the PWA preserves the authenticated session, installation identity, and UI version
- **AND** reconnects the event stream and refreshes operational data without reloading the page.

#### Scenario: Publicar solo PWA con un run activo
- **GIVEN** a run is in progress and a PWA is installed
- **WHEN** only the Angular PWA artifact is published
- **THEN** the PWA detects its own new version and offers the operator an update action
- **AND** the API and scheduler do not restart and the active run is not interrupted.

### Requirement: Independent Artifact Rollback
The system SHALL support rolling back either the API artifact or the PWA artifact independently when a compatible deployment fails, without reinstalling the PWA or reverting the healthy counterpart.

#### Scenario: Revertir por separado
- **GIVEN** a failure in either the API deployment or the PWA deployment
- **WHEN** only that compatible artifact is rolled back to its previous release
- **THEN** the PWA is not uninstalled and the other compatible artifact remains on its current release.
