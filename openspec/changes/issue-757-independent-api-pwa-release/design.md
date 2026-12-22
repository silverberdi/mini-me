# Design: Independent API and PWA Release in Same Monorepo and Origin

## Context

`scripts/generate_version.py`, `.github/workflows/release-and-deploy.yml`, `src/minime/api/app.py`, and `frontend/src/app/core/refresh.service.ts` currently couple backend and frontend builds, versioning, Service Worker checks, and systemd restarts.

## Goals / Non-Goals

**Goals:**
- Independent build, versioning, deployment, and rollback for API (`minime-api-<tag>.tar.gz`) and PWA (`minime-pwa-<tag>.tar.gz`) using real shared scripts (`scripts/deploy_release.sh` / `scripts/release_component.py`) exercised by both CI and private E2E tests.
- Decouple backend version (`api-version.json` / `MINIME_API_VERSION_FILE`) from PWA version (`version.json` + `ngsw.json`).
- Decouple SSE `app.version` / reconnect from Service Worker checks: SSE only reconciles data; open PWAs detect UI releases via `visibilitychange`/`focus` + a bounded 60s interval calling `SwUpdate.checkForUpdate()`.
- Preserve prior hashed PWA chunks during transition so open `PWA(n-1)` clients never receive `404`.
- Separate private pre-production validation from explicit production activation, and detect component changes against each component's last deployed SHA.

**Non-Goals:**
- Splitting the monorepo or PostgreSQL database.
- Breaking same-origin cookies, Google OAuth, `/api/v1/events` SSE, or Web Push.
- Auto-rolling back destructive non-expand-and-contract DB schema changes.

## Decisions

### 1. Decoupled Version Metadata & Static Root
- Backend reads `MINIME_API_VERSION_FILE` (defaulting to `<repo_or_deploy_root>/api-version.json`, falling back to `STATIC_DIR / "version.json"` only in unconfigured local dev) for `/health` and SSE `app.version`.
- `STATIC_DIR` honors `MINIME_STATIC_DIR` so FastAPI and reverse proxies can point to the decoupled `$DEPLOY_PATH/current-pwa` symlink.

### 2. PWA Update Detection Mechanism & Latency
- `RefreshService` removes `requestUpdateCheck()` from `app.version` and `events.onopen`. `app.version` only updates a read-only `apiVersion` signal, and `events.onopen` calls `reconcileVisibleProjections()`.
- `AppComponent` runs `swUpdate.checkForUpdate()` on `visibilitychange` (when `visible`), window `focus`, and a 60-second interval (`PWA_UPDATE_CHECK_INTERVAL_MS = 60_000`), guaranteeing detection within <= 60s (or immediately on focus/visibility) without touching API/SSE or reloading silently.

### 3. Compatibility Matrix, Release Ordering & Hashed Asset Retention
- **Supported matrix**: `API(n) + PWA(n-1)` and `API(n-1) + PWA(n)` for backward-compatible changes.
- **Mixed release ordering**: Always deploy and health-check `API(n)` first (keeping backward compatibility with `PWA(n-1)`), then activate `PWA(n)`.
- **PostgreSQL migrations**: `API(n)` migrations eligible for independent rollback MUST follow expand-and-contract (additive columns/tables/nullable steps so `API(n-1)` continues operating against the migrated schema without destructive `alembic downgrade`). Incompatible breaking changes are flagged as coordinated/non-independent.
- **Hashed chunk retention**: `scripts/deploy_release.sh` deploys PWA into `$DEPLOY_PATH/releases/pwa/<tag>` and syncs retained hashed assets (`*.js`, `*.css`) from the previous active `current-pwa` into a shared asset layer (or keeps the previous release's hashed chunks linked alongside `current-pwa` for at least 3 releases) before atomically flipping `current-pwa`, ensuring open `PWA(n-1)` tabs never get `404` on lazy chunks.

### 4. Change Detection Against Last Deployed SHA & Pre-Prod vs Prod Gate
- Host/state tracks `.deployed-api-sha` and `.deployed-pwa-sha` (written on successful deploy).
- A component decision script (`scripts/release_component.py`) computes `git diff --name-only <last_sha>..HEAD`:
  - API paths: `src/`, `alembic/`, `alembic.ini`, `pyproject.toml`, `config/systemd/`.
  - PWA paths: `frontend/`.
  - Shared paths (`scripts/`, `.github/workflows/release-and-deploy.yml`): trigger the affected component(s) explicitly.
  - Docs-only (`docs/`, `openspec/`, `*.md`): no build/deploy.
- **Pre-prod vs Prod**: `push` to `main` builds and validates in private pre-production (`preprod` environment). Production activation (`deploy_production` job) requires explicit `environment: production` approval or `workflow_dispatch` confirmation, protecting the initial production cutover.

### 5. Real-Script Rollback on Health Failure
- `scripts/deploy_release.sh` atomically switches `current-api` or `current-pwa` symlinks, restarts `minime-api`/`minime-scheduler` **only** when API changes, runs health verification, and on health failure automatically flips the symlink back to the previous release (and restarts API only if API was the failing component), leaving the counterpart SHA untouched.

## Risks / Trade-offs

- **Retained hashed chunks disk growth**: Mitigated by retaining only the last 3 PWA releases' hashed assets while pruning older releases.
- **Initial cutover on host**: Requires one-time directory/symlink migration (`current-api`, `current-pwa`), explicitly gated behind pre-prod validation and production approval.
