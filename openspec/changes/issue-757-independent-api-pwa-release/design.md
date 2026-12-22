# Design: Independent API and PWA Release in Same Monorepo and Origin

## Context

`scripts/generate_version.py`, `.github/workflows/release-and-deploy.yml`, `src/minime/api/app.py`, and `frontend/src/app/core/refresh.service.ts` currently couple backend and frontend builds, versioning, Service Worker checks, and systemd restarts.

## Goals / Non-Goals

**Goals:**
- Independent build, versioning, deployment, and rollback for API (`minime-api-<tag>.tar.gz`) and PWA (`minime-pwa-<tag>.tar.gz`) using real shared scripts (`scripts/deploy_release.sh` / `scripts/release_component.py`) exercised by both CI and private E2E tests.
- Decouple backend version (`api-version.json` / `MINIME_API_VERSION_FILE`) from PWA version (`version.json` + `ngsw.json`).
- Decouple SSE `app.version` / reconnect from Service Worker checks: SSE only reconciles data; open PWAs detect UI releases via `visibilitychange`/`focus` + a bounded 60s interval calling `SwUpdate.checkForUpdate()`.
- Preserve prior hashed PWA chunks during transition so open `PWA(n-1)` clients never receive `404`.
- Verify each component independently after activation (API: `/health` + API SHA; PWA: same-origin `/version.json` SHA, `/ngsw.json`, and manifest assets) and roll back only the failing component.
- Promote the exact immutable tarball validated in private pre-production to production (verified by component, commit SHA, and package SHA-256 digest) without rebuilding, rejecting unverified or tampered candidates even via `workflow_dispatch`.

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
- **PostgreSQL migrations**: `API(n)` migrations eligible for independent rollback MUST follow expand-and-contract (additive columns/tables/nullable steps so `API(n-1)` continues operating against the migrated schema without destructive `alembic downgrade`).
- **Hashed chunk retention**: `scripts/deploy_release.sh` deploys PWA into `$DEPLOY_PATH/releases/pwa/<tag>` and retains hashed chunks (`*.js`, `*.css`) from the previous active `current-pwa` (up to 3 recent releases) before atomically flipping `current-pwa`, ensuring open `PWA(n-1)` tabs never get `404` on lazy chunks.

### 4. Change Detection Against Last Deployed SHA & Immutable Pre-Prod -> Prod Promotion
- Host/state tracks `.deployed-api-sha` and `.deployed-pwa-sha` (written on successful deploy).
- `scripts/release_component.py` computes `git diff --name-only <last_sha>..HEAD` for API (`src/`, `alembic/`, `alembic.ini`, `pyproject.toml`, `config/systemd/`), PWA (`frontend/`), shared paths (`scripts/`, `.github/workflows/release-and-deploy.yml`), and skips docs-only changes (`docs/`, `openspec/`, `*.md`).
- **Immutable promotion evidence**: Pre-production validation writes a signed/hashed promotion record (`promotion-evidence.json` containing `environment: "preprod"`, `component`, `tag`, `commit_sha`, `artifact_sha256`, `verified_at`). Production deployment downloads that exact artifact, enforces `environment: production` manual approval, and runs `scripts/release_component.py verify-promotion` before activation—failing closed if evidence is missing, `environment != "preprod"`, or the artifact's SHA-256 / commit SHA mismatches (including on `workflow_dispatch`).

### 5. Per-Component Post-Activation Verification & Rollback
- `scripts/deploy_release.sh` verifies:
  - **API**: `/health` reports `healthy` and the expected `commit_sha` / `version`.
  - **PWA**: same-origin `/version.json` matches expected `commit_sha` / `version`, `/ngsw.json` parses cleanly, and all manifest-declared assets in `ngsw.json` (`hashTable` / `assetGroups`) return HTTP 200 on the active release.
- On verification failure for either component, `scripts/deploy_release.sh` flips only that component's symlink back to the previous release (restarting `minime-api`/`minime-scheduler` only if API failed), leaving the other component's PIDs and deployed SHA untouched.

## Risks / Trade-offs

- **Retained hashed chunks disk growth**: Mitigated by retaining only the last 3 PWA releases' hashed assets while pruning older releases.
- **Initial cutover on host**: Requires one-time directory/symlink migration (`current-api`, `current-pwa`), explicitly gated behind pre-prod validation and production approval.
