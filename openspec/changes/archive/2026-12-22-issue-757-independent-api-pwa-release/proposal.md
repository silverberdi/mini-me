# Proposal: Independent API and PWA Release in Same Monorepo and Origin

## Why

Currently, mini me builds and deploys FastAPI (`minime-api` / `minime-scheduler`) and the Angular PWA as a single coupled tarball where `src/minime/static/` is bundled inside the backend artifact and both share one `version.json` and release tag. As a result, a compatible backend change forces a full frontend rebuild/re-hash and triggers PWA version updates, while a UI-only change restarts `minime-api` and `minime-scheduler` (interrupting active runs) and couples rollbacks across both layers.

## What Changes

- **Independent build, versioning, and deployment artifacts** for Backend (FastAPI + scheduler + Alembic) and PWA (Angular static shell + `ngsw.json` + `version.json`) within the same monorepo and domain, driven by shared release/deploy scripts executed by CI/CD and verifiable in a private environment.
- **Same-origin routing contract preserved**: `/api/*`, `/health*`, OAuth callbacks, `/api/v1/events`, and Web Push remain routed to the API while static PWA shell assets (`/`, `/index.html`, `/ngsw-worker.js`, `/ngsw.json`, `/manifest.webmanifest`, `/version.json`, hashed JS/CSS) are served from the independent PWA artifact directory, retaining prior hashed chunks during transition so open `PWA(n-1)` clients never hit `404`.
- **Decoupled version metadata and change detection**: API exposes `api-version.json` independently from PWA `version.json`/`ngsw.json`; CI/CD computes changed components against each component's **last deployed SHA** (ignoring docs-only PRs and handling shared files explicitly), separating private pre-production validation from explicit production activation.
- **Decoupled Service Worker update lifecycle**: A compatible API restart/deploy reconnects SSE and reconciles operational data without calling `swUpdate.checkForUpdate()` or reloading the UI; an open PWA detects UI-only releases via visibility/focus and bounded periodic checks (<= 60s) without silent reload or restarting API/scheduler.
- **Compatibility and independent rollback**: Mixed releases publish compatible `API(n)` before `PWA(n)`, backend migrations follow expand-and-contract compatibility when independent API rollback is promised, and rolling back either artifact on health failure restores only that component without uninstalling the PWA or reverting the healthy counterpart.

## Capabilities

### New Capabilities
- `independent-api-pwa-release`: Independent packaging, versioning, same-origin routing, compatibility/asset retention, change detection, pre-prod/prod separation, and rollback of the FastAPI backend and Angular PWA within the same monorepo and domain.

### Modified Capabilities
- `pwa-responsive-and-offline-pwa`: Decouple Service Worker update checks from SSE `app.version` / API reconnects so backend events only reconcile data while an open PWA detects UI releases via visibility and bounded periodic checks.

## Impact

- **CI/CD & Scripts**: `.github/workflows/release-and-deploy.yml`, `scripts/generate_version.py`, new `scripts/release_component.py` / `scripts/deploy_release.sh` (used by both CI and private E2E), reverse-proxy config/docs.
- **Backend**: `src/minime/api/app.py` (`MINIME_STATIC_DIR`, `MINIME_API_VERSION_FILE`, `api-version.json` metadata for `/health` and SSE `app.version`).
- **Frontend**: `frontend/src/app/core/refresh.service.ts`, `frontend/src/app/app.component.ts` (SSE reconciles data only; SW checks on visibility/focus + 60s interval).
- **Tests**: Scoped `tests/test_independent_api_pwa_release.py`, `frontend/tests/independent-api-pwa-release.test.mjs`, and real-artifact private-environment E2E `frontend/e2e/independent-api-pwa-release.spec.ts`.
