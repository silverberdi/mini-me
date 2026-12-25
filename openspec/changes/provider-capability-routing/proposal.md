# Proposal

## Why

Mini me still contains runtime and skill-policy assumptions that assign execution
by provider brand: DeepSeek Direct is rejected for implementation and OpenRouter
is rejected outside a rescue path. This contradicts the Rector's configurable
provider model and can reject an authorized route even when its role capability
is explicitly demonstrated.

## What Changes

- Replace execution-time brand vetoes with common project-authorization and
  demonstrated-role-capability validation.
- Require explicit registry capability metadata; discovery or catalog presence
  alone will not imply thinking, workflow, editing, or review capability.
- Preserve distinct DeepSeek Direct/OpenCode and DeepSeek/OpenRouter route
  identities, credentials, accounts, and evidence.
- Keep independent review read-only and require native Apply/Verify evidence from
  the same executor; do not enable a real route without that evidence.
- Align the `.agents` and `.agent` provider-policy skills and test both copies.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `project-provider-configuration`: stage profiles use common authorization and
  explicit capability evidence instead of fixed provider-brand execution rules.

## Impact

The stage-profile resolver, canonical provider-model resolver, provider-policy
skill copies, and focused unit tests are affected. No database migration,
production configuration, external provider call, scheduler change, or deployment
is required.
