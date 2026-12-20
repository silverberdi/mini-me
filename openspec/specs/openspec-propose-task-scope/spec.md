# openspec-propose-task-scope Specification

## Purpose
TBD - created by archiving change issue-697-tasks-no-post-apply-stages. Update Purpose after archive.

## Requirements

### Requirement: `tasks.md` MUST scope checkboxes to `Apply` and `Verify` pre-PR work
La etapa `PROPOSING` y las skills canónicas de propuesta OpenSpec SHALL restringir las tareas de `tasks.md` exclusivamente a trabajo implementable y verificable antes del PR1 (`Apply` y `Verify`), prohibiendo incluir etapas posteriores del orquestador (`CODE_REVIEW`, creación/merge de `PR1`, ejecución o espera post-merge de `POST_PR1_E2E_PENDING` y `DOC_CLOSING` / `doc-close`).

#### Scenario: Cambio UI con ambiente de staging
- **WHEN** `PROPOSING` genera `tasks.md` para un Issue con UI y proyecto con staging (`deployment_preview.enabled = true`)
- **THEN** `tasks.md` MAY incluir la preparación de la E2E para staging (variable de entorno y conexión dentro de `npm run test:e2e:staging`) y su ejecución local pre-PR
- **AND** `tasks.md` SHALL NOT incluir checkboxes para ejecutar `CODE_REVIEW`, crear/fusionar `PR1`, esperar `POST_PR1_E2E_PENDING` o ejecutar `doc-close`.

#### Scenario: Instrucción al agente en `PROPOSING`
- **WHEN** `NativeOrchestrationCoordinator` construye el prompt de `PROPOSING`
- **THEN** el prompt SHALL incluir explícitamente la restricción de que `tasks.md` no contenga etapas posteriores a `Verify` (`CODE_REVIEW`, `PR1`, `POST_PR1_E2E_PENDING`, `DOC_CLOSING`).

### Requirement: Propose rejects unscoped full-repository test suites in tasks.md
During `PROPOSE` (including `UPDATE` / `CONTINUE` of planning artifacts), the system SHALL instruct the thinker to scope `tasks.md` verification and E2E tasks strictly to the test files/specs relevant to the Change, and SHALL deterministically reject `tasks.md` entries that command unscoped repository-wide suites (such as `npm run test`, `npm test`, `npm run test:e2e`, or bare `pytest` without a target path/filter).

#### Scenario: Propose rejects tasks.md with global npm run test:e2e
- **GIVEN** a `tasks.md` generated during `PROPOSE` contains a task commanding `npm run test:e2e` or `npm run test` without scoping to the Change's spec files
- **WHEN** `PROPOSE` validates the resulting `tasks.md`
- **THEN** the validation rejects `tasks.md` with a specific scope-violation diagnostic
- **AND** does not advance the change to `READY TO APPLY` with an unscoped full-repository regression task.

#### Scenario: Propose accepts Change-scoped test and E2E commands
- **GIVEN** a `tasks.md` whose verification tasks target specific Change files (e.g., `node --test tests/request-254-official-footer-logo-e2e.test.js` or `pytest tests/test_pr1_conflict_recovery.py`)
- **WHEN** `PROPOSE` validates `tasks.md`
- **THEN** the task scope check passes.
