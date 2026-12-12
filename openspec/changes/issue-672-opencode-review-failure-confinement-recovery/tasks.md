## 1. Failure classification

- [x] 1.1 Trace OpenCode error/result structures and update failure classification so permission/tool denial evidence takes precedence over incidental quota, rate-limit, 429, or 402 markers; preserve redacted causal diagnostics.
- [ ] 1.2 Add focused `tests/test_opencode_adapter.py` cases for structured tool denial, true quota/authentication failures with unrelated denial wording, timeout, and ambiguous unstructured process failure.

## 2. Read-only reviewer confinement

- [x] 2.1 Configure independent-review OpenCode invocations to deny external-directory access non-interactively while preserving access to the process-private HOME/XDG config, state, cache, temp, and runtime directories needed at startup; verify the managed `/run/minime-agent` bind and candidate-local prompt attachment remain accessible under the effective policy.
- [x] 2.2 Ensure the process confinement boundary prevents candidate writes on every supported host, and configure OpenCode review with a deny-by-default tool allowlist; refuse unverified permission schemas.
- [ ] 2.3 Add focused tests proving the effective native policy is deny-by-default, confined OpenCode startup loads managed state, candidate writes are denied by real process confinement on macOS and Linux, both version probes use the same read-only confinement, and review fails closed when policy enforcement is unavailable. Cover accepted `1.99.0` (`tests/test_agent_runtime_confinement.py::test_real_bubblewrap_denies_writes_to_read_only_candidate`, plus existing Darwin and adapter tests).
- [ ] 2.4 Re-run the opt-in provider-backed external denial test against the new final candidate SHA. The previous run on implementation SHA `ed7f30865d0a6a6a20ea70ecc3f82b930a3e7713` observed denial, no external content, a clean candidate, 65 output tokens, unknown input tokens and cost USD 0.000294642; it does not certify subsequent candidate commits.

## 3. CODE_REVIEW provider recovery

- [x] 3.1 Connect `provider_error` results to the existing single-use, run- and attempt-bound recovery authorization and actionable operator presentation; each failed retry must pause without automatic re-dispatch.
- [x] 3.2 Add focused coordinator/API/UI-contract tests proving the actual `_run_code_review` provider failure is persisted with attempt and candidate identity, provider failure is visible, authorized recovery resumes only the same Run/candidate, invalid recovery cannot advance the Run, and persisted error/raw diagnostic values are redacted. `uv run --extra dev pytest tests/test_opencode_adapter.py tests/test_reentry_continuity_governance.py::test_new_code_review_provider_error_is_persisted_before_recovery_pause tests/test_reentry_continuity_governance.py::test_code_review_malformed_response_diagnostic_is_redacted tests/test_reentry_continuity_governance.py::test_code_review_provider_error_exposes_run_bound_recovery_without_redispatch tests/test_code_review_recovery_api.py::test_code_review_recovery_authorization_is_run_bound` passed (45 passed, 1 live test skipped, exit code 0); `node --test frontend/tests/code-review-recovery.test.mjs` passed (1 test, exit code 0); `npm --prefix frontend run build` passed (exit code 0; existing Angular optional-chain and bundle-budget warnings).

## 4. Focused verification

- [ ] 4.1 Re-run the focused adapter, Linux/macOS confinement, coordinator persistence/redaction/recovery, UI contract and strict OpenSpec validation checks after the classifier and platform proof changes; repeat provider-backed denial evidence on the final candidate SHA.
