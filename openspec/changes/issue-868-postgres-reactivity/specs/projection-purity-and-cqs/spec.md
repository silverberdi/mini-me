# Spec Delta

## ADDED Requirements

### Requirement: Durable state projections do not wait for remote enrichment

Una consulta de proyectos, runs, backlog o dashboard SHALL devolver el estado durable disponible sin esperar GitHub, proveedores, cuotas, telemetría o descubrimiento remoto; esas partes deberán mostrar carga, error o no disponibilidad honestos.

#### Scenario: Dashboard state is available while GitHub is slow
- **GIVEN** GitHub o un proveedor externo no responde dentro del tiempo de la consulta
- **WHEN** se solicita el dashboard o el estado actual
- **THEN** proyectos, runs y transiciones persistidas se muestran sin bloquearse por el servicio externo y el enriquecimiento indica su estado no disponible

#### Scenario: Projection performs no transitive mutation
- **GIVEN** se consulta una proyección durante una transición o reconexión
- **WHEN** se construye la respuesta
- **THEN** no se escriben estados, sesiones, eventos, locks de escritura ni commits como efecto transitive de la lectura

### Requirement: State reads use bounded and independent database work

Las lecturas de estado SHALL usar transacciones cortas y consultas acotadas, sin retener una conexión mientras coordinan otras lecturas o esperan respuestas externas.

#### Scenario: Concurrent state reads remain available during active run
- **GIVEN** un run activo ejecuta trabajo lento en otro proceso
- **WHEN** se consultan proyectos, runs y transiciones concurrentemente
- **THEN** las lecturas conservan latencia y consistencia observables sin esperar el checkout del worker

#### Scenario: Slow enrichment cannot exhaust the state path
- **GIVEN** una consulta solicita datos remotos adicionales
- **WHEN** el enriquecimiento demora o falla
- **THEN** el checkout usado para el estado base se libera y no se abre una cascada ilimitada de sesiones o consultas

### Requirement: Remote backlog authority is not replaced by stale projection

GitHub SHALL continuar siendo la autoridad de solicitudes y backlog; PostgreSQL SHALL proyectar el estado operativo sin convertir una respuesta remota cacheada en una cola o verdad permanente.

#### Scenario: Backlog enrichment is unavailable
- **GIVEN** GitHub no responde o devuelve un error durante la carga del dashboard
- **WHEN** se proyectan proyectos y runs
- **THEN** el estado operativo durable permanece visible, el backlog se marca `loading`/`error`/`stale` y no se inventan solicitudes ni se selecciona trabajo desde una copia obsoleta
