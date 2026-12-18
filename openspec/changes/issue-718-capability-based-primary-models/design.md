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

1. **Use an explicit stage eligibility result.** Resolve the configured integration and model, then check verified stage capability, authorization, current health, bounded capacity, and permitted budget before a claim is opened. Return a structured eligible/ineligible result with a stable reason and the three distinct identities: harness, billing provider, and effective model. Reuse existing provider and profile contracts; do not infer capacity from a catalog or account balance. An alternative was adding OpenRouter exceptions to capacity validation; that would leave the same defect for every other integration and preserve split policy.

2. **Validate at both profile save and dispatch boundaries.** Save validation gives the operator early, actionable feedback. Dispatch validation remains authoritative because catalog, health, authorization, capacity, budget, or profile state may change after save. Reject before creating a claim where possible; when a failure occurs after claim, record the terminal result and release through the existing claim lifecycle. An alternative was trusting saved validation, which cannot cover runtime changes.

3. **Treat Apply support as a real harness capability.** Trace native OpenSpec Apply resolution, CLI/headless setup, skill availability, editing tools, environment and worktree confinement, and result parsing. If OpenCode cannot meet those verified conditions, reject it for Apply with the specific missing capability; do not treat API text generation or Explore support as code execution. An alternative was enabling OpenCode for all stages based on catalog presence, which would falsely advertise an executor.

4. **Compare canonical model identity for independent review.** Normalize provider aliases and model aliases using the existing canonicalization boundary and compare effective model identities. Do not compare billing provider to determine independence; thinking and execution may share a model, but review may not share either author model. An alternative was provider-level separation, which incorrectly rejects independent models billed by one provider and accepts aliases of the same model.

5. **Keep cost reporting evidence-based.** Extend the existing settlement and projection paths to retain confirmed invocation-attributable cost and explicit unavailable reasons. Do not derive an invocation amount from account balance or allocate aggregate usage without verifiable attribution. This may leave some providers showing “unavailable”; truthful missing data is preferable to fabricated precision.

6. **Keep recovery on the existing Run lifecycle.** Persist an actionable failure outcome against the same invocation and candidate, release its claim idempotently, and avoid adding a parallel retry state machine. If durable closure cannot be proven, fail closed and preserve evidence for recovery rather than dispatching another model.

## Risks / Trade-offs

- [OpenCode Apply may lack one or more required native workflow or confinement capabilities] → verify against the installed CLI and real isolated candidate; leave Apply ineligible with a concrete reason until proven.
- [Provider APIs may not supply bounded capacity or attributable cost] → keep the affected stage ineligible when its capacity is unknown and report cost as unavailable when attribution is absent.
- [Existing provider-keyed health data may not map cleanly to harness/model identities] → preserve billing-provider semantics for health/capacity and store stage execution identity separately; introduce a migration only if code/schema inspection proves one is necessary.
- [A post-claim persistence failure could leave uncertain invocation state] → fail closed and do not redispatch; verify idempotent claim release and terminal event behavior with focused PostgreSQL coverage.

## Migration Plan

Inspect existing schemas and consumers before deciding whether a migration is required. Prefer adding no durable columns when current invocation/run event and usage records can represent the identities and unavailable reason. If a migration is needed, add nullable or safely defaulted fields, backfill only from explicit recorded evidence, keep unknown values unknown, and retain rollback compatibility. No production migration or deployment is part of this change's Apply/Verify work.

## Open Questions

None that change the specified behavior. During implementation, the installed OpenCode CLI and managed test environment must establish whether native Apply is supportable; the spec requires a truthful rejection if it is not.
