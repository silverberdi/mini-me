# Design

## Context

The current scheduler already owns one worker pool and the `DurableSequentialDispatcher` already persists project-scoped claims, stage events, fencing, and recovery. `ProjectRotationSelector` still exposes the historical Round Robin switch, while the dispatcher has no resource scope beyond a project claim. See `proposal.md` and the delta specs for the observable contract.

## Goals / Non-Goals

**Goals:**

- Reuse the existing scheduler loop, dispatcher claim table, advisory locks, project policy JSON, and native coordinator.
- Make shared-resource waits durable and truthful without creating a ticket queue or a new scheduler.
- Make sequential fallback explicit, reversible, non-cancelling, and bounded to one effective dispatch after draining.
- Remove the old rotation decision path and UI/API control after focused regression coverage exists.

**Non-Goals:**

- No provider-specific quota logic, cost-policy changes, Dashboard redesign, OpenSpec implementation, or production activation.
- No new database table, queue, global Round Robin cursor, worker engine, or automatic project activation.
- No re-test of #754/#831 or changes to #755/#756, #844, or Staging LAN.

## Decisions

1. **Use project policy JSON for explicit configuration.** Add `shared_capacity_resource`, `shared_capacity_limit`, and `sequential_fallback_enabled` to the validated execution policy. This keeps configuration durable and project-scoped without a schema migration or an administration screen. Missing resource fields mean “not configured,” not exhausted.
2. **Make the resource cup authoritative at the policy write boundary.** When a project saves a configured resource, the service takes a transaction-scoped advisory lock derived from that resource, reads the other project policies, and rejects any different positive capacity with a diagnostic naming the resource, existing capacity, and requested capacity. The write is validated before mutation/commit, so the prior configuration remains intact. The same lock serializes concurrent saves; no minimum, maximum, global, or default capacity is selected.
3. **Enforce resource scope in the existing dispatcher.** `DurableSequentialDispatcher.take` will acquire a transaction advisory lock for the resource, inspect active project claims for projects declaring the same resource, and emit `DISPATCH_WAITING` with a stable reason when the configured limit is full. The existing project claim remains the ownership/release authority, so stage completion and recovery release the resource automatically with no second queue.
4. **Enforce fallback in two existing boundaries.** The scheduler selection path will stop creating new Runs while fallback is draining; the dispatcher will enforce the one-effective-dispatch claim while fallback is enabled. Both paths read the same durable project policy and leave active Runs untouched.
5. **Retire only the decision path, not historical data.** Remove the old rotation API/UI and selector usage, but tolerate the persisted `rotation_enabled` JSON key when reading old projects. Tests will prove that the value no longer changes participation or dispatch.
6. **Keep operator control API-only.** Add a guarded `/api/v1/system/sequential-fallback?enabled=` operation for an explicit operator action. No Dashboard or Proyectos control is added in this Change.

## Risks / Trade-offs

- [Risk] A stale project claim could hold a configured resource. → Existing dispatcher recovery and lease fencing remain the only release/recovery path; the wait event exposes the resource and claim reason.
- [Risk] A malformed policy could accidentally block work. → Validate resource identifiers and positive limits; invalid or absent configuration is treated as unconfigured and recorded as a configuration error only where admission observes it. A conflicting configured write is rejected before persistence.
- [Risk] Removing the visible rotation switch may surprise old installations. → Preserve the inert JSON key and document the replacement sequential-fallback operation in the PR evidence; no old value can change authorization.

## Migration Plan

No Alembic migration is required: the new fields are validated inside the existing JSON execution policy and default to normal parallel admission. Existing `rotation_enabled` values remain readable but are ignored. Rollback is the previous code revision; it restores the old control without deleting any durable Run, claim, or policy data.
