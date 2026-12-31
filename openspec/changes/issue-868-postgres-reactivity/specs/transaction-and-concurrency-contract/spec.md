# Spec Delta

## ADDED Requirements

### Requirement: External work does not retain database checkout

Una operación SHALL cerrar o devolver su conexión y transacción después de persistir cada unidad necesaria, antes de esperar GitHub, Git, CLI, modelo, red, retry, timeout o cancelación.

#### Scenario: Slow external work releases the connection
- **GIVEN** una operación persiste una transición y después espera un servicio externo lento
- **WHEN** comienza la espera externa
- **THEN** la transacción de persistencia ya terminó y el checkout SQL está disponible para lecturas y comandos de estado

#### Scenario: Failure and cancellation restore the pool
- **GIVEN** el trabajo externo termina con éxito, excepción, timeout o cancelación
- **WHEN** la operación completa su manejo de resultado
- **THEN** la sesión, transacción y checkout se liberan exactamente una vez sin ocultar el error ni dejar una transacción `idle in transaction`

### Requirement: Process boundaries preserve event-loop responsiveness

Las rutas async y sus dependencias SHALL evitar I/O bloqueante no acotado y SHALL mantener fuera de la transacción las esperas externas; una excepción SHALL conservar la autoridad durable y el diagnóstico observable.

#### Scenario: State query remains responsive during worker wait
- **GIVEN** un worker espera un CLI, modelo o servicio externo
- **WHEN** otro proceso consulta estado durable del run o proyecto
- **THEN** la consulta no espera la finalización externa ni hereda su conexión, lock o bloqueo de event loop

#### Scenario: Command retry does not replay an external effect
- **GIVEN** falla la persistencia después de un efecto externo potencial
- **WHEN** el sistema recupera el comando
- **THEN** reconcilia la identidad y el resultado antes de reintentar, conservando las garantías existentes de no duplicación

#### Scenario: Review boundary split preserves durable review identity
- **GIVEN** una revisión independiente tiene identidad por run, etapa, candidato/base, generación, ronda, partición e intento, además de reserva, claim/fence o resultado durable
- **WHEN** se separa la persistencia de la espera externa o se recupera una caída
- **THEN** se conserva la misma identidad y evidencia, se adopta el resultado válido una sola vez y no se redespacha una solicitud confirmada o ambigua
