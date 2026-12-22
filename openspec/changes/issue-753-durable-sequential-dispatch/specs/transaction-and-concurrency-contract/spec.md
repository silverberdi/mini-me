# transaction-and-concurrency-contract Specification Delta

## MODIFIED Requirements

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
