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
