# Tasks

## 1. Policy and capability tests

- [x] 1.1 Add focused controlled tests proving an authorized capable DeepSeek execution profile and an authorized OpenRouter profile use common validation; verify with `uv run --with pytest --with pytest-asyncio pytest -q tests/test_provider_capability_routing.py`.
- [x] 1.2 Add focused negative tests for unauthorized providers, missing explicit registry capability, and route identity; verify with `uv run --with pytest --with pytest-asyncio pytest -q tests/test_provider_capability_routing.py tests/test_provider_model_registry.py`.

## 2. Runtime policy correction

- [x] 2.1 Remove execution-only provider-brand vetoes and validate configured provider role/file-edit/read-only capability using the existing configuration contract; verify the focused stage-profile tests pass with `uv run --with pytest --with pytest-asyncio pytest -q tests/test_stage_profiles.py tests/test_provider_capability_routing.py`.
- [x] 2.2 Stop inferring canonical capabilities from harness or discovery origin and update the existing registry fixture to declare explicit capabilities; verify the registry tests pass with `uv run --with pytest --with pytest-asyncio pytest -q tests/test_provider_model_registry.py`.
- [x] 2.3 Require exact provider/harness/model/route/account evidence and native Apply+Verify evidence for configured execution profiles; verify Apply and Verify preserve the same identity and route/account mismatches fail in `tests/test_provider_capability_routing.py` and `tests/test_provider_model_registry.py`.
- [x] 2.4 Revalidate the canonical execution identity in `CliAgentRunner.for_project_profiles` before constructing external invocations; verify missing native evidence fails before dispatch and matching execution/fallback profiles retain provider, model, route, and account identity in `tests/test_provider_model_registry.py`.
- [x] 2.5 Pass the real provider-model repository from API and CLI workers, while preserving compatibility for in-memory test UOWs; verify the focused worker/CLI regression tests pass without external invocations.

## 3. Instruction alignment and closure evidence

- [x] 3.1 Align `.agents/skills/minime-provider-policy-guardian/SKILL.md` and `.agent/skills/minime-provider-policy-guardian/SKILL.md` with the common authorization/capability rule, preserving read-only independent review; verify byte-for-byte parity and absence of brand-only execution veto language.
- [x] 3.2 Record that DeepSeek Direct via OpenCode has no real Apply/Verify evidence in this change and run the scoped regression command `uv run --with pytest --with pytest-asyncio pytest -q tests/test_provider_capability_routing.py tests/test_provider_model_registry.py tests/test_stage_profiles.py` without external provider calls.
