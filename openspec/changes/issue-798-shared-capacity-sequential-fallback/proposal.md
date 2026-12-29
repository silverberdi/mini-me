# Proposal

## Why

The scheduler needs a durable way to constrain only projects that explicitly share a scarce resource. Issue #798 adds scoped shared-resource admission without adding a global queue. Manual per-project pause remains the operator control for stopping a project.

## What Changes

- Apply an explicit shared-resource identifier and positive capacity only to projects that configure it; projects without that configuration remain unconstrained by the resource. A resource identifier has one durable explicit capacity across projects.
- Reject a project-policy write that would introduce a different capacity for an already configured resource, with a legible diagnostic and without changing the prior configuration; serialize this validation for concurrent writes.
- Make the existing durable dispatcher record a truthful wait for a project whose configured resource is full, while preserving the project's FIFO and allowing projects using another resource to advance.
- Preserve the existing Round Robin selector, API, UI, manual project pause, provider-capacity waits, and authorized provider fallback.
- Preserve project authorization, manual pauses, durable claims, Run identity, and existing OpenSpec execution stages.
- Preserve the existing provider-capacity wait and authorized per-project provider fallback; this Change does not add provider routes, cost rules, or model calls.

## Capabilities

### New Capabilities

- `shared-resource-admission-and-sequential-fallback`: Scope durable admission by configured shared resource.

## Impact

The durable dispatcher and project-policy write path are affected. No new queue, scheduler, OpenSpec engine, provider call, production migration, or dashboard redesign is introduced. PostgreSQL continues to hold the existing project policy, Run, stage-event, and claim records; shared-resource exclusion uses the dispatcher claim authority and advisory transaction locks.
