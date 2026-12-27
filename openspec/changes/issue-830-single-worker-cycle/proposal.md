# Proposal

## Why

The scheduler and the asynchronous request endpoint currently contain separate execution paths. A scheduler tick can instantiate `NativeOrchestrationCoordinator` directly on its own long-lived unit of work, while the API uses a different background worker. That split makes a single Run's stage, worktree, adapters, effective profiles, and explicit outcome harder to preserve and verify across the complete native OpenSpec lifecycle.

## What Changes

- Introduce one durable worker entry for scheduler-delivered Runs.
- Make scheduler selection/reservation a delivery concern; the worker opens its own PostgreSQL session and constructs one coordinator for the selected Run.
- Pass the admitted issue, repository binding, managed worktree, saved stage, adapters, and project role profiles through the existing coordinator and agent runner contracts.
- Return and persist an explicit Run outcome (`advanced`, `wait`, or `failed`) with a redacted reason, preserving human gates and resumable stage checkpoints.
- Reuse the same effective execution identity for Apply and Verify and keep native OpenSpec stage calls unchanged.
- Add a focused real scheduler/worker integration test that observes one Run through the native lifecycle without seeding transitions or replacing OpenSpec.

## Capabilities

### New Capabilities

- None.

### Modified Capabilities

- `async-run-dispatch`: scheduler-delivered work uses the same isolated worker entry and durable Run identity as asynchronous request execution.
- `openspec-orchestration-continuity`: a worker resumes the saved stage and persists explicit outcomes without duplicating delivery or relaunching a completed stage.

## Impact

The scheduler CLI, asynchronous worker service, and focused PostgreSQL integration tests are affected. Existing `NativeOrchestrationCoordinator`, stage methods, CLI adapters, worktree manager, GitHub adapters, and OpenSpec workflows remain the execution authorities. No new queue, scheduler, OpenSpec engine, provider, production setting, or database table is introduced.
