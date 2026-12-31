# Design

## Context

See `proposal.md` for the observed symptoms and boundaries. The current runtime uses a synchronous SQLAlchemy engine/session manager, request-scoped unit-of-work dependencies, a PostgreSQL notification path, and an Angular `RefreshService` that combines initial REST reads with SSE. The design must preserve PostgreSQL as the authority and the existing LISTEN/NOTIFY → SSE transport while proving where time is spent.

## Goals / Non-Goals

**Goals:**

- Establish explicit short transaction boundaries around durable state mutations and reads.
- Keep external I/O outside SQL checkouts and preserve command locking, claims, fencing, FIFO and recovery semantics.
- Make state projections independent of remote enrichment and make SSE reconnection converge to durable snapshots.
- Produce sanitized measurements that distinguish checkout, SQL, external, transport and DOM latency.

**Non-Goals:**

- Increasing pool or PostgreSQL capacity, changing provider/model profiles, adding a second queue, replacing GitHub as ticket authority, or redesigning orchestration.
- Making production changes during diagnosis or using paid model calls to create evidence.
- Treating object lifetime as proof of a checked-out connection; the instrumentation must observe actual pool and transaction boundaries.

## Decisions

### 1. Instrument before changing ownership boundaries

Add narrowly scoped lifecycle evidence at the engine/session, unit-of-work, API, listener/SSE and browser refresh boundaries. Use correlation IDs, process identity, endpoint/stage, timestamps and counts only; redact URLs, credentials, prompts and business payloads. This distinguishes a real checkout leak from a slow query, network wait, event-loop block or browser race.

Alternative rejected: infer pool exhaustion from HTTP latency or an open `Session` object. That cannot distinguish an idle session from a checked-out connection.

### 2. Keep durable state and notification semantics unchanged

Persist the necessary state in the existing transaction, commit it, then publish the existing post-commit notification. The listener reconnects and re-reads authoritative state after loss or duplicate delivery. No durable queue, global polling loop or cache of truth is introduced.

Alternative rejected: add periodic frontend polling or a second event store. That would hide the failure mode and create competing state authority.

The boundary split SHALL reuse the durable request identity, reservation/intent, result adoption, claim/fence and observe-before-retry rules already used by independent review. A shorter transaction is not permission to create a new dispatch path or replay a request whose external outcome is ambiguous.

### 3. Split state reads from remote enrichment

Return project/run/status projections from bounded local reads first. GitHub, provider health, quotas and telemetry remain separately observable enrichments with explicit loading/error/unavailable states. Any command that needs a remote side effect remains outside retriable database blocks and uses the existing identity/reconciliation rules.

Alternative rejected: hold one unit of work across all dashboard calls for convenience. It retains connections during unrelated I/O and couples state visibility to remote availability.

GitHub remains the authority for ticket and backlog identity. PostgreSQL projects/runs/events are the operational state projection; remote enrichment is never promoted to a permanent replacement snapshot. Responses expose `loading`, `error` or `stale` separately from the last authoritative data.

### 4. Reconcile frontend generations by identity

Use the existing refresh generation, in-flight deduplication and SSE channel, but compare project/run identity and a durable monotonic version/sequence rather than array position, client clock or ID equality alone. On reconnect, apply a fresh scoped snapshot before later events and ignore events or REST responses older than the current identity/version.

Alternative rejected: force full-page refreshes or add unbounded retries. Those conceal stale ordering and can amplify load.

## Risks / Trade-offs

- [Risk] Instrumentation adds small request overhead → keep it metadata-only, bounded and disabled from payload capture; verify with focused tests.
- [Risk] Releasing a session earlier exposes code that implicitly relies on a long transaction → add explicit command boundaries and fail closed on stale/fenced writes rather than extending the transaction.
- [Risk] Event and snapshot order can still vary during reconnect → apply identity/generation checks and authoritative resynchronization, with a browser E2E covering stale event rejection.
- [Risk] Existing runtime evidence may not prove causality → record the missing boundary and do not claim a fix until the isolated reproduction demonstrates checkout, release and state convergence.

## Migration Plan

1. Capture a read-only production baseline and reproduce only in the authorized isolated test environment.
2. Implement the smallest proven boundary/instrumentation changes with additive schema changes only if the existing telemetry model cannot represent them.
3. Verify focused PostgreSQL, process, API and browser tests at 0, 1 and 2 independent projects, including success/failure/timeout/cancel and reconnect.
4. Roll back by reverting the candidate if invariant or latency evidence regresses; no production restart or migration is part of this Change.
