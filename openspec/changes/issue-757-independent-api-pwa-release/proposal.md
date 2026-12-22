# Proposal: Independent API and PWA Release in Same Monorepo and Origin

## Why

Currently, mini me builds and deploys FastAPI (`minime-api` / `minime-scheduler`) and the Angular PWA as a single coupled tarball where `src/minime/static/` is bundled inside the backend artifact and both share one `version.json` and release tag. As a result, a compatible backend change forces a full frontend rebuild/re-hash and triggers PWA version updates, while a UI-only change restarts `minime-api` and `minime-scheduler` (interrupting active runs) and couples rollbacks across both layers.

## What Changes

- **Independent build, versioning, and deployment artifacts** for Backend (FastAPI + scheduler + Alembic) and PWA (Angular static shell + `ngsw.json` + `version.json`) within the same monorepo and domain.
- **Same-origin routing contract preserved**: `/api/*`, `/health*`, OAuth callbacks, SSE (`/api/v1/events`), and Web Push remain routed to the API while static PWA shell assets (`/`, `/index.html`, `/ngsw-worker.js`, `/ngsw.json`, `/manifest.webmanifest`, `/version.json`, hashed JS/CSS) are served from the independent PWA artifact directory without breaking cookies or installability.
- **Decoupled version metadata**: API exposes its own backend version metadata (used by `/health` and SSE `app.version` / `api_version`) independently from the PWA `version.json` and `ngsw.json` hash manifest.
- **Decoupled Service Worker update lifecycle**: A compatible API restart/deploy reconnects SSE and refreshes operational data without triggering a UI update or page reload; a PWA-only release updates `ngsw.json` / `version.json` and offers the operator an update without restarting `minime-api` or `minime-scheduler`.
- **Independent rollback**: Reverting either the API release or the PWA release restores only that artifact without reinstalling the PWA or reverting the compatible counterpart.

## Capabilities

### New Capabilities
- `independent-api-pwa-release`: Independent packaging, versioning, same-origin routing, deployment, and rollback of the FastAPI backend and Angular PWA within the same monorepo and domain.

### Modified Capabilities
- `pwa-responsive-and-offline-pwa`: Decouple Service Worker update checks and UI version identity from compatible API restarts/deployments so API-only updates reconnect SSE and refresh data without forcing UI version changes or reloads.

## Impact

- **CI/CD & Packaging**: `.github/workflows/release-and-deploy.yml`, `scripts/generate_version.py`, deployment scripts/reverse-proxy configuration templates.
- **Backend**: `src/minime/api/app.py` (version metadata separation, `STATIC_DIR` override/decoupled static root support, `/health` & SSE `app.version` semantics).
- **Frontend**: `frontend/src/app/core/refresh.service.ts`, `frontend/src/app/core/version.service.ts`, `frontend/src/app/app.component.ts` (decoupled API vs PWA update checks).
- **Tests**: Scoped pytest API tests, Angular unit tests, and Playwright E2E specs validating API-only deploy, PWA-only deploy, and independent rollback.
