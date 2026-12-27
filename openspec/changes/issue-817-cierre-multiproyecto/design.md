# Design

## Context

The coordinator already owns PR1 merge, creation of a fresh `doc-close-*` worktree, native Sync/Archive dispatch, PR2 creation/merge, remote issue closure, and cleanup. Issue #817 exercises that path through one scheduler invocation for two independent project workers.

## Goals / Non-Goals

**Goals:**

- Prove two runs retain separate run IDs, PRs, branches, worktrees, candidates, and durable stage events.
- Prove a project waiting at its own PR1/PR2 or issue gate does not prevent the other project from reaching `COMPLETED`.
- Prove a repeated scheduler sweep observes terminal state and does not duplicate PRs, Sync/Archive, or closure.

**Non-Goals:**

- No change to admission, Explore, Propose, Apply, Verify, quotas, or deployment.
- No second scheduler/queue, no manual state seeding, and no custom OpenSpec merger or archive implementation.

## Decisions

- Reuse the existing real scheduler entry point and durable dispatcher used by the prior private E2E tests.
- Use isolated PostgreSQL databases and disposable private repository fixtures. The external executor is controlled only to expose the existing native workflow calls without local AI or paid-provider quota; Git and durable effects remain observable.
- Record the first failing assertion before changing runtime. If the test fails, make the smallest fix at the first confirmed shared-state or project-binding boundary and rerun both scenarios.
- Assert from fresh PostgreSQL sessions and remote adapter observations, including exact run/PR/branch/worktree relationships and counts after a repeated sweep.

## Risks / Trade-offs

- [Risk] A project-specific human gate could appear to stall the scheduler. → The two workers use separate durable claims and the test advances only the affected run while asserting the other terminalizes.
- [Risk] A controlled external executor could hide a real workflow effect. → The test invokes the existing resolved Sync/Archive operations and verifies Git artifacts, PostgreSQL events, PR identities, and issue closure rather than trusting stdout.
