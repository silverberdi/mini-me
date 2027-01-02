# Spec Delta

## ADDED Requirements

### Requirement: Publicación informativa de propuesta validada
Tras la validación estricta, el sistema SHALL publicar solo los artefactos documentales autorizados del Change en la rama dedicada y SHALL verificar repositorio, rama y SHA remoto antes de continuar.

#### Scenario: Propuesta validada visible en GitHub
- **GIVEN** un run tiene proposal, design, specs y tasks completos y validados en su worktree dedicado
- **WHEN** termina Propose
- **THEN** GitHub muestra esos artefactos en la rama del Request mediante un commit trazable
- **AND** la identidad del repositorio, rama y SHA publicado queda verificada
- **AND** el ciclo continúa por la revisión existente sin crear un gate humano adicional

#### Scenario: La publicación excluye trabajo de Apply
- **GIVEN** el worktree contiene artefactos de propuesta y cambios de código posteriores
- **WHEN** se ejecuta la publicación informativa
- **THEN** el commit publicado contiene únicamente los artefactos autorizados de la propuesta
- **AND** no contiene código, secretos, logs ni cambios ajenos
- **AND** no crea un PR obligatorio, no fusiona y no despliega

### Requirement: Resultado de publicación observable y fail-closed
El sistema SHALL registrar el resultado real de publicación y SHALL conservar el Change sin afirmar éxito cuando la verificación remota sea fallida, ambigua o divergente.

#### Scenario: Reintento reconoce una publicación confirmada
- **GIVEN** una respuesta de red fue ambigua después de solicitar la publicación
- **WHEN** el sistema reconcilia la referencia remota usando la identidad durable del Change y SHA
- **THEN** reconoce la publicación ya confirmada sin crear otro commit
- **AND** registra la evidencia observada y continúa una sola vez

#### Scenario: Divergencia remota bloquea sin sobreescribir
- **GIVEN** la rama remota apunta a una cabecera ajena o divergente
- **WHEN** se reconcilia la publicación
- **THEN** el sistema registra la divergencia real y permanece fail-closed
- **AND** no hace force push, no sobreescribe la rama y no inventa una publicación exitosa

### Requirement: Actualización idempotente de propuesta publicada
Cuando Update o Continue modifica y vuelve a validar una propuesta publicada, el sistema SHALL publicar la nueva versión con trazabilidad al SHA anterior sin duplicar commits ni perder identidad.

#### Scenario: Nueva versión publicada una sola vez
- **GIVEN** una propuesta propia ya publicada y una actualización validada de sus artefactos
- **WHEN** el workflow autorizado finaliza
- **THEN** la nueva versión queda publicada en la misma rama con un SHA verificable descendiente
- **AND** repetir la reconciliación reconoce ese SHA sin duplicar la publicación
