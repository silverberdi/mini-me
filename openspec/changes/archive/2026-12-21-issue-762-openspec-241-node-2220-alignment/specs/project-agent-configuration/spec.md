# Spec Delta

## ADDED Requirements

### Requirement: Agent catalog binds native workflows to observed OpenSpec version
El catálogo de agentes SHALL asociar cada workflow y skill oficial a la versión OpenSpec observada en el workspace y SHALL exponer solo combinaciones verificadas para el rol, proveedor, modelo y harness configurados.

#### Scenario: Native workflow is compatible
- **GIVEN** un agente con una CLI disponible y un conjunto oficial de integraciones observado bajo OpenSpec 2.4.1
- **WHEN** se consulta el catálogo para un rol
- **THEN** se muestran únicamente workflows, skills, transporte, proveedor, modelo y harness verificables para ese rol
- **AND** la identidad del proveedor no se confunde con la del modelo o ejecutor

#### Scenario: Workflow path or command changed
- **GIVEN** un agente cuyos paths o comandos corresponden a una versión anterior de OpenSpec
- **WHEN** se valida su perfil contra la versión efectiva instalada
- **THEN** el perfil queda bloqueado como incompatible
- **AND** mini me no inventa un alias, prompt o comando sustituto

### Requirement: Capability migration is idempotent and conflict-safe
La preparación de integraciones oficiales SHALL reutilizar recursos compatibles, conservar personalizaciones y detenerse ante conflictos; repetir la observación o preparación no SHALL duplicar ni sobrescribir recursos no autorizados.

#### Scenario: Existing compatible integration is reused
- **GIVEN** un workspace que ya contiene una integración oficial compatible con OpenSpec 2.4.1
- **WHEN** se repite la preparación
- **THEN** la integración se verifica y reutiliza
- **AND** no se crean duplicados ni se pierde historial

#### Scenario: Existing customization conflicts
- **GIVEN** una personalización que no puede reconciliarse de forma segura con la integración oficial
- **WHEN** se prepara la migración
- **THEN** la personalización se conserva y el workspace queda bloqueado con evidencia del conflicto
- **AND** no se aplica `--force` ni se declara compatibilidad
