# OpenSpec Runtime Compatibility Specification

## Purpose

Garantiza que cada workspace que invoque OpenSpec conozca su runtime efectivo y pueda migrar sus integraciones oficiales de forma verificable, aislada y reversible sin ocultar conflictos.

## Requirements

### Requirement: Runtime identity is observable per workspace
El sistema SHALL observar y conservar, por workspace, la ruta efectiva de la CLI OpenSpec, su versión, la versión de Node, el agente activo y las integraciones oficiales detectadas, sin incluir secretos ni contenido sensible.

#### Scenario: Workspace reports compatible runtime
- **GIVEN** un workspace que invoca la CLI OpenSpec
- **WHEN** se ejecuta su diagnóstico de identidad
- **THEN** el resultado incluye ruta, versión de OpenSpec, versión de Node e integraciones observadas
- **AND** no expone credenciales, tokens ni logs sensibles

#### Scenario: Workspace does not meet the pinned runtime
- **GIVEN** un workspace cuya CLI o Node no cumplen las versiones fijadas
- **WHEN** se evalúa su compatibilidad
- **THEN** el workspace queda no compatible con una causa concreta
- **AND** no se declara listo ni recibe trabajo de la migración

### Requirement: OpenSpec migration preview preserves workspace state
La migración SHALL ejecutarse primero en una copia aislada y SHALL producir una previsualización oficial antes de escribir el workspace objetivo; cambios locales, historial, schemas y personalizaciones incompatibles SHALL preservarse y los conflictos SHALL bloquear la migración.

#### Scenario: Preview has no conflict
- **GIVEN** una copia aislada de Mini me o de un proyecto piloto con integración compatible
- **WHEN** se ejecuta la previsualización oficial de OpenSpec 2.4.1
- **THEN** se observa el diff esperado de la actualización
- **AND** el workspace original permanece sin cambios

#### Scenario: Preview detects a conflict
- **GIVEN** un workspace con personalizaciones, cambios abiertos o archivos incompatibles
- **WHEN** la previsualización detecta una colisión
- **THEN** la migración se bloquea con el conflicto visible
- **AND** no sobrescribe, elimina ni simula la preservación del workspace

### Requirement: Version migration remains reversible
La migración SHALL conservar una ruta explícita para volver a la versión anterior sin interrumpir runs activos ni cambiar su ejecutor, y SHALL requerir evidencia del piloto antes de cualquier migración gradual posterior.

#### Scenario: Active run is present
- **GIVEN** un workspace con un run activo
- **WHEN** se solicita la migración de OpenSpec
- **THEN** el run no se interrumpe y su ejecutor no cambia
- **AND** la migración queda diferida o bloqueada

#### Scenario: Pilot fails
- **GIVEN** un piloto privado que no completa sus gates o verificaciones
- **WHEN** se evalúa la continuación hacia los demás workspaces
- **THEN** no se inicia una migración global
- **AND** la versión anterior permanece disponible para reversión

### Requirement: Official workflow cycle is proven in a private pilot
Antes de considerar la migración lista para una ventana posterior, SHALL existir evidencia observable de un ciclo privado desechable que invoque preparar/continuar, proponer, aplicar, verificar y archivar mediante los workflows oficiales y conserve los gates existentes.

#### Scenario: Configured agent completes the pilot
- **GIVEN** un workspace piloto privado y un agente configurado con workflows oficiales compatibles
- **WHEN** se ejecuta el ciclo completo del piloto
- **THEN** se registra la invocación, resultado y efecto de cada etapa
- **AND** ningún gate de aprobación, verificación o archivo se elude

#### Scenario: Agent capability is unavailable
- **GIVEN** un agente sin un workflow oficial compatible con OpenSpec 2.4.1
- **WHEN** el piloto evalúa esa capacidad
- **THEN** el workspace queda no listo con la incompatibilidad concreta
- **AND** no se sustituye el workflow por un prompt, alias o implementación propia
