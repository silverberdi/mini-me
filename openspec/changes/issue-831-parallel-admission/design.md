# Design

## Context

The preserved campaign ran the scheduler at `50ea05c`, where `_select_active_scheduler_projects` returned only the active project after the first admission. The scheduler therefore never reached Inventory in a later sweep. The current tree already contains the project-scoped selection and independent worker entry used by the native dispatcher; this change locks that behavior with a real PostgreSQL boundary regression.

## Goals / Non-Goals

Goals:

- Preserve the existing `DurableSequentialDispatcher`, worker session boundary, project claim, and FIFO authority.
- Exercise the real `scheduler run` entry point with two isolated QA projects and a controlled executor stopped immediately after durable admission.
- Keep the fixture freeze check fail-closed and remove only the tracked bytecode artifact that caused the preserved candidate to be dirty.

Non-goals:

- No new scheduler, queue, rotation policy, OpenSpec implementation, provider call, model invocation, production change, or replay of the preserved four-case campaign.
- No change to the preserved candidate/worktree or to #838.

## Decisions

### Reuse the existing project selection and worker boundary

The scheduler continues to call `_select_active_scheduler_projects` and submits native work through the existing worker path. This is preferred over moving admission into another queue or adding a second scheduler because the durable project claim already provides the required exclusion and idempotency.

### Verify at the durable admission boundary

The regression holds the controlled executor after `StageDelivery.start`, observes PostgreSQL from a separate session, and then releases the worker. This proves the scheduler created A then B while A remained active without invoking an external CLI. It does not claim to be the four-run real campaign.

### Narrow fixture hygiene

The Agenda fixture removes only the tracked `.pyc` introduced by `823c3e5` and ignores that exact path. The native focused test and candidate freeze check run with bytecode disabled; no allowlist or semantic freeze guard is broadened.

## Risks / Trade-offs

- [Risk] The controlled regression cannot prove provider behavior or the later four-case campaign. → Mitigation: state its boundary explicitly and retain the real campaign as preserved evidence.
- [Risk] An exact ignore rule does not cover a future Python-version filename. → Mitigation: do not broaden this issue; any new tracked artifact is a separate fixture defect.

## Migration Plan

Create a review branch from `origin/main`, run the focused regression and OpenSpec validation, and leave it unmerged. Create a separate draft branch in the Agenda QA fixture, run its focused native tests and clean-freeze check, and leave it unmerged. No production migration or restart is required.

## Open Questions

None.
