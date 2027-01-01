# PostgreSQL Durable State Specification

## Purpose
Provide PostgreSQL-backed durable operational state, versioned schema evolution, and restart-safe evidence for mini me.

## Requirements

### Requirement: PostgreSQL is the runtime state store
The system SHALL use PostgreSQL as the operational persistence engine, SHALL NOT require SQLite for normal or development runtime behavior, and SHALL isolate the canonical operational database from candidate test execution by ensuring deterministic test suites cannot accidentally inherit canonical database credentials or execute destructive operations against non-disposable targets.

#### Scenario: mini me starts with valid PostgreSQL configuration
- **GIVEN** a valid PostgreSQL connection is configured
- **WHEN** mini me starts its persistence layer
- **THEN** operational state is stored in PostgreSQL
- **AND** no SQLite runtime database is required.

#### Scenario: Destructive tests target only explicitly disposable database
- **GIVEN** candidate test execution runs deterministic project checks or pytest
- **WHEN** tests perform schema mutations, resets, or destructive PostgreSQL assertions
- **THEN** the test environment SHALL require an explicitly isolated disposable database and verified expected database name
- **AND** the execution SHALL fail closed immediately if pointed at the canonical operational database URL.

### Requirement: Versioned schema evolution

The system SHALL evolve the operational schema through versioned Alembic migrations, SHALL verify physical table and column invariants in PostgreSQL derived from canonical SQLAlchemy metadata before admitting orchestration runs, failing closed with `SCHEMA_INVARIANT_VIOLATION` if migration version matches head but required application tables or required columns (including `reviews.is_mixed_authorship`) are absent, without performing automatic database repairs, and SHALL retire unused historical tables, columns, or relations only through reversible Alembic migrations. Retiring tables or schema elements SHALL require verified zero-consumer evidence from active UI and coordination paths, SHALL preserve or export historical data where required, and SHALL NOT execute destructive operations or schema modifications against production databases.

#### Scenario: Database schema is behind the application version
- **GIVEN** a PostgreSQL database whose schema is behind the required revision
- **WHEN** the migration command is executed
- **THEN** Alembic applies the versioned migrations to the required revision.

#### Scenario: Migration head present with missing application table fails admission
- **GIVEN** a PostgreSQL database where `alembic_version` is marked at head revision but one or more required application tables do not physically exist
- **WHEN** autonomous change admission or persistence preflight executes
- **THEN** the system SHALL fail closed, refuse admission with structured error `SCHEMA_INVARIANT_VIOLATION`, and NOT attempt automatic destructive schema repair.

#### Scenario: Migration head present with missing required column fails admission
- **GIVEN** a PostgreSQL database where `alembic_version` is marked at head revision and tables exist, but a required column (such as `reviews.is_mixed_authorship`) is missing from the physical schema
- **WHEN** autonomous change admission or persistence preflight executes
- **THEN** the system SHALL fail closed, refuse admission with structured error `SCHEMA_INVARIANT_VIOLATION`, and NOT attempt automatic schema repair.

#### Scenario: Valid physical schema passes preflight
- **GIVEN** a PostgreSQL database where `alembic_version` matches the expected head revision and all required tables and columns are physically verified
- **WHEN** autonomous change admission or persistence preflight executes
- **THEN** the physical schema invariant check passes and admission proceeds.

#### Scenario: Unused table or column retirement via Alembic migration
- **GIVEN** a table, column, or relation identified as orphan with zero active readers, writers, or UI consumers
- **WHEN** the schema retirement migration is applied
- **THEN** Alembic applies the versioned downgrade-safe migration
- **AND** canonical SQLAlchemy metadata is updated to remove the retired model
- **AND** the physical schema invariant check matches the updated canonical metadata head.

#### Scenario: Production isolation during schema retirement
- **GIVEN** a candidate change retiring orphaned persistence structures
- **WHEN** tests, checks, or migrations are executed during change verification
- **THEN** execution SHALL target only isolated, disposable databases
- **AND** the operation SHALL fail closed if pointed at the production database environment.

### Requirement: Durable current state and event evidence
The system SHALL persist externally meaningful current state and corresponding auditable event evidence so daemon restart does not forget registered or discovered work.

#### Scenario: Daemon restarts
- **GIVEN** a registered project and discovered change were committed
- **WHEN** the daemon process restarts
- **THEN** the project/change and their last durable state remain visible
- **AND** the corresponding event evidence remains queryable.

### Requirement: Scheduler wake-up publication shares the durable transaction boundary
The PostgreSQL wake-up mechanism SHALL reuse the existing durable transaction boundary and notification channel, SHALL deliver a notification only after commit, and SHALL NOT introduce a second durable queue, work table, workflow engine, or source of truth. Durable PostgreSQL state and existing event evidence SHALL remain authoritative for reconciliation.

#### Scenario: Commit delivers a wake-up without a second durable entity
- **GIVEN** a transaction records an action that may make Scheduler work eligible
- **WHEN** the transaction commits successfully
- **THEN** a wake-up notification associated with that action becomes deliverable
- **AND** no additional durable queue row or work table is created.

#### Scenario: Rollback cannot advertise durable work
- **GIVEN** the transaction recording the action is rolled back
- **WHEN** listeners observe the PostgreSQL notification channel
- **THEN** they SHALL receive no valid post-commit wake-up for that rolled-back action
- **AND** reconciliation SHALL rely only on durable state.

#### Scenario: Lost or duplicated notifications are recoverable
- **GIVEN** a listener disconnects or receives duplicate, stale, or grouped notifications
- **WHEN** the Scheduler next starts, reconnects, or performs its periodic poll
- **THEN** it SHALL reconcile pending durable state
- **AND** the notification history SHALL not be required as a durable work record.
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
