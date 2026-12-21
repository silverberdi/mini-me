# Tasks

## 1. Runtime identity and exact version policy

- [x] 1.1 Inventory the effective OpenSpec CLI path/version and Node version for Mini me, CI and each available bound workspace without printing secrets; verify the captured invocation and redacted result in `tests/test_openspec_runtime_compatibility.py`.
- [x] 1.2 Pin `@fission-ai/openspec@2.4.1` and Node `>=22.20.0` only in the CI/process entries that invoke OpenSpec, and verify no `latest` or OpenSpec 1.x install remains in those entries with a focused assertion in `tests/test_openspec_runtime_compatibility.py`.
- [x] 1.3 Extend the existing OpenSpec adapter/runtime evidence path to expose CLI path, OpenSpec version, Node version and official integration identity without mutating the inspected workspace; verify success, missing CLI, incompatible Node and malformed version cases with focused adapter tests in `tests/test_openspec_adapter.py`.

## 2. Native capability and readiness compatibility

- [x] 2.1 Adapt official integration discovery and installation to the actual OpenSpec 2.4.1 Codex and Antigravity capabilities, preserving separate provider, model, harness and workflow identities; verify the observed operations and formats with focused tests in `tests/test_project_catalog_service.py`.
- [x] 2.2 Make the agent catalog and readiness gates fail closed when the effective runtime, official workflow, skill, schema or CLI prerequisite is unavailable or incompatible; verify compatible and incompatible profiles with focused tests in `tests/test_project_catalog_service.py tests/test_openspec_planning_status.py`.
- [x] 2.3 Preserve idempotency and existing customizations when compatible integrations are re-observed or prepared, and block concurrent or conflicting changes without `--force`; verify preserved files, hashes and conflict results in `tests/test_openspec_migration_preview.py`.

## 3. Isolated preview and rollback evidence

- [x] 3.1 Implement the isolated official preview for Mini me and one authorized disposable pilot workspace using the existing repository binding/workspace guards; verify the preview invocation, diff, unchanged source workspace and conflict blocking in `tests/test_openspec_migration_preview.py`.
- [x] 3.2 Add conservative rollback handling that restores only verified predecessor files and never interrupts an active run or changes its executor; verify active-run deferral, failed-pilot rollback and concurrent-change fail-closed behavior in `tests/test_openspec_migration_preview.py`.
- [x] 3.3 Record sanitized per-workspace runtime, preview, compatibility and rollback evidence through existing diagnostics/events without adding a backlog mirror or secret-bearing fields; verify the persisted evidence and redaction with `tests/test_openspec_runtime_compatibility.py`.

## 4. Focused private pilot verification

- [x] 4.1 Add a disposable PostgreSQL E2E case for the authorized pilot that observes prepare/continue, propose, apply, verify and archive native workflow invocations, results and effects under OpenSpec 2.4.1; verify only with `pytest tests/test_openspec_runtime_compatibility_postgres_e2e.py -k openspec_241_private_pilot` and record unavailable real-agent evidence as NOT_VERIFIED.
- [x] 4.2 Verify the focused implementation suites only: `pytest tests/test_openspec_adapter.py tests/test_project_catalog_service.py tests/test_openspec_planning_status.py tests/test_openspec_runtime_compatibility.py tests/test_openspec_migration_preview.py`; capture the exact command, exit code, runtime identity and observed effects in the Change evidence.
