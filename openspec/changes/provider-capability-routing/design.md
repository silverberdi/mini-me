# Design

## Context

See `proposal.md` for the motivation. The repository already has project
authorization, provider role/file-edit/read-only declarations, canonical
provider-model diagnostics, route identity metadata, and native OpenCode
workflow checks. The defect is that an older stage resolver rejects provider
brands before those common checks, while the canonical resolver fabricates
capabilities for discovered OpenCode/Ollama rows.

## Goals / Non-Goals

**Goals:**

- Make configured execution providers pass through the same authorization and
  role-capability checks.
- Fail closed when canonical capability evidence is absent.
- Preserve route separation and the independent read-only review boundary.
- Keep Apply and Verify native-workflow enforcement in the existing adapter.

**Non-Goals:**

- Certifying or invoking DeepSeek Direct, OpenRouter, OpenCode, or any paid
  provider during this change.
- Changing the scheduler, dispatcher, OpenSpec implementation, audit services,
  database schema, production configuration, or #814.

## Decisions

1. **Use existing role capability fields for stage profiles.** When a provider is
   explicitly configured, `enabled`, `roles`, `file_edit_roles`, and
   `read_only_roles` are the common evidence gate. This reuses the existing
   configuration contract instead of adding provider-specific branches. A
   static catalog remains compatible for legacy built-in profiles; configured
   providers may use their explicit model identity without a fixed vendor list.

2. **Require explicit registry capabilities.** The canonical resolver will no
   longer infer capabilities from `origin=discovered` or a harness name. This
   prevents catalog presence from becoming capability proof. The alternative—
   retaining defaults—would accept a model whose tools were never observed.

3. **Keep executor identity exact.** Existing `model_route` matching remains the
   boundary between DeepSeek Direct/OpenCode and OpenRouter. Execution evidence
   must also bind provider, harness, canonical model, account fingerprint, and
   native Apply/Verify operations. No credentials, authorization, or observations
   are shared between routes, and Verify cannot silently select another identity.

4. **Leave native workflow and audit guards in place.** The change removes only
   execution brand vetoes. OpenCode's existing native workflow resolution still
   gates operation dispatch, and independent review remains read-only and
   identity-separated.

## Risks / Trade-offs

- [Risk] Existing discovered rows without capability metadata become unusable →
  refresh/registration must record explicit capabilities before assignment; this
  is the intended fail-closed behavior.
- [Risk] A configured provider can name a model not present in the legacy static
  catalog → role capability and CLI invocation checks still gate the profile, and
  canonical registry validation remains required for canonical assignments.
- [Risk] Controlled tests could be mistaken for provider certification → tests
  use local fakes only and explicitly document that no real Apply/Verify evidence
  exists for DeepSeek Direct via OpenCode.
