## Context

The current profile catalog can present OpenCode/OpenRouter models, while provider capacity and stage dispatch still contain provider-specific assumptions. Native OpenSpec Apply currently has dedicated Codex and Antigravity resolution paths. Profile identity, execution harness, and billing identity are therefore not interchangeable. See `proposal.md` and the delta specs for the required behavior.

## Goals / Non-Goals

**Goals:**
- Reuse the existing project registry, provider health/capacity, invocation claim, run-event, cost-settlement, and projection paths where they already express the needed contract.
- Make one deterministic eligibility decision usable by save validation and pre-claim/pre-dispatch checks.
- Add OpenCode to native Apply only after its CLI, OpenSpec workflow, editing tools, headless behavior, and confinement are verified in the managed candidate.
- Preserve observable evidence for effective harness, billing provider, effective model, eligibility result, terminal attempt outcome, and attributable cost.

**Non-Goals:**
- Changing or replaying the real Pilopia/Múltiplo #254 attempt, project pause, or its persisted run.
- Adding a provider/model name allowlist, fallback-on-policy-failure behavior, inferred capacity, estimated billing, or automatic profile substitution.
- Adding a generic provider-plug-in framework, new scheduler, or compatibility layer unrelated to the listed stages.
- Executing Apply, provider-backed tests, merge, or deployment as part of proposing this change.

## Decisions

### Existing dispatch trace (Apply)

- Profile identity and alias checks are split between `project_profile_independence.py`, project configuration validation, and `provider_registry.py`; the catalog exposes installed/discovered models separately from execution eligibility.
- Provider health and bounded capacity evidence are acquired through registered adapters and persisted by `provider_health_service.py`. `AgentRunner.check_capacity_preflight` currently checks project admission and the special in-flight Apply fallback, not exact model/account/quota-scope eligibility.
- Native OpenCode execution resolves the configured profile in `agent_runner.py`, then `OpenCodeAdapter.dispatch` validates the managed worktree, candidate SHA, workflow, and CLI before invoking `AgentProcessConfinement`. The adapter currently forwards the provider key into the OpenCode child environment and observes usage only after the entire CLI process exits.
- Stage invocation claims, pre-dispatch checks, terminal outcomes, and claim release are owned by `orchestration_coordinator.py`; they must remain the lifecycle authority. `BudgetService.reserve_review_budget` is currently restricted to direct DeepSeek review stages, while `BudgetReservation` has no per-request token counters or primary-stage reservation API.
- `AgentProcessConfinement` supports Bubblewrap `--unshare-net`, but the OpenCode call site does not request it. Enabling network unsharing alone would also cut off OpenCode's configured provider endpoint; a controlled local gateway must therefore be reachable inside the isolated namespace, and all child tools must share that restriction.

1. **Use an explicit stage eligibility result.** Resolve the role, configured integration, and model, then check verified stage capability, authorization, current health, bounded capacity evidence, and permitted budget before a claim is opened. Return a structured eligible/ineligible result with a stable reason and distinct role, harness, billing provider, account, and canonical model identities. Reuse existing provider and profile contracts; do not infer capacity from a catalog or account balance. An alternative was adding OpenRouter exceptions to capacity validation; that would leave the same defect for every other integration and preserve split policy.

2. **Use provider evidence with a fixed freshness boundary and a non-circular cold-start path.** A capacity observation is valid only when emitted by a registered adapter from a verified provider source, bound to the exact billing provider/model/account/quota scope, associated with its source operation, and no more than 60 seconds old. A real successful invocation or explicit quota/rate-limit metadata can prove a bounded state for that scope; OpenRouter `/models` proves model listing only and `/credits` is aggregate account balance, so neither proves inference capacity. Unknown or stale evidence blocks a project stage. To obtain initial or expired evidence without dispatching that stage, the operator can explicitly request one separate inference probe after seeing its scope, age, cooldown, and required budget authorization. The probe itself must have a verified price, bounded request/token/time/cost limits, reserve spend, and obey cooldown; a successful result supplies 60-second evidence, while failure reports a reason and retry eligibility. No scheduler tick launches a paid probe. The current OpenRouter adapter has no bounded capacity observation, so implementation must add and test this source before M4 becomes eligible.

3. **Reserve cumulative primary spend before dispatch.** Reuse the durable reservation/ledger model and verified pricing snapshots, generalizing the current reviewer-only reservation boundary to primary stages. Bind reservations to exact Run, stage, provider account/quota scope, canonical model, authorization, and candidate identity. Use an explicit operator cost/request/token ceiling when configured; when no operator USD ceiling is configured, record provider-reported balance/credits strictly as informational telemetry without turning them into a local monetary ceiling or veto (`max_cost_usd = None`), and propagate real provider HTTP rejections (e.g., `402`/`429`) faithfully. Keep timeout and single-invocation ownership mandatory. Account for every OpenCode provider request, including tool follow-ups and retries, against one durable reservation before sending it; block before the first request only when an explicit operator ceiling would be exceeded. Provider-side account quotas remain authoritative across simultaneous stages. An alternative was a hidden stage maximum, which would turn a pilot limit into product policy.

4. **Validate at both profile save and dispatch boundaries.** Save validation gives the operator early, actionable feedback. Dispatch validation remains authoritative because catalog, health, authorization, capacity, budget, or profile state may change after save. Reject before creating a claim where possible; when a failure occurs after claim, record the terminal result and release through the existing claim lifecycle. An alternative was trusting saved validation, which cannot cover runtime changes.

5. **Treat Apply support as a real harness capability.** Trace native OpenSpec Apply resolution, CLI/headless setup, skill availability, editing tools, enforceable execution limits, environment and worktree confinement, and result parsing. If OpenCode cannot meet those verified conditions, reject it for Apply with the specific missing capability; do not treat API text generation or Explore support as code execution. An alternative was enabling OpenCode for all stages based on catalog presence, which would falsely advertise an executor.

6. **Compare canonical model identity for independent review.** Normalize provider aliases and model aliases using the existing canonicalization boundary and compare effective model identities. Do not compare billing provider to determine independence; thinking and execution may share a model, but review may not share either author model. An alternative was provider-level separation, which incorrectly rejects independent models billed by one provider and accepts aliases of the same model.

7. **Keep cost reporting evidence-based.** Extend the existing settlement and projection paths to retain confirmed invocation-attributable cost and explicit unavailable reasons. Do not derive an invocation amount from account balance or allocate aggregate usage without verifiable attribution. This may leave some providers showing “unavailable”; truthful missing data is preferable to fabricated precision.

8. **Keep recovery on the existing Run lifecycle.** Persist an actionable failure outcome against the same invocation and candidate, release its claim idempotently, and avoid adding a parallel retry state machine. If durable closure cannot be proven, fail closed and preserve evidence for recovery rather than dispatching another model.

9. **Separate pre-PR tasks from the end-to-end acceptance outcome.** `tasks.md` remains executable and verifiable locally during Apply/Verify, ending at each verified candidate ready for the existing PR stage. Post-Verify acceptance still requires observed evidence of the normal coordinator path producing an open, unmerged PR for both the M4 and second-model journeys; a negative preflight or pre-PR pass alone cannot satisfy Issue #718.

## Risks / Trade-offs

- [OpenRouter has no verified bounded capacity observation in the current adapter; model listing and aggregate credits do not establish inference capacity] → add an authorized, cost-reserved model/account/scope observation with a 60-second validity and prove it against the real provider; keep the stage ineligible if no valid source can be established.
- [OpenCode Apply may lack one or more required native workflow, tool, token, timeout, or confinement capabilities] → verify against the installed CLI and real isolated candidate; leave Apply ineligible with a concrete reason until proven.
- [Provider APIs may not supply attributable cost or exact prices] → block paid dispatch when price is required for a safe reservation; report confirmed invocation cost or an explicit unavailable reason after completion without treating unavailable usage as confirmed.
- [Existing provider-keyed health data may not map cleanly to harness/model identities] → preserve billing-provider semantics for health/capacity and store stage execution identity separately; introduce a migration only if code/schema inspection proves one is necessary.
- [A post-claim persistence failure could leave uncertain invocation state] → fail closed and do not redispatch; verify idempotent claim release and terminal event behavior with focused PostgreSQL coverage.

## Migration Plan

Inspect existing schemas and consumers before deciding whether a migration is required. Reuse `CapacityObservation`, provider health events, pricing snapshots, budget reservations, and the durable usage ledger where their existing identities are sufficient. Generalize reviewer-only reservations only after verifying consumers. Prefer adding no durable columns when current invocation/run event and usage records can represent role, harness, billing account, model, scope, reservation, and unavailable reason. If a migration is needed, add nullable or safely defaulted fields, backfill only from explicit recorded evidence, keep unknown values unknown, and retain rollback compatibility. No production migration or deployment is part of this change's Apply/Verify work.

## Open Questions

None that change the specified behavior. During implementation, the installed OpenCode CLI and managed test environment must establish whether native Apply is supportable; the spec requires a truthful rejection if it is not.
