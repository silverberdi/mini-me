# Design: Independent API and PWA Release in Same Monorepo and Origin

## Context

`scripts/generate_version.py`, `.github/workflows/release-and-deploy.yml`, `src/minime/api/app.py`, and `frontend/src/app/core/refresh.service.ts` currently couple backend and frontend releases:
1. `release-and-deploy.yml` copies `frontend/dist/minime-frontend/browser/` into `src/minime/static/` inside a single `minime-<tag>.tar.gz`, always runs `alembic upgrade head`, and restarts both `minime-api` and `minime-scheduler`.
2. `src/minime/api/app.py` reads `STATIC_DIR / "version.json"` in `_load_version_metadata()` for `/health` and SSE `app.version`.
3. `RefreshService` calls `requestUpdateCheck()` on every `app.version` event and `events.onopen`, coupling backend restarts to Angular Service Worker checks even when only the API changed.

## Goals / Non-Goals

**Goals:**
- Separate backend (`minime-api-<tag>.tar.gz`) and PWA (`minime-pwa-<tag>.tar.gz`) build/release artifacts and deploy targets while keeping the same monorepo and same origin (`https://mini-me.silverman.pro`).
- Separate backend version metadata (`api-version.json` / `MINIME_API_VERSION_FILE`) from PWA static metadata (`version.json` + `ngsw.json`).
- Allow FastAPI `STATIC_DIR` to point to the decoupled PWA root (`MINIME_STATIC_DIR` env var or symlinked current PWA release) so same-origin serving works both behind a reverse proxy and in standalone/local E2E setups.
- Decouple SSE `app.version` from triggering blind `swUpdate.checkForUpdate()` on compatible API restarts; rely on Angular `SwUpdate` / PWA `version.json` polling or explicit PWA check while SSE reconnect reconciles operational data via `reconcileVisibleProjections()`.
- Support independent rollback of API or PWA release directories/symlinks on the host without restarting the untouched component.

**Non-Goals:**
- Splitting the monorepo into separate repositories or moving databases.
- Breaking same-origin cookies, Google OAuth callbacks, `/api/v1/events` SSE, or Web Push subscriptions.
- Deploying to production during this OpenSpec planning/implementation cycle without explicit authorization.

## Decisions

### 1. Separate Version Metadata Files
- **Decision**: Backend reads `api-version.json` (in backend package/config root, configurable via `MINIME_API_VERSION_FILE`, falling back to `STATIC_DIR / "version.json"` for backward compatibility in local dev). PWA reads `/version.json` and `/ngsw.json` from the static PWA root.
- **Rationale**: Prevents a backend deploy from mutating `version.json` inside the PWA cache/origin or reporting the UI version as the API version, while keeping local dev/tests seamless.

### 2. Decoupled Deploy Layout and Same-Origin Routing
- **Decision**: On the host, store API releases under `$DEPLOY_PATH/releases/api/<tag>` (or `$DEPLOY_PATH` with `current-api`) and PWA releases under `$DEPLOY_PATH/releases/pwa/<tag>` with an atomic symlink `$DEPLOY_PATH/current-pwa` (pointed to by `MINIME_STATIC_DIR` and/or reverse-proxy root).
- **Rationale**: Same-origin reverse proxy (or FastAPI fallback via `MINIME_STATIC_DIR`) serves `/`, `/index.html`, `/ngsw*`, `/manifest.webmanifest`, `/version.json`, and hashed assets from `current-pwa` while `/api/*` and `/health*` route to `minime-api`. Rolling back either component only flips its symlink (and restarts `minime-api`/`minime-scheduler` only when API changes).

### 3. CI/CD Change Detection & Dispatch
- **Decision**: Update `.github/workflows/release-and-deploy.yml` with path-aware component selection (plus `workflow_dispatch` inputs `deploy_api` / `deploy_pwa`) so API-only commits build/deploy/restart only API, PWA-only commits build/deploy only PWA static assets (no `systemctl restart minime-api` / `minime-scheduler`), and mixed commits coordinate both.
- **Rationale**: Directly satisfies the issue's requirement that UI changes do not restart API/scheduler or interrupt active runs, and compatible API changes do not rebuild/redeploy Angular.

### 4. SSE Reconnect vs. Service Worker Update Separation
- **Decision**: In `RefreshService` (`frontend/src/app/core/refresh.service.ts`), `app.version` updates an observable `apiVersion` signal (without forcing `requestUpdateCheck()` on compatible API restarts), and `events.onopen` reconciles visible projections (`reconcileVisibleProjections()`) without forcing a page reload. `SwUpdate` continues checking `ngsw.json` natively (on startup / periodic or manual/PWA version check) and displays the Spanish update banner only when `VERSION_READY` occurs.
- **Rationale**: Ensures compatible API deploys/restarts keep the installed PWA version and active session intact while reconnecting SSE and refreshing data cleanly.

## Risks / Trade-offs

- **Reverse-proxy drift**: If the host reverse proxy is configured externally, `MINIME_STATIC_DIR` pointing to `current-pwa` ensures FastAPI's static routes also serve the decoupled PWA directory seamlessly until/alongside direct static serving by the proxy.
- **Incompatible API+PWA changes**: Documented as coordinated mixed releases where both `deploy_api` and `deploy_pwa` run together.
