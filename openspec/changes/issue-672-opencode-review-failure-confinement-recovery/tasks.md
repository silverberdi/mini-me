## 1. Failure classification

- [x] 1.1 Trace OpenCode error/result structures and update failure classification so permission/tool denial evidence takes precedence over incidental quota, rate-limit, 429, or 402 markers; preserve redacted causal diagnostics.
- [x] 1.2 Add focused `tests/test_opencode_adapter.py` cases for denial mixed with provider markers, true quota/authentication failures, timeout, and ambiguous process failure.

## 2. Read-only reviewer confinement

- [x] 2.1 Configure independent-review OpenCode invocations to deny external-directory access non-interactively while preserving access to the process-private HOME/XDG config, state, cache, temp, and runtime directories needed at startup; verify the managed `/run/minime-agent` bind and candidate-local prompt attachment remain accessible under the effective policy.
- [x] 2.2 Ensure the process confinement boundary prevents candidate writes on every supported host, and configure OpenCode review with a deny-by-default tool allowlist; refuse unverified permission schemas.
- [x] 2.3 Add focused tests proving the effective native policy is deny-by-default, the real confined OpenCode startup loads managed state, the candidate remains read-only on macOS, both permission-schema discovery and CLI preflight use the same read-only process confinement, and review fails closed when policy enforcement is unavailable. Cover the accepted `1.99.0` boundary (`tests/test_opencode_adapter.py::test_review_version_probe_uses_read_only_process_confinement`, `::test_review_version_probe_fails_closed_on_process_failure`, `::test_default_cli_preflight_uses_read_only_process_confinement`, `::test_v1_permission_schema_accepts_latest_minor_major_boundary`).
- [ ] 2.4 Run the opt-in provider-backed test `MINIME_RUN_LIVE_OPENCODE_EXTERNAL_DENIAL=1 MINIME_OPENCODE_REVIEW_MODEL=<DeepSeek Direct model> pytest tests/test_opencode_adapter.py::test_live_opencode_review_denies_external_directory_read`; observe the native tool denial, confirm no external file content or candidate mutation, and record the immutable SHA plus provider model and reported usage.

## 3. CODE_REVIEW provider recovery

- [x] 3.1 Connect `provider_error` results to the existing single-use, run- and attempt-bound recovery authorization and actionable operator presentation; each failed retry must pause without automatic re-dispatch.
- [x] 3.2 Add focused coordinator/API/UI-contract tests proving the actual `_run_code_review` provider failure is persisted with attempt and candidate identity, provider failure is visible, authorized recovery resumes only the same Run/candidate, invalid recovery cannot advance the Run, and persisted error/raw diagnostic values are redacted. `uv run --extra dev pytest tests/test_opencode_adapter.py tests/test_reentry_continuity_governance.py::test_new_code_review_provider_error_is_persisted_before_recovery_pause tests/test_reentry_continuity_governance.py::test_code_review_malformed_response_diagnostic_is_redacted tests/test_reentry_continuity_governance.py::test_code_review_provider_error_exposes_run_bound_recovery_without_redispatch tests/test_code_review_recovery_api.py::test_code_review_recovery_authorization_is_run_bound` passed (45 passed, 1 live test skipped, exit code 0); `node --test frontend/tests/code-review-recovery.test.mjs` passed (1 test, exit code 0); `npm --prefix frontend run build` passed (exit code 0; existing Angular optional-chain and bundle-budget warnings).

## 4. Focused verification

- [ ] 4.1 Run focused adapter/confinement, coordinator persistence/redaction/recovery, and UI contract checks; run the opt-in live denial test on the server against this exact candidate SHA. Record exact commands and outcomes after execution.
