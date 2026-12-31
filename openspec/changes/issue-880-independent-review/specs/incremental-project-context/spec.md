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

Una revisión correctiva SHALL demostrar relación con una revisión completa válida mediante base, alcance, reglas, especificación, manifest y delta verificables. Una nueva SHA por sí sola no invalida la incrementalidad; faltantes o dependencias nuevas la fuerzan a revisión completa.

#### Scenario: Corrective candidate sends only changed context
- **GIVEN** la revisión anterior tiene cobertura y hallazgos estructurados verificables
- **WHEN** se revisa un candidato corregido sin cambio de alcance
- **THEN** se envían las correcciones y el contexto necesario para validar interacciones, sin duplicar artefactos íntegros innecesarios
- **AND** la cobertura del nuevo candidato se compara con el manifest anterior y se conservan los hallazgos abiertos

#### Scenario: Uncertain coverage forces full review
- **GIVEN** falta evidencia previa, cambian reglas/especificación o el diff no puede relacionarse con la cobertura anterior
- **WHEN** se solicita revisión
- **THEN** se envía una revisión completa y no se aprueba con una revisión parcial

#### Scenario: New SHA with verified relation remains incremental
- **GIVEN** el candidato corregido tiene una nueva SHA, pero conserva la misma base, alcance, reglas, especificación y cobertura manifestada
- **WHEN** el delta íntegro y la relación con la revisión completa anterior son verificables
- **THEN** se revisan cambios nuevos, hallazgos abiertos e interacciones relevantes sin reenviar contenido idéntico innecesario

#### Scenario: Incremental review cannot approve only prior findings
- **GIVEN** existe una revisión incremental válida con hallazgos anteriores
- **WHEN** se evalúa el candidato corregido
- **THEN** el revisor conserva capacidad para detectar defectos nuevos y transversales, y la coordinación no aprueba por comprobar únicamente los hallazgos previos

#### Scenario: New dependency invalidates incremental coverage
- **GIVEN** el candidato corregido introduce una dependencia o interacción no cubierta por el manifest anterior
- **WHEN** se solicita la revisión correctiva
- **THEN** se invalida la incrementalidad y se ejecuta una revisión completa

#### Scenario: All executor families retain the same contract
- **WHEN** la revisión usa Codex nativo, Antigravity nativo u OpenCode con cualquier proveedor habilitado
- **THEN** conserva el mismo contexto mínimo, independencia, aislamiento read-only, cobertura y trazabilidad, aunque cambie el transporte o la evidencia específica del ejecutor
