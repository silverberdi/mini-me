# independent-api-pwa-release Specification

## Purpose
Define independent packaging, versioning, same-origin routing, compatibility, pre-prod/prod activation control, and rollback for the FastAPI backend and Angular PWA within the same monorepo and domain.

## ADDED Requirements

### Requirement: Independent API and PWA Artifacts in Same Monorepo
The system SHALL build, version, and publish FastAPI and Angular PWA artifacts independently from the same monorepo using component-scoped change detection against each component's last deployed SHA, skipping docs-only changes and handling shared files explicitly.

#### Scenario: Build and release backend artifact independently
- **WHEN** changes since the last deployed API SHA affect only backend paths and not PWA paths
- **THEN** only the backend artifact is built and released with its own `api-version.json` without rebuilding or re-hashing the PWA artifact.

#### Scenario: Build and release PWA artifact independently
- **WHEN** changes since the last deployed PWA SHA affect only `frontend/` paths
- **THEN** only the PWA artifact is built and released with its own `version.json` and `ngsw.json` without restarting `minime-api` or `minime-scheduler`.

#### Scenario: Docs-only PR skips component releases
- **WHEN** changes since the last deployed SHAs touch only documentation or OpenSpec files
- **THEN** neither the API artifact nor the PWA artifact is built, deployed, or restarted.

### Requirement: Same-Origin Routing, Asset Retention, and Session Continuity
The system SHALL serve API and PWA under the same origin preserving `/api/*`, `/health*`, OAuth, SSE, Web Push, cookies, and PWA installability, while retaining prior hashed PWA chunks during transition so open `PWA(n-1)` clients do not receive `404`.

#### Scenario: Publicar solo backend con PWA instalada
- **GIVEN** an installed and open PWA with a valid authenticated session
- **WHEN** a compatible API-only version is published
- **THEN** the PWA preserves the authenticated session, installation identity, and UI version
- **AND** reconnects the event stream and refreshes operational data without reloading the page.

#### Scenario: Publicar solo PWA con un run activo
- **GIVEN** a run is in progress and a PWA is installed
- **WHEN** only the Angular PWA artifact is published
- **THEN** the PWA detects its own new version within the bounded detection window and offers the operator an update action
- **AND** `minime-api` and `minime-scheduler` keep their running PIDs without restarting or interrupting the active run
- **AND** requests for hashed chunks from the prior `PWA(n-1)` release continue to succeed without `404`.

### Requirement: Compatibility, Pre-Prod Separation, and Independent Rollback
The system SHALL separate pre-production validation from explicit production activation, publish compatible `API(n)` before `PWA(n)` in mixed releases, require expand-and-contract DB migrations for rollback-safe API releases, and roll back a failing artifact independently.

#### Scenario: Revertir por separado
- **GIVEN** a compatible API or PWA release fails post-activation health verification
- **WHEN** the deployment script rolls back only that failing artifact to its previous release
- **THEN** the PWA is not uninstalled, the healthy counterpart retains its deployed SHA, and the rolled-back API remains compatible with the database schema.
