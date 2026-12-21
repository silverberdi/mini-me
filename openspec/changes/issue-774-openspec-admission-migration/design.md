# Design

## Context and current boundary

Issue #762 added the effective OpenSpec/Node probe and official integration inspection to `OpenSpecAdapter`, and made `ProjectCatalogService.validate_project_profiles` fail when the observed runtime is not compatible. That is correct for dispatching a native OpenSpec workflow but too broad for Brownfield project admission: the API currently validates profiles before `ProjectService` persists the project, and onboarding then checks the repository/OpenSpec context. A project with a legacy Node app or no OpenSpec integration therefore cannot be registered even though it can be catalogued and reviewed.

The relevant existing surfaces are:

- `src/minime/adapters/openspec.py`: `inspect_cli`, official integration discovery/inspection, preview, rollback, and allowlisted runtime evidence from #762.
- `src/minime/services/project_catalog_service.py`: catalog projection and `validate_project_profiles`, including the current unconditional runtime gate for OpenSpec-backed agents.
- `src/minime/services/project_onboarding_service.py` and `src/minime/services/project_service.py`: repository binding, onboarding status/reasons, and persistence/continuity.
- `src/minime/api/app.py` plus `frontend/src/app/features/proyectos/proyectos.component.ts`: project registration, list/detail payloads, and operator controls.
- Focused tests already covering the relevant contracts: `tests/test_project_catalog_service.py`, `tests/test_openspec_adapter.py`, `tests/test_openspec_runtime_compatibility.py`, `tests/test_openspec_migration_preview.py`, `tests/test_project_f2_configuration_models.py`, and `tests/test_openspec_project_setup.py`.

The #762 capabilities to reuse are the official runtime probe, integration inspection, dry-run preview, hash-guarded rollback, allowlisted event evidence, and idempotent handling of an existing Change. No replacement OpenSpec generator, prompt, merger, or verifier is introduced.

## Proposed separation

1. Keep a read-only project capability projection that records the observed OpenSpec CLI and its isolated Node runtime as diagnostic evidence. The application’s own Node/toolchain facts remain a separate field and never satisfy the OpenSpec runtime contract.
2. Split validation into two decisions without adding a duplicate queue or a new operational state machine:
   - project admission validates identity, repository safety, provider connections, and role/profile shape;
   - workflow readiness validates the isolated OpenSpec runtime, official integrations, selected workflow, strict Change artifacts, and any remote Issue binding immediately before dispatch.
3. Represent an old/missing OpenSpec capability in existing truthful onboarding/readiness payloads as pending or unavailable with a stable reason. Do not mark the project `PREPARED` or `READY_FOR_WORK` merely because it was persisted.
4. Reuse the existing official preview/evidence path for an explicit preparation suggestion. “Approve” authorizes only the native preparation on a dedicated review branch and a queryable PR; “leave pending” stores no semantic artifact and performs no external mutation. PR creation is not merge evidence, and neither choice starts runs, deployment, or ticket execution.
5. Preserve fail-closed behavior for unsafe repository binding, conflicting customized integration files, unknown provider results, missing official workflows, and any Change that actually requires OpenSpec.

## Data and API shape

Use the existing project payload/onboarding checkpoint and runtime evidence mechanisms rather than new database entities. Extend the public projection only with separated, sanitized capability/preparation fields needed by the UI: application runtime facts (if already observed), isolated OpenSpec runtime facts, capability status/reason, and an explicit pending/approved preparation disposition. Persist only the minimum branch/base/head/PR identity if official preparation is approved, following existing onboarding continuity rules. No secrets, ZIP bytes, duplicate ticket queue, or runtime state inside OpenSpec files are added.

## UI and private verification

The Proyectos view will show the project as registered and usable for configuration, distinguish “OpenSpec preparation pending/unavailable” from repository failure, and offer approve/leave-pending choices only where the API exposes the corresponding operation. It must not show a successful mutation when the operator leaves preparation pending or when an external result is unknown.

The implementation/verification stage will use two private fixtures: (a) a project whose application is Node legacy and whose isolated OpenSpec runtime is old or absent, and (b) a project with no OpenSpec integration. The focused API and browser checks will prove registration/list/detail, visible pending reason, approve/defer behavior, branch/PR identity when approval is accepted, and absence of agent run, merge, deploy, or ticket execution. Tests will be limited to the files/specs named by this Change; no repository-wide suite is declared.

## Open questions

None that change the requested behavior. The exact existing API field names and the official preparation command/skill remain implementation details to be resolved by the native OpenSpec workflow and current adapter contracts; they must not create a new non-native workflow.
