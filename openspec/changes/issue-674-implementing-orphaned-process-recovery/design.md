## Context

See `proposal.md` and the two delta specs. The Watchdog already observes stage invocation identity and proven process absence; orchestration already uses fenced claims, stage events, bounded Apply recovery, and run-bound human gates. The existing dirty-worktree remediation is scoped to interrupted `APPLY` and restores its entry candidate. A partial `IMPLEMENTING` worktree is not covered by that cleanup path, and its uncommitted state may not have a `candidate_sha`.

The contract v2.1 requires Apply recovery to preserve the same candidate and use Git/test evidence, with bounded retries and fail-closed behavior on ambiguity or regression. Existing `run-stall-watchdog` and `run-autorecovery-and-autonomous-continuation` specs define the relevant behavior. No new state, table, provider, or workflow is needed.

## Goals / Non-Goals

**Goals:**

- Route a proven orphaned `IMPLEMENTING` process with a dirty managed worktree through the existing Run-bound human gate.
- Bind a resume authorization to the current Run, prior attempt, worktree, and candidate/worktree identity; resume the same stage with partial files intact.
- Keep clean-worktree recovery on the current bounded canonical recovery path and preserve existing retry/progress controls.
- Persist the observed orphan, operator decision, and recovery result through existing stage events and expose a current actionable gate when needed.

**Non-Goals:**

- Automatically clean, reset, commit, or reinterpret partial implementation files.
- Add a retry engine, lifecycle state, database table/migration, or new human-gate subsystem.
- Change unrelated stage recovery or watchdog diagnosis behavior.

## Decisions

1. **Treat a dirty `IMPLEMENTING` worktree as preserved candidate input.** Reuse the existing managed-worktree ownership checks and stage invocation evidence to distinguish a clean worktree from partial changes after the process is proven gone. Do not route this case through the existing `APPLY` dirty-worktree restoration, because that would erase the work the Issue asks to retain. If identity or ownership is incomplete, fail closed and show only the existing preserve/hold action.

2. **Require explicit authorization before resuming dirty partial work.** Use the existing Run-bound human-gate and single-use action path. The gate offers resuming the same Run and attempt context with partial files preserved, or keeping the Run stopped with the worktree preserved. A resume action must match the current gate and attempt and revalidate worktree/candidate identity immediately before dispatch. This keeps a stale button or changed worktree from authorizing a different candidate. A clean worktree continues through existing canonical recovery without an unnecessary gate.

3. **Keep recovery and evidence in existing authorities.** Reuse the current canonical coordinator, fenced stage invocation claim, continuation limits, and append-only stage event stream. Record the orphaned attempt, the observed worktree condition and identity, the accepted/rejected authorization, and the next attempt/result. Do not introduce parallel persistence or mark the Run complete based on the interrupted process.

4. **Removal Ledger.** `NONE`: this Change adds the missing recovery path and does not replace an existing caller or writer. The relevant existing paths were traced in `watchdog_service.py`, `orchestration_coordinator.py`, `apply_checkpoint_recovery.py`, and the stage-event persistence used by recovery. Existing clean-worktree recovery and `APPLY` restoration remain owned by their current paths and must retain their regression coverage.

## Risks / Trade-offs

- [A worktree may change after the gate is shown] → Revalidate exact Run/attempt and worktree identity when consuming the single-use authorization; preserve and block on mismatch.
- [Partial files may contain an incomplete or regressed implementation] → Do not treat them as successful evidence; resume through existing Apply progress/checks and stop on configured limits or regression.
- [A dirty worktree may have no committed candidate SHA] → Bind the decision to the durable stage attempt and managed worktree fingerprint/identity, and fail closed if those cannot be matched.
- [A gate could repeat after recovery observation is delivered twice] → Reuse stable event identity and existing idempotent gate/action persistence; do not dispatch a duplicate attempt.

## Migration Plan

No database migration is expected because the Run event stream, stage claims, and human-gate authorization already persist the required evidence. Rollback is a normal code rollback; it must leave existing Run events and partial worktrees intact. This Change does not start the scheduler, perform production deployment, or close the GitHub Issue.
