# Proposal

## Why

The scheduler now allows independent projects to progress, but it has no durable way to constrain only projects that explicitly share a scarce resource. The old Round Robin control also remains exposed even though normal admission is already parallel and FIFO per project. Issue #798 adds scoped shared-resource admission and a reversible sequential fallback without reintroducing a global queue.

## What Changes

- Apply an explicit shared-resource identifier and positive capacity only to projects that configure it; projects without that configuration remain unconstrained by the resource. A resource identifier has one durable explicit capacity across projects.
- Reject a project-policy write that would introduce a different capacity for an already configured resource, with a legible diagnostic and without changing the prior configuration; serialize this validation for concurrent writes.
- Make the existing durable dispatcher record a truthful wait for a project whose configured resource is full, while preserving the project's FIFO and allowing projects using another resource to advance.
- Add an explicit, reversible sequential-fallback setting that drains existing Runs, admits no new Run while draining, then permits at most one effective dispatch globally until disabled.
- Remove the legacy Round Robin selector and its Proyectos/API control after the normal parallel path and fallback are covered by focused tests; retain old persisted JSON as inert compatibility data.
- Preserve project authorization, manual pauses, durable claims, Run identity, and existing OpenSpec execution stages.
- Preserve the existing provider-capacity wait and authorized per-project provider fallback; this Change does not add provider routes, cost rules, or model calls.

## Capabilities

### New Capabilities

- `shared-resource-admission-and-sequential-fallback`: Scope durable admission by configured shared resource and provide an explicit reversible sequential fallback.

### Modified Capabilities

- `sequential-project-rotation`: Replace automatic Round Robin participation and its operator control with normal parallel FIFO admission plus the explicit fallback mode.

## Impact

The scheduler selection path, durable dispatcher, project execution-policy model/service, and the legacy Proyectos/API rotation control are affected. No new queue, scheduler, OpenSpec engine, provider call, production migration, or dashboard redesign is introduced. PostgreSQL continues to hold the existing project policy, Run, stage-event, and claim records; shared-resource exclusion uses the dispatcher claim authority and advisory transaction locks.
