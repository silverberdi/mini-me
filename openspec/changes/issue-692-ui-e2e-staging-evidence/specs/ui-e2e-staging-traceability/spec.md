# ui-e2e-staging-traceability Specification

## Purpose
Garantizar que todo Change OpenSpec que modifique interfaz de usuario incluya pruebas E2E representativas desde la UI real conectadas a `npm run test:e2e:staging` en proyectos con ambiente de pruebas, y que el cierre remoto del Issue conserve la trazabilidad del SHA y resultado de staging.

## ADDED Requirements

### Requirement: Criterios obligatorios de E2E de UI en la skill canónica
La skill `minime-real-e2e-proof` MUST definir los criterios verificables para Changes que modifiquen interfaz: interacción real por UI sin sustituir acciones de usuario por llamadas internas, separación de combinaciones extensas en unitarias/integración, ejecución local pre-PR1 sin simular staging, y conexión obligatoria a `npm run test:e2e:staging` cuando `deployment_preview.enabled` sea verdadero.

#### Scenario: Change de UI en proyecto con staging configurado
- **WHEN** `Verify` audita un Change que modifica interfaz en un proyecto con `deployment_preview.enabled = true`
- **THEN** la guía exige recorrido real por UI, soporte de URL de staging por variable de entorno y conexión al entrypoint `npm run test:e2e:staging`, sin aceptar un smoke genérico como sustituto

### Requirement: Trazabilidad de evidencia post-PR1 en el cierre remoto del Issue
Cuando un Run con `deployment_preview` habilitado complete `POST_PR1_E2E_PENDING`, `DOC_CLOSING` y fusione PR2, el comentario de cierre remoto del Issue MUST incluir el `check_name`, la `conclusion`, el `sha` verificado y el `url` registrados en `post_pr1_e2e_evidence`.

#### Scenario: Cierre remoto con post_pr1_e2e_evidence presente
- **WHEN** `NativeOrchestrationCoordinator` cierra el Issue remoto tras fusionar PR2 y `stop_details.post_pr1_e2e_evidence` contiene `sha`, `check_name`, `conclusion` y `url`
- **THEN** el comentario enviado a `ticket_adapter.close_issue` incluye el `check_name`, `conclusion`, `sha` y `url` sin omitir ni alterar el formato existente para proyectos sin `post_pr1_e2e_evidence`
