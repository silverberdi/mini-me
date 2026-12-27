# Proposal

## Why

Issue #817 needs a private scheduler proof that post-merge closure is isolated per project. The existing closure path must finish each run's PR1, native Sync/Archive, documentation PR, and remote issue closure without one project's gate or pending approval blocking another.

## What Changes

- Add a focused PostgreSQL-backed E2E through the real scheduler for two authorized private repositories.
- Observe each run's PR1, fresh documentation worktree, native Sync and Archive invocations, PR2, remote issue closure, and terminal state.
- Assert project-scoped branches, worktrees, candidates, run IDs, evidence, and idempotent repeated sweeps.
- Correct only the first confirmed runtime defect if the focused test fails; do not add a scheduler, queue, OpenSpec implementation, or inter-project wait.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- None. This is a focused E2E proof of existing closure behavior; no runtime contract changes unless the first confirmed failure requires one.

## Impact

The existing orchestration coordinator, durable dispatcher, managed worktrees, native OpenSpec workflow invocation, PostgreSQL stage evidence, and focused E2E tests. No schema, production configuration, deployment, or Apply/Verify behavior is changed.
