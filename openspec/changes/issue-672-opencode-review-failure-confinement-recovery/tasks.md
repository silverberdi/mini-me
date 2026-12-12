## 1. Failure classification

- [x] 1.1 Trace OpenCode error/result structures and update failure classification so permission/tool denial evidence takes precedence over incidental quota, rate-limit, 429, or 402 markers; preserve redacted causal diagnostics.
- [x] 1.2 Add focused `tests/test_opencode_adapter.py` cases for denial mixed with provider markers, true quota/authentication failures, timeout, and ambiguous process failure.

## 2. Read-only reviewer confinement

- [x] 2.1 Configure independent-review OpenCode invocations to deny external-directory access non-interactively while preserving access to the process-private HOME/XDG config, state, cache, temp, and runtime directories needed at startup; verify the managed `/run/minime-agent` bind and candidate-local prompt attachment remain accessible under the effective policy.
- [x] 2.2 Ensure the process confinement boundary prevents candidate writes on every supported host, and configure OpenCode review with a deny-by-default tool allowlist; refuse unverified permission schemas.
- [x] 2.3 Add focused tests proving the effective native policy is deny-by-default, the real confined OpenCode startup loads managed state, the candidate remains read-only on macOS, and review fails closed when policy enforcement is unavailable.
- [x] 2.4 Run one authorized provider-backed OpenCode review attempt requesting a read of a temporary file outside its candidate; observe the native tool denial, confirm no external file content or candidate mutation, and record the immutable SHA plus provider model and reported usage.

## 3. CODE_REVIEW provider recovery

- [x] 3.1 Connect `provider_error` results to the existing single-use, run- and attempt-bound recovery authorization and actionable operator presentation; each failed retry must pause without automatic re-dispatch.
- [x] 3.2 Add focused coordinator/API/UI-contract tests proving provider failure is visible, authorized recovery resumes only the same Run/candidate, and invalid recovery cannot advance the Run; run `uv run --extra dev pytest tests/test_code_review_recovery_api.py::test_code_review_recovery_authorization_is_run_bound tests/test_reentry_continuity_governance.py::test_code_review_provider_error_exposes_run_bound_recovery_without_redispatch`, `node --test frontend/tests/code-review-recovery.test.mjs`, and `npm --prefix frontend run build`.

## 4. Focused verification

- [x] 4.1 Run `uv run --extra dev pytest tests/test_opencode_adapter.py::test_provider_failures_are_recorded_without_retry_or_fallback tests/test_opencode_adapter.py::test_independent_review_is_read_only_and_cannot_self_review tests/test_opencode_adapter.py::test_review_fails_closed_when_external_directory_policy_is_unavailable tests/test_opencode_adapter.py::test_real_opencode_loads_deny_policy_with_managed_runtime_state tests/test_opencode_adapter.py::test_review_permission_config_is_versioned_and_fail_closed tests/test_opencode_adapter.py::test_real_confinement_e2e_implementer_and_read_only_review tests/test_workspace_isolation_and_agent_confinement.py tests/test_agent_runtime_confinement.py::test_darwin_profile_keeps_candidate_read_only_for_reviewer tests/test_agent_runtime_confinement.py::test_real_darwin_confinement_denies_writes_to_read_only_candidate tests/test_agent_runtime_confinement.py::test_attempt_state_is_private_sanitized_and_removed`; result: 28 passed, exit code 0. Also run the recovery pytest command from task 3.2, `uv run --extra dev pytest tests/test_code_review_recovery_api.py::test_code_review_recovery_authorization_is_run_bound tests/test_reentry_continuity_governance.py::test_code_review_provider_error_exposes_run_bound_recovery_without_redispatch` (3 passed, exit code 0), `node --test frontend/tests/code-review-recovery.test.mjs` (1 passed, exit code 0), and `npm --prefix frontend run build` (exit code 0; existing Angular optional-chain and bundle-budget warnings).
