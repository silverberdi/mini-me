# transaction-and-concurrency-contract Specification

## Purpose

Establish a process-independent, PostgreSQL-authoritative transaction and concurrency model for command execution so concurrent admission and command mutations cannot create duplicate active execution, violate configured concurrency limits, replay external side effects, or overwrite newer durable state.

## Requirements

### Requirement: Process-Independent Fresh Scheduler Admission Serialization
The scheduler service SHALL provide process-independent, database-authoritative fresh admission. Ordinary locks and FIFO SHALL be scoped by `project_id`, with at most one effective Run per project. Independent projects MAY progress concurrently. This Change SHALL NOT implement shared-resource quotas or a configurable sequential fallback; those capabilities remain outside #753. The project-scoped admission uses bounded local lock timeouts (`SET LOCAL lock_timeout = '2s'`).

#### Scenario: Same-change concurrent admission contention with Savepoint recovery
- **Given** two independent database transactions simultaneously attempt to admit the exact same `(project_id, change_name)` pair
- **When** both callers invoke `admit_work_item()` concurrently
- **Then** the project-scoped PostgreSQL advisory lock SHALL serialize evaluation
- **And** exactly one caller SHALL succeed and create an active `OrchestrationRun`
- **And** if the second caller hits `uq_active_orchestration_run`, Pattern A Savepoint conflict recovery SHALL flush the savepoint (`session.flush()`) and roll back the nested savepoint without aborting the outer transaction
- **And** the second caller SHALL re-read the active run cleanly and receive `AdmissionDecisionKind.WAIT` with refusal code `CHANGE_ALREADY_ACTIVE`
- **And** no raw `IntegrityError` SHALL leak, and no duplicate active run, job, or stage event SHALL be persisted.

#### Scenario: Project concurrency limit enforcement under race
- **Given** a project configured with `max_concurrent_jobs = 1` and two distinct READY work items `Change A` and `Change B`
- **When** two independent database transactions simultaneously attempt to admit `Change A` and `Change B`
- **Then** the project-scoped advisory lock SHALL serialize evaluation
- **And** exactly one work item SHALL be admitted into `RUN` mode
- **And** the losing work item SHALL receive `AdmissionDecisionKind.WAIT` with refusal code `PROJECT_CONCURRENCY_LIMIT`
- **And** active project run count SHALL NOT exceed `max_concurrent_jobs`.

#### Scenario: Independent projects admit concurrently
- **Given** project A has one effective Run and projects B and C each have an eligible work item
- **And** no out-of-scope shared-resource quota is evaluated by this Change
- **When** independent transactions admit work for B and C
- **Then** both B and C MAY be admitted without waiting for A
- **And** the advisory locks and FIFO ordering for B and C SHALL be independent of A
- **And** activity in A SHALL NOT change the relative FIFO order inside B or C.

#### Scenario: Global scheduler concurrency limit enforcement under race
- **Given** a shared-resource quota or sequential fallback would be required to limit two projects globally
- **When** two independent transactions attempt admission
- **Then** #753 SHALL NOT evaluate or implement that global limit
- **And** no global queue, quota wait reason or fallback transition is created by this Change
- **And** the capability remains deferred to #798 without changing project FIFO.

The remaining scenarios and invariants of `transaction-and-concurrency-contract` remain unchanged.

### Requirement: Atomic Admission Bundle Persistence
Admission decision, run creation, stage event emission, canonical event persistence, scheduler decision record save, work queue metadata update, and backlog item status CAS transition (`LifecycleTransitionAuthority.transition_backlog_item()`) SHALL execute as one atomic database transaction owned by `SchedulerService.admit_work_item()`.

#### Scenario: Admission transaction rollback on failure
- **Given** a work item undergoing fresh admission
- **When** a database failure or exception is raised after `OrchestrationRun` save but before transaction commit
- **Then** the entire transaction SHALL roll back atomically
- **And** zero orphan orchestration runs, stage events, canonical events, decision records, or modified backlog item statuses SHALL remain in PostgreSQL.

---

### Requirement: Preservation of Stage D Saga Concurrency Invariants & Savepoint Recovery
Durable saga resume operations SHALL use row-level locking (`SELECT ... FOR UPDATE`), and concurrent saga creation attempts SHALL use Pattern A Savepoint conflict recovery to adopt existing active sagas deterministically.

#### Scenario: Concurrent saga resume attempt
- **Given** an active intake or closure saga
- **When** two independent workers attempt `resume_saga()` simultaneously
- **Then** PostgreSQL `SELECT ... FOR UPDATE` row locking SHALL force sequential execution
- **And** neither worker SHALL corrupt saga state or duplicate execution phases.

#### Scenario: Concurrent saga creation collision with Savepoint recovery
- **Given** an active saga for `(project_id, work_item_key)` matching predicate `status IN ('IN_PROGRESS', 'BLOCKED')`
- **When** a second process attempts to insert a duplicate active saga hitting `uq_active_intake_saga` or `uq_active_closure_saga`
- **Then** Pattern A Savepoint conflict recovery SHALL flush inside the savepoint (`session.flush()`) and roll back the nested savepoint
- **And** the outer transaction SHALL remain clean and usable
- **And** the application SHALL re-read the existing active saga and adopt it deterministically without failing the workflow.

---

### Requirement: Monotonic Stage and Job State Transitions
Stage transitions on `OrchestrationRun` and status transitions on `JobModel` SHALL use row locking or conditional compare-and-swap checks to prevent stale overwrites.

#### Scenario: Dual-worker stage transition contention
- **Given** an active run in stage `ADMITTED`
- **When** two independent worker processes attempt to transition the run to `RUNNING`
- **Then** `OrchestrationRun` row locking SHALL serialize the transition
- **And** exactly one worker SHALL record the stage event `ADMITTED -> RUNNING`
- **And** the second worker SHALL observe the updated stage `RUNNING` cleanly without attempting a duplicate transition.

---

### Requirement: Bounded Transaction Retry for Transient Concurrency Conflicts
The system SHALL provide a bounded transaction retry wrapper for classified transient PostgreSQL concurrency errors (`40001`, `40P01`, and conditionally `55P03` lock timeout on coordination paths) up to maximum 3 total attempts while strictly prohibiting retries of `57014` query cancellations, business denials, or unprotected external side effects.

#### Scenario: Transient PostgreSQL serialization/deadlock error recovery
- **Given** a database transaction executing a concurrency-safe state update
- **When** PostgreSQL raises SQLSTATE `40001` (`serialization_failure`) or `40P01` (`deadlock_detected`)
- **Then** `TransactionRetryWrapper` SHALL execute `uow.rollback()`
- **And** it SHALL retry the transaction up to 3 total attempts (attempt 1 initial + max 2 retries) with exponential backoff and jitter
- **And** each retry SHALL re-establish a clean transaction boundary, reacquire all locks (`SET LOCAL lock_timeout = '2s'`), re-read authoritative state, and retain exact command identity.

#### Scenario: Conditional lock timeout retry classification
- **Given** a transaction acquiring admission coordination locks with `SET LOCAL lock_timeout = '2s'`
- **When** PostgreSQL raises SQLSTATE `55P03` (`lock_not_available`) originating from the known Stage F coordination path
- **Then** `TransactionRetryWrapper` SHALL classify the `55P03` as retryable and execute bounded retry
- **And** generic unrelated `55P03` errors from un-coordinated paths SHALL NOT be automatically retried.

#### Scenario: Fast failure on non-retryable business refusals and query cancellations
- **Given** an admission evaluation resulting in policy refusal (`NOT_READY` or `CAPACITY_EXHAUSTED`) or a query cancellation (`57014`)
- **When** the command executes
- **Then** the system SHALL NOT attempt transaction retries
- **And** it SHALL return the refusal result or fail fast immediately.

#### Scenario: Prohibition of side-effect duplication during transaction retry
- **Given** a transactional command path that issues external side effects (Git/GitHub API calls)
- **When** the database transaction wrapper is configured
- **Then** external side effects SHALL be executed strictly outside retriable database blocks
- **And** retrying a database transaction SHALL NEVER re-execute an already issued remote side effect.

### Requirement: Atomic Stage Invocation Claim
The system SHALL use a durable process-independent atomic claim keyed by run, stage, and candidate identity before launching a stage workflow. At most one non-expired claim and active invocation SHALL exist for that key. A losing concurrent dispatcher SHALL observe the current attempt and SHALL NOT start a second invocation. Claims SHALL use lease expiry and fencing so a worker that loses ownership cannot commit a completion or continue orchestration as the current owner. This claim coordinates dispatch only; it SHALL NOT replace or emulate the native workflow.

#### Scenario: Concurrent workers contend for one stage invocation
- **GIVEN** two workers attempt to dispatch the same run, stage, and candidate concurrently
- **WHEN** both request the durable invocation claim
- **THEN** exactly one worker owns the claim and may invoke the workflow
- **AND** the other worker observes the active attempt and does not dispatch

#### Scenario: Expired claim fences the prior worker
- **GIVEN** a worker's invocation claim expires and recovery acquires a higher fencing generation
- **WHEN** the prior worker attempts to persist a result or advance the run
- **THEN** the stale write is rejected and only the current fenced owner may complete the invocation

### Requirement: Usage evidence remains transactionally consistent
Writes that record provider usage, reconcile an unresolved provider outcome, or settle retained reviewer reservations SHALL remain transactional and idempotent; they SHALL NOT require a daily/monthly OpenRouter policy row or cap lock.

#### Scenario: Concurrent provider outcomes retain distinct evidence
- **WHEN** two provider calls for a project complete concurrently with observable usage results
- **THEN** each result is persisted once with its provider and request identity without a project cap-row lock

#### Scenario: Retried persistence does not duplicate usage evidence
- **WHEN** a usage persistence command is retried with the same provider request identity
- **THEN** the existing evidence is reused or deduplicated according to its idempotency key and no duplicate charge record is created

#### Scenario: Reviewer reservation controls remain intact
- **WHEN** a reviewer path uses a separately configured reviewer-specific spend control
- **THEN** its existing transactional reservation and concurrency guarantees remain enforced independently of OpenRouter daily/monthly policy

### Requirement: Wake-up reconciliation preserves transactional claims and idempotency
A Scheduler reconciliation triggered by a wake-up SHALL use the existing process-independent PostgreSQL claims, fencing, conditional state transitions, and idempotent dispatch intents before any execution. Notifications SHALL never bypass authorization, gate fingerprints, Run identity, ownership, or concurrency rules.

#### Scenario: Duplicate wake-ups and workers produce at most one dispatch
- **GIVEN** two equal wake-ups or two workers concurrently reconcile the same eligible Run
- **WHEN** both attempt Scheduler processing
- **THEN** the existing durable claim and idempotency controls SHALL allow at most one valid dispatch
- **AND** the losing reconciliation SHALL observe current durable state without duplicating execution.

#### Scenario: Stale wake-up cannot skip a gate
- **GIVEN** a wake-up refers to a Run whose durable gate, permission, fingerprint, or identity is no longer eligible
- **WHEN** reconciliation evaluates the Run
- **THEN** it SHALL refuse dispatch based on current PostgreSQL state
- **AND** it SHALL preserve the current authoritative state and evidence.

#### Scenario: Notification handling does not hold a transaction across execution
- **GIVEN** a wake-up causes reconciliation to select eligible work
- **WHEN** the Scheduler claims dispatch and invokes the existing workflow
- **THEN** claim and intent persistence SHALL complete in bounded transactions
- **AND** no database lock or notification transaction SHALL remain open across slow external execution.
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
