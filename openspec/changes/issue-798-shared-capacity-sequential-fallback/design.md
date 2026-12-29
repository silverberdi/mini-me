# Design

## Context

The current scheduler already owns one worker pool and the `DurableSequentialDispatcher` already persists project-scoped claims, stage events, fencing, and recovery. The dispatcher has no resource scope beyond a project claim. See `proposal.md` and the delta spec for the observable contract.

## Goals / Non-Goals

**Goals:**

- Reuse the existing scheduler loop, dispatcher claim table, advisory locks, project policy JSON, and native coordinator.
- Make shared-resource waits durable and truthful without creating a ticket queue or a new scheduler.

**Non-Goals:**

- No provider-specific quota logic, cost-policy changes, Dashboard redesign, OpenSpec implementation, or production activation.
- No new database table, queue, global Round Robin cursor, worker engine, or automatic project activation.
- No re-test of #754/#831 or changes to #755/#756, #844, or Staging LAN.
- No global sequential fallback: manual per-project pause remains sufficient.

## Decisions

1. **Use project policy JSON for explicit configuration.** Add `shared_capacity_resource` and `shared_capacity_limit` to the validated execution policy. This keeps configuration durable and project-scoped without a schema migration or an administration screen. Missing resource fields mean “not configured,” not exhausted.
2. **Make the resource cup authoritative at the policy write boundary.** When a project saves a configured resource, the service takes a transaction-scoped advisory lock derived from that resource, reads the other project policies, and rejects any different positive capacity with a diagnostic naming the resource, existing capacity, and requested capacity. The write is validated before mutation/commit, so the prior configuration remains intact. The same lock serializes concurrent saves; no minimum, maximum, global, or default capacity is selected.
3. **Enforce resource scope in the existing dispatcher.** `DurableSequentialDispatcher.take` will acquire a transaction advisory lock for the resource, inspect active project claims for projects declaring the same resource, and emit `DISPATCH_WAITING` with a stable reason when the configured limit is full. The existing project claim remains the ownership/release authority, so stage completion and recovery release the resource automatically with no second queue.
4. **Preserve existing project controls.** The existing Round Robin selector, `/api/v1/system/rotation` operation, Proyectos control, manual project pause, provider-capacity wait, and authorized provider fallback remain unchanged. The earlier sequential-fallback design is explicitly discarded and is not an alternative control.

## Risks / Trade-offs

- [Risk] A stale project claim could hold a configured resource. → Existing dispatcher recovery and lease fencing remain the only release/recovery path; the wait event exposes the resource and claim reason.
- [Risk] A malformed policy could accidentally block work. → Validate resource identifiers and positive limits; invalid or absent configuration is treated as unconfigured and recorded as a configuration error only where admission observes it. A conflicting configured write is rejected before persistence.
- [Risk] A legacy rotation configuration remains part of the existing operator control. → Preserve the existing selector, API, and UI rather than changing its behavior in this Change.

## Migration Plan

No Alembic migration is required: the new fields are validated inside the existing JSON execution policy and default to normal parallel admission. Existing `rotation_enabled` values remain readable but are ignored. Rollback is the previous code revision; it restores the old control without deleting any durable Run, claim, or policy data.
