# transaction-and-concurrency-contract Specification Delta

## MODIFIED Requirements

### Requirement: Process-Independent Fresh Scheduler Admission Serialization
The scheduler service SHALL provide process-independent, database-authoritative fresh admission. Ordinary locks and FIFO SHALL be scoped by `project_id`, with at most one effective Run per project. Independent projects MAY progress concurrently. A global limit SHALL apply only to an explicitly configured, identified and observable shared resource, never as a cross-project FIFO by default, using bounded local lock timeouts (`SET LOCAL lock_timeout = '2s'`).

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
- **And** no explicitly configured shared resource is exhausted
- **When** independent transactions admit work for B and C
- **Then** both B and C MAY be admitted without waiting for A
- **And** the advisory locks and FIFO ordering for B and C SHALL be independent of A
- **And** activity in A SHALL NOT change the relative FIFO order inside B or C.

#### Scenario: Global scheduler concurrency limit enforcement under race
- **Given** a configured shared resource has capacity one and two READY work items across separate projects require that same resource
- **When** two independent transactions simultaneously attempt admission
- **Then** the shared-resource advisory lock SHALL serialize evaluation
- **And** exactly one work item SHALL be admitted for that resource
- **And** the second work item SHALL receive `AdmissionDecisionKind.WAIT` with refusal code `GLOBAL_SHARED_RESOURCE_WAIT`
- **And** the wait SHALL NOT alter either project's FIFO order.

#### Scenario: Configured global shared resource limits admission without becoming FIFO
- **Given** a configured shared resource has a global capacity of one and its observable capacity is occupied
- **When** projects B and C request that same shared resource
- **Then** the requests MAY receive `AdmissionDecisionKind.WAIT` with refusal code `GLOBAL_SHARED_RESOURCE_WAIT`
- **And** the wait SHALL identify the shared resource and its durable release/reconfiguration condition
- **And** the shared-resource wait SHALL NOT rewrite or reorder either project's FIFO queue.

#### Scenario: Explicit sequential fallback is non-destructive
- **Given** an explicit migration fallback temporarily enables cross-project sequential admission
- **And** Runs already active in separate projects exist
- **When** the fallback is evaluated
- **Then** it SHALL NOT cancel, roll back or reorder active Runs
- **And** it SHALL expose its durable activation reason and exit condition
- **And** ordinary project-scoped admission SHALL resume only after the fallback is released or reconfigured.

The remaining scenarios and invariants of `transaction-and-concurrency-contract` remain unchanged.
