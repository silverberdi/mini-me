# Spec Delta

## ADDED Requirements

### Requirement: Publicación bajo identidad GitHub App vinculada
La publicación de artefactos de propuesta SHALL ejecutarse mediante la identidad de instalación GitHub App del ProjectBinding y SHALL verificar el repositorio y la rama antes de mutar la referencia remota.

#### Scenario: Identidad vinculada publica en el repositorio correcto
- **GIVEN** el ProjectBinding identifica repositorio, Issue, rama del Request e instalación GitHub App
- **WHEN** se solicita publicar una propuesta validada
- **THEN** la operación usa esa identidad autenticada y el repositorio exacto del binding
- **AND** verifica el SHA remoto resultante antes de registrar éxito
- **AND** ningún secreto, token o permiso Git se entrega al agente

#### Scenario: Identidad o repositorio no coinciden
- **GIVEN** la respuesta autenticada no corresponde al repositorio, instalación o rama durable
- **WHEN** se verifica la publicación
- **THEN** la operación falla cerrada con una contradicción estructurada
- **AND** no crea ni modifica otra rama o candidato

### Requirement: Idempotencia y reconciliación de publicación remota
La integración SHALL reservar una identidad durable de publicación y SHALL reconciliar estados confirmados, no observables y divergentes sin repetir mutaciones inciertas.

#### Scenario: Reintento tras respuesta ambigua
- **GIVEN** la solicitud de publicación no produjo una respuesta concluyente
- **WHEN** el sistema consulta la referencia bajo la identidad reservada
- **THEN** adopta el SHA exacto si ya está confirmado
- **AND** no repite el commit ni crea una segunda publicación

#### Scenario: GitHub no observable
- **GIVEN** GitHub devuelve error de red, rate limit o error transitorio durante publicación o verificación
- **WHEN** termina el intento
- **THEN** el sistema registra el resultado como no observable con su evidencia
- **AND** conserva el estado durable y no lo marca como publicado hasta confirmación posterior
