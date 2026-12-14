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
