# Spec Delta

## ADDED Requirements

### Requirement: Independent review uses minimum sufficient context

Una revisión independiente SHALL recibir el contexto necesario para su función: issue y aceptación, artefactos OpenSpec y reglas aplicables para propuesta; base/candidato, diff relevante, especificación, pruebas y dependencias pertinentes para código. El revisor SHALL conservar acceso read-only para consultar contexto adicional bajo demanda.

#### Scenario: Initial proposal review is complete
- **WHEN** se revisa una propuesta de un candidato nuevo
- **THEN** el paquete incluye los artefactos y reglas pertinentes, sin archivos ajenos al proyecto ni contenido redundante no justificado

#### Scenario: Initial code review preserves coverage
- **WHEN** se revisa un candidato nuevo con diff particionado
- **THEN** todas las rutas y hunks relevantes están representados, la cobertura se verifica y el revisor puede consultar dependencias necesarias

### Requirement: Corrective review is incremental without weakening independence

Cuando existe una revisión verificable anterior para el mismo alcance, una revisión correctiva SHALL transportar hallazgos pendientes, decisiones autorizadas, cambios nuevos y referencias verificables, y no SHALL reenviar artefactos o historial idénticos salvo que la cobertura no pueda garantizarse. Si cambia el alcance, la base, las reglas, la especificación o la evidencia, SHALL ejecutarse una revisión completa.

#### Scenario: Corrective candidate sends only changed context
- **GIVEN** la revisión anterior tiene cobertura y hallazgos estructurados verificables
- **WHEN** se revisa un candidato corregido sin cambio de alcance
- **THEN** se envían las correcciones y el contexto necesario para validar interacciones, sin duplicar artefactos íntegros innecesarios

#### Scenario: Uncertain coverage forces full review
- **GIVEN** falta evidencia previa, cambian reglas/especificación o el diff no puede relacionarse con la cobertura anterior
- **WHEN** se solicita revisión
- **THEN** se envía una revisión completa y no se aprueba con una revisión parcial

#### Scenario: All executor families retain the same contract
- **WHEN** la revisión usa Codex nativo, Antigravity nativo u OpenCode con cualquier proveedor habilitado
- **THEN** conserva el mismo contexto mínimo, independencia, aislamiento read-only, cobertura y trazabilidad, aunque cambie el transporte o la evidencia específica del ejecutor
