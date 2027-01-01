# Spec Delta

## ADDED Requirements

### Requirement: PostgreSQL connection lifecycle is observable and bounded

El runtime SHALL exponer métricas sanitizadas por proceso de checkout, checkin, duración de transacción, espera, overflow, timeout y conexiones `idle in transaction`, sin revelar URLs, credenciales ni datos de negocio.

#### Scenario: Pool evidence distinguishes checkout from external latency
- **GIVEN** una solicitud contiene SQL y espera de red o proveedor
- **WHEN** se registra su evidencia operacional
- **THEN** se distinguen duración SQL, espera de checkout, espera externa y latencia total, sin atribuir saturación sin evidencia

#### Scenario: Cancellation leaves no retained transaction
- **GIVEN** una solicitud se cancela durante SQL o trabajo externo
- **WHEN** termina la limpieza del request o worker
- **THEN** la conexión vuelve al pool o se descarta de forma observable y no queda una transacción abierta en el proceso

### Requirement: Post-commit wake-up and listener recovery remain authoritative

El wake-up SHALL emitirse solo tras commit desde el límite durable existente; el listener dedicado SHALL reconectar y reconciliar desde PostgreSQL cuando pierda, duplique o agrupe avisos, sin crear otra cola o fuente de verdad.

#### Scenario: Committed transition reaches the reactive transport
- **GIVEN** una transición durable se confirma en PostgreSQL
- **WHEN** el listener recibe el aviso post-commit
- **THEN** publica el evento vigente una vez y las proyecciones pueden converger al estado persistido

#### Scenario: Lost notification is recovered from durable state
- **GIVEN** el listener se desconecta o recibe un aviso obsoleto, duplicado o agrupado
- **WHEN** reconecta o ejecuta su ciclo normal
- **THEN** relee PostgreSQL, recupera el trabajo/estado pendiente y no depende del aviso como registro durable
