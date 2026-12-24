# Design

## Context

The existing `DurableSequentialDispatcher` and PostgreSQL admission tests prove
project-scoped claims, FIFO preservation, independent dispatch and recovery.
`docs/evidence/023_issue_753_durable_sequential_dispatch_candidate_bf7c25b.md`
explicitly records that complete product cycles remain unverified. The current
`tests/test_e2e_isolated_fixture.py` contains a full-cycle shape but skips it
because synthetic doubles are not acceptance evidence.

The authoritative contract is therefore the existing
`openspec/specs/durable-sequential-dispatch/spec.md`; this Change adds no new
behavioral requirement. The historical `sequential-project-rotation` selector
and its global turn policy are observed only as a boundary and are not changed
by #754.

## Goals / Non-Goals

**Goals:**

- Exercise two independent, private fixture repositories through the existing
  native OpenSpec workflow and coordinator path.
- Use PostgreSQL for durable state and a controlled, non-paid executor for the
  actual agent-side work; retain observable Run, stage, attempt, model and
  timing evidence.
- Prove overlap, per-project FIFO, one effective execution per project, and the
  negative case where a paused or human-gated A does not stop ready B.
- Observe PR1, native Sync/Archive and PR2 as remote effects in the authorized
  private fixture repositories, with exact SHA and evidence captured.
- Keep fixture cleanup isolated and idempotent.

**Non-Goals:**

- No change to admission policy, the dispatcher data model, rotation selector,
  scheduler topology, API, PWA, or OpenSpec semantics.
- No shared-resource quotas, configurable fallback, capacity policy, runner
  integration, deployment, public URL, production database, production
  scheduler activation, paid provider call, or closure of Issue #754.
- No acceptance based solely on mocked GitHub calls, synthetic executor output,
  health checks, or CI status.

## Decisions

1. **Reuse the existing coordinator and dispatcher.** The validation invokes
   `DurableSequentialDispatcher`, `SchedulerService`/its current entry point,
   `NativeOrchestrationCoordinator`, the installed OpenSpec CLI/workflows and
   existing Git/GitHub adapters. A new test scheduler or parallel queue would
   invalidate the behavior being measured.

2. **Use two isolated private fixture repositories, not `silverberdi/mini-me`.**
   Each fixture is bound to its own managed worktree and test PostgreSQL rows.
   Repository identity, branch, OpenSpec root and worktree paths are checked
   before any write. If the authorized fixture repositories or required native
   workflows are not observable, the run fails closed instead of substituting
   in-memory doubles.

3. **Control only the executor boundary.** The executor returns deterministic,
   bounded results for the fixture changes, while the coordinator, persistence,
   claims, worktrees, OpenSpec CLI and GitHub PR effects remain real. Provider,
   model, executor and workflow identity are recorded separately; no paid
   provider is called.

   OpenAI-compatible routes are resolved through the generic provider adapter
   registry. The harness remains OpenCode, while the provider endpoint and
   model identity stay explicit and independently persisted; unknown routes
   remain fail-closed.

   Provider-health rows are global to the provider rather than project-scoped.
   Independent workers therefore initialize them with an idempotent
   insert/reload path: a concurrent unique-key winner is reused after rollback,
   while unrelated integrity errors remain fail-closed.

   The budget gateway remains HTTPS-only for remote providers. A local,
   non-paid OpenAI-compatible route may use HTTP only when its configured
   endpoint hostname is an approved sandbox-local host; this authorization is
   derived from the provider configuration and never applies to paid or remote
   routes.

4. **Synchronize evidence by durable timestamps and identities.** Record
   `(project_id, run_id, attempt_id, stage, owner, effective_model, started_at,
   completed_at, wait_reason, result)` from existing evidence surfaces. Prove
   `B.started_at < A.released_at` while A remains active, and independently
   assert A1/A2 and B1/B2 FIFO order. Missing timestamps, model identity or
   remote PR/merge evidence are `NOT_VERIFIED`, not inferred.

   OpenCode catalog discovery receives the dispatch worktree and effective
   environment, so project-local model configuration cannot be confused with
   the coordinator process configuration. Preflight recovery is eligible only
   when its attempt and claim identifiers equal the identifiers encoded by the
   external stage action; a non-empty but foreign pair remains ambiguous.

   The preflight external-action reservation is inserted before the terminal
   stage event and claim release are committed. This removes the restart window
   in which a closed stage could be observed without its action evidence.

5. **Keep the negative case in the same candidate.** Hold A at a human gate or
   requested deferred pause, admit B, and assert that A receives no new stage
   invocation or cancellation while B advances. Re-observe A from PostgreSQL to
   prove its durable state is unchanged except for the recorded wait.

6. **Treat PR1/PR2 as orchestration evidence, not task-list shortcuts.** The
   implementation tasks remain locally executable and scoped to the focused
   harness/checks, as required by `AGENTS.md`; the complete remote lifecycle is
   captured only when the authorized flow reaches those existing stages. No
   task claims that a remote merge or deployment happened merely because a test
   passed.

### Removal Ledger

`NONE` — this Change validates existing behavior and replaces no runtime
entrypoint, writer, table, adapter, workflow or UI path. The skipped historical
full-cycle synthetic test remains a regression reference; it is not deleted or
presented as real E2E evidence.

## Risks / Trade-offs

- A preflight error is not a recovery proof. The durable result must carry
  `failure_kind=capacity_preflight`, `preflight_failure_proven=true`,
  `executor_process_observed=false`, and
  `executor_process_absence_proven=true` before an ambiguous action can be
  reconciled as safe. Legacy message text is ignored.
- Before an OpenCode stage is admitted, mini me performs read-only capability
  discovery for the configured provider/model and for the OpenCode harness.
  Missing or mismatched model evidence refuses the stage; YAML role
  declarations and ordinary-usage capacity do not substitute for this proof.

- A normalization capacity preflight may fail before an executor process starts.
  The same candidate may retry once from durable evidence; an observed or
  ambiguous process remains fail-closed.

- **Private fixture capacity is unavailable** → stop with a concrete
  `ENVIRONMENT_UNAVAILABLE` result; do not use public URLs or synthetic proof.
- **A remote effect is ambiguous after an executor interruption** → reconcile
  the existing durable/external state and preserve the ambiguity; never replay
  PR or publication effects automatically.
- **The current rotation selector masks parallel behavior** → configure only
  the authorized project-scoped dispatcher path for the demonstration and
  record the selector as an unchanged boundary; do not remove it under #754.
- **Fixture residue affects a rerun** → observe and clean only identities owned
  by this Change, preserving unrelated worktrees, runs and repository history.

## Migration Plan

No production migration or deployment applies. Apply creates or updates only the
focused validation assets in the dedicated branch. Rollback is deletion of the
unmerged branch/PR and disposal of the owned fixture rows/worktrees according to
the existing cleanup guard; the mini me repository, production scheduler and
operational database remain untouched.

## Open Questions

None that can be deferred without changing scope: the two private fixture
repositories, their managed paths and their native OpenSpec workflow locations
must be resolved during preflight, and absence blocks the demonstration.
