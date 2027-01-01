# Spec Delta

## ADDED Requirements

### Requirement: PWA state converges from authoritative snapshots and events

La PWA SHALL combinar snapshots de PostgreSQL proyectados por la API con eventos SSE reales, preservar la identidad por proyecto/run y descartar respuestas obsoletas sin requerir recarga manual.

#### Scenario: External transition updates the dashboard automatically
- **GIVEN** otro proceso persiste una transición de run o proyecto y publica el aviso real
- **WHEN** el navegador recibe el evento SSE
- **THEN** las tarjetas, barras, «Trabajo actual» y estado del run muestran la transición coherente sin recargar la página

#### Scenario: Reconnection converges without regression
- **GIVEN** el navegador pierde y restablece SSE durante una transición
- **WHEN** obtiene un snapshot de reconciliación y eventos posteriores
- **THEN** converge al estado durable más reciente, no retrocede por una respuesta vieja y conserva la separación entre proyectos

### Requirement: Reactive refresh latency and failures are measurable

El transporte de estado SHALL registrar timestamps sanitizados de commit, NOTIFY, SSE y actualización DOM cuando estén disponibles, y SHALL mostrar error o stale honesto sin inventar progreso.

#### Scenario: LAN update meets the measured target
- **GIVEN** una transición de estado ocurre en el entorno LAN autorizado
- **WHEN** se mide el recorrido desde commit hasta DOM
- **THEN** se reportan p50, p95 y condiciones de la medición, verificando el objetivo comprometido de p95 ≤2 s sin presentarlo como garantía universal

#### Scenario: Unavailable transport is visible and recoverable
- **GIVEN** SSE, API o una consulta de estado falla
- **WHEN** la PWA actualiza su estado de conectividad
- **THEN** muestra stale/error de forma visible, conserva el último snapshot válido y reintenta la reconciliación según el mecanismo existente sin polling global a ciegas

### Requirement: Snapshot and event ordering is monotonic per project and run

La PWA SHALL ordenar snapshots y eventos por una versión o secuencia durable asociada a la identidad de proyecto/run, no por reloj del cliente, posición de array o igualdad de IDs aislada.

#### Scenario: Older response cannot regress a newer run
- **GIVEN** una respuesta o evento posterior ya actualizó un proyecto/run
- **WHEN** llega una respuesta anterior o sin versión durable suficiente
- **THEN** se descarta o se marca no autoritativa y la vista conserva el estado más reciente conocido sin atribuir progreso ficticio

#### Scenario: Reconnection uses the authoritative snapshot before events
- **GIVEN** SSE se desconecta durante varias transiciones
- **WHEN** se restablece la conexión
- **THEN** la PWA aplica primero un snapshot scoped autoritativo y después solo eventos compatibles con su versión, manteniendo separados los proyectos
