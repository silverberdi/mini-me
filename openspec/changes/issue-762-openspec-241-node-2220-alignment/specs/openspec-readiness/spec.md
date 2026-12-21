# Spec Delta

## ADDED Requirements

### Requirement: Readiness includes effective OpenSpec runtime evidence
La evaluación de readiness SHALL exigir evidencia del runtime efectivo de OpenSpec y Node del workspace, además de la identidad remota, completitud de artefactos y validación estricta ya existentes.

#### Scenario: Compatible workspace becomes ready
- **GIVEN** un Change con Issue remoto verificado, artefactos completos y validación estricta satisfactoria
- **WHEN** el workspace reporta OpenSpec 2.4.1, Node compatible e integraciones oficiales verificadas
- **THEN** el resultado puede marcarlo READY
- **AND** conserva las razones y evidencias estructurales de readiness existentes

#### Scenario: Runtime evidence is missing or incompatible
- **GIVEN** un Change cuyos artefactos son completos pero falta la identidad efectiva de CLI/Node o no cumple la versión fijada
- **WHEN** se evalúa readiness
- **THEN** el resultado es NOT_READY
- **AND** identifica la ausencia o incompatibilidad concreta sin convertir la mera presencia de archivos en readiness

### Requirement: Runtime diagnostics remain non-mutating
La observación de versión, ruta de CLI, Node e integraciones SHALL ser de solo lectura y SHALL NOT escribir estado mutable de runtime en los artefactos OpenSpec ni alterar el workspace inspeccionado.

#### Scenario: Diagnostic observes an existing workspace
- **GIVEN** un workspace con un Change activo
- **WHEN** se solicita su diagnóstico de compatibilidad
- **THEN** se expone evidencia estructurada sin modificar proposal, specs, design, tasks ni archivos de integración
