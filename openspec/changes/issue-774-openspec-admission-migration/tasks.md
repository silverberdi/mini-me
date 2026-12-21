# Tasks

## 1. Admission and capability boundary

- [x] 1.1 Update `ProjectCatalogService` profile/admission validation so legacy/missing OpenSpec or isolated Node evidence is reported as a capability status rather than rejecting valid Brownfield registration; verify with focused cases in `tests/test_project_catalog_service.py` and `tests/test_project_f2_configuration_models.py`.
- [x] 1.2 Separate application Node observations from the OpenSpec workspace runtime in `OpenSpecAdapter` and the project capability payload; verify with targeted compatible, legacy, missing-Node, and no-integration cases in `tests/test_openspec_runtime_compatibility.py` and `tests/test_openspec_adapter.py`.
- [x] 1.3 Preserve fail-closed workflow preflight for operations that actually require OpenSpec, including missing/incompatible isolated runtime and incomplete official integrations; verify only the affected adapter/catalog tests and the named readiness scenarios.

## 2. Official preparation disposition

- [x] 2.1 Add the explicit approve/leave-pending preparation contract to the existing onboarding/API path, reusing #762 preview, evidence, idempotency, and repository-safety capabilities; verify with focused API/service cases in `tests/test_project_f2_configuration_models.py`, `tests/test_openspec_migration_preview.py`, and the relevant onboarding test file.
- [ ] 2.2 Ensure approved preparation uses a dedicated review branch/PR identity while leaving main, approved context, and lifecycle execution unchanged until observed merge; verify branch/base/head evidence and no merge/run/deploy side effects in the named onboarding/API tests.
- [ ] 2.3 Ensure pending, conflict, and unknown external outcomes remain truthful and do not force overwrite or repeat uncertain effects; verify preserved workspace and structured reasons in `tests/test_openspec_migration_preview.py` and the focused onboarding tests.

## 3. UI/API and private E2E proof

- [x] 3.1 Expose sanitized separated runtime/preparation state through the project API and render it in `frontend/src/app/features/proyectos/proyectos.component.ts`; verify the targeted project API contract and the project-view component/browser spec only.
- [ ] 3.2 Add and run one private browser/API E2E spec covering a Node legacy project and a project without OpenSpec integration: register/list/detail, see the pending reason, choose approve or leave pending, and observe only the permitted branch/PR preparation with no run, merge, deploy, or ticket execution; verify with the exact new spec command and its captured invocation/result/effects.
- [ ] 3.3 Run the Change-scoped focused tests and the private E2E spec, recording commands, exit codes, observed responses, and side effects; do not run an unscoped repository-wide suite.

## Deferred verification

The native Verify artifact and the private browser/API E2E execution are deferred until
the project provides an OpenSpec schema/CLI with a Verify step and an isolated browser
environment with the required frontend dependencies. These tasks remain intentionally
unchecked; deferral is not acceptance of the implementation or evidence of completion.
