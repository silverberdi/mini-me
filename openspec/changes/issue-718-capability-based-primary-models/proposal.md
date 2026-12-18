## Why

An authorized OpenCode profile using MiniMax M4 through OpenRouter can be saved, but Explore currently fails before invocation because bounded capacity tracking rejects `openrouter` as an unsupported provider. The same provider-policy gap can prevent other compatible primary models, so the project needs one stage-aware eligibility contract rather than vendor allowlists.

## What Changes

- Permit configured thinking and execution models from integrations that are authorized and verified for the requested stage; keep fallback as a separate role.
- Apply the same fail-closed checks at profile save and immediately before stage claim/dispatch, including model availability, verified capability, provider health, bounded capacity, and authorized budget.
- Preserve distinct identities for the execution harness, billing provider, and effective model. Unknown capacity or unverified usage must not be treated as unlimited or assigned invented cost.
- Complete the OpenCode native OpenSpec Apply path if required for the full Explore/planning/Apply/Verify journey; preserve worktree isolation and tool controls.
- Record a traceable terminal result and release an invocation claim when post-claim eligibility or provider validation fails; never silently substitute a model or leave an orphaned started attempt.
- Surface the effective model for each stage and invocation-attributable confirmed cost, or an explicit reason the cost is unavailable.
- Preserve valid Codex and Antigravity behavior. Do not modify or resume the real #254 pilot, merge, or deploy.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `project-provider-configuration`: accept stage-compatible primaries without a fixed vendor list and reject incompatible role assignments.
- `provider-capacity-tracking`: centralize fail-closed, bounded eligibility using verified capability, health, capacity, and authorized budget.
- `primary-implementer-execution`: support a compatible OpenCode primary for native OpenSpec Apply while preserving isolation and tool controls.
- `openspec-orchestration-continuity`: close post-claim failures traceably and release claims without orphaned attempts or project pauses.
- `reviewer-execution-contract`: enforce reviewer independence by canonical model identity, including aliases, while allowing thinking and execution to share a model.
- `durable-cost-settlement`: attribute confirmed usage to the invocation and retain explicit unknown/unavailable outcomes.
- `execution-operations-dashboard`: show each stage's effective model and confirmed cost or its unavailability reason.

## Impact

Expected areas include project profile validation and catalog selection, provider policy/capacity and health services, stage dispatch and native OpenSpec Apply, invocation/run event persistence, reviewer identity checks, cost settlement, and stage/run UI projections. Tests should use an isolated repository/candidate and redacted provider configuration; no production changes or real pilot rerun are in scope.
