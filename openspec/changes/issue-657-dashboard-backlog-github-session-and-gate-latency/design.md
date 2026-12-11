## Context

See `proposal.md` for motivation. `RefreshService.read()` currently waits for projects, scoped and global Runs, active-project Requests, dashboard overview, and quotas in one `Promise.all`, then updates signals. It also starts best-effort Requests queries for other active projects; `refreshRuns()` separately queries scoped/global Runs and then Requests. Dashboard and Backlog consume these shared signals.

FastAPI routes construct `GitHubAdapter()` in multiple request paths. Each adapter creates a `GitHubAppAuth`, whose installation-token cache is per instance. `ProjectConnectionService.adapter_for()` also creates a fresh adapter on every call. The credential store assigns an opaque immutable reference to each stored project credential bundle, and project connection metadata selects either `project_app` or `environment_app`. Project-bound API operations must resolve the connection configured for their responsibility; Request intake uses the ticket connection and repository operations use the Git/PR connection.

Gate responses are durably accepted through `prepare_gate_response`; a background worker resumes the coordinator, while `run.gate_acknowledged` triggers a client refresh. The gate is cleared through the coordinator's shared resolution path, but the transition can occur after resumed work has started. `DOC_CLOSING` remains exclusively Scheduler-dispatched. The durable contract and this Change follow `docs/CONTRATO_RECTOR.md` v2.1; the v2.0 wording in `openspec/config.yaml` is stale and is not authority for this design.

## Goals / Non-Goals

**Goals:**

- Let local Dashboard observations render as their own requests complete, independent of GitHub latency, while keeping refresh freshness and remote Backlog authority truthful.
- Reuse each configured project GitHub App adapter/auth cache across API requests without crossing project or environment credential boundaries.
- Make the accepted gate's resolution visible at the actual resumption boundary for every stage and every shared gate surface.
- Auto-apply single-option gates that do not require explicit human authorization or free-text input instead of pausing the Run for a synthetic click.

**Non-Goals:**

- Change the GitHub API, backlog source, scheduler, database schema, or gate authorization rules.
- Add a general-purpose cache, polling system, new operational state, or fixed latency target.
- Change `DOC_CLOSING` dispatch ownership or clear a gate before the resumption claim is durable.

## Decisions

1. **Separate refresh completion by source and deduplicate identical in-flight observations.** Update project, Run, overview, quota, and remote Request signals when each corresponding response is available. Key in-flight reuse by resource and project scope so project-specific and global Run projections remain distinct. Give each caller an independent subscription to a shared GET: superseding one refresh releases only its subscription, and the network request is aborted after the last subscriber leaves. Preserve generation checks so a response from a superseded project selection cannot overwrite current signals. Keep the overall refresh indicator active until the complete refresh settles and retain existing stale/offline behavior.

2. **Keep a process-local adapter registry keyed by full connection identity.** Resolve each project operation through its configured responsibility (`tickets` or `git_pr`) and use a shared registry from the API process. For `project_app`, key the adapter by `(project_id, credential_fingerprint, canonical_repository_identity)`; derive the non-secret fingerprint from the credential store's opaque immutable credential reference so a credential rotation selects a new session without placing private-key material in the key or logs. Key `environment_app` adapters by `(project_id, canonical_repository_identity)` so one repository's default cannot leak into another connection and project updates can retire stale clients safely. Bind every created adapter to its configured repository, including project-owned GitHub App adapters. Connections with different project IDs, fingerprints, or repositories never share an adapter or token cache. Protect registry creation and token refresh from concurrent cache misses. Every operation obtains a lease from the registry before using an adapter and releases it in `finally`; do not hand out unleased adapter references to request handlers. When a project connection's fingerprint or repository is no longer referenced by either configured project connection, retire its entry from lookup immediately so new operations use only active connection identities. Allow leases already acquired on the retired adapter to finish, then close its HTTP client when the lease count reaches zero. Do not persist adapters, fingerprints, or tokens in PostgreSQL or Git, and at process shutdown stop new acquisitions, drain active leases, then close remaining shared clients.

3. **Resolve the gate when orchestration claims resumed work.** Keep the accepted `OperatorActionRecord` and existing gate history as the idempotency/audit source. In the same durable transition that claims the resumed invocation, reuse the existing gate-clearing behavior to clear the active `human_gate`, `stop_outcome`, and current payload before the lengthy native stage runs. For `DOC_CLOSING`, have the Scheduler perform this transition because it owns dispatch. Publish the existing Run transition notification after commit; clients re-read the authoritative projection. If a new stage gate is raised, its new payload becomes current and replaces the old question.

4. **Keep shared attention surfaces on one Run projection.** Dashboard and Trabajo actual continue deriving the gate from the refreshed authoritative Run; the acknowledged event requests that projection. A still-pending gate remains visible until the durable resumption transition is observed, and an accepted-but-not-yet-claimed response is not represented as completed work.

5. **Auto-apply only explicitly eligible single-option gates.** Use an explicit policy keyed by gate type and validated payload to decide whether a gate permits automatic application; `len(options) == 1` is necessary but not sufficient. Missing, malformed, or non-eligible policy, explicit human-authorization requirements, and free-text input continue to pause in `NEEDS_HUMAN`. Record an auto-applied option in the Run's gate/audit history and account for it against the existing retry/attempt limits. If a repeated auto-applied gate reaches those limits, use the Run's existing escalation path or fail-closed outcome; never auto-apply indefinitely or reset/bypass the counters.

## Risks / Trade-offs

- [Risk] An old or slow response overwrites a newer project selection. → Preserve generation fencing and abort handling on every independently updating source.
- [Risk] A shared adapter inherits the default repository from a different configured connection or a retired client leaks. → Include project and canonical repository identity in each registry key, bind adapters to that repository, retire stale project/repository entries, and cover different ticket/Git-PR and environment repositories.
- [Risk] A shared adapter accidentally uses credentials from another project or the environment connection. → Resolve the configured connection responsibility and key `project_app` entries by project ID plus credential fingerprint; cover project, rotation, and environment isolation.
- [Risk] Clearing the gate before a resumed invocation is durably claimed hides an unresolved question after a dispatch failure. → Couple gate resolution to the existing durable claim/transition and keep the gate visible before that point.
- [Risk] Concurrent API requests race while refreshing one token. → Serialize registry creation and token refresh for the same connection identity; add no persistent cache or separate token store.
- [Risk] Credential rotation closes a client during an in-flight GitHub operation. → Retire the old fingerprint from new lookups immediately and defer client closure until its active operations finish.
- [Risk] An auto-applied retry/continue gate repeats without progress. → Count it against existing Run attempt limits and escalate or fail closed when exhausted.
- [Risk] A one-option gate still requires physical or other human authorization. → Base eligibility on an explicit gate-type/payload policy; option count alone never authorizes automation.

## Migration Plan

No database migration or endpoint migration is required. Existing clients continue using the current API and SSE events. Existing token and gate history remain valid; the new refresh and gate projection behavior takes effect with the API/frontend release. Rollback restores the prior code while preserving durable operator-action and gate records.
