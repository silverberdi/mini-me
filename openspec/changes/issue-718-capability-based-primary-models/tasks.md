## 1. Trace and centralize stage eligibility

- [ ] 1.1 Trace profile save, catalog resolution, health/capacity policy, invocation claim, native Explore/Plan dispatch, and failure cleanup; identify current provider-specific branches and their consumers.
- [ ] 1.2 Implement a shared stage eligibility result covering role, integration, effective model, verified stage capability, authorization, health, bounded capacity evidence, and authorized budget; preserve harness, billing provider, account, model, and quota scope as distinct evidence.
- [ ] 1.3 Replace the Codex/Antigravity-only primary outcome/capacity restrictions with role-aware generic primary tracking; test fallback-role isolation, OpenCode primary outcomes, exact model/account/scope identity, and 60-second freshness in `pytest tests/test_provider_health.py tests/test_readonly_provider_capacity.py tests/test_generic_provider_adapters.py tests/test_agent_runner_multi_provider.py`.
- [ ] 1.4 Apply the eligibility result at profile save and before claim/dispatch; reject unsupported profiles with actionable reasons and keep valid Codex/Antigravity behavior covered by `pytest tests/test_project_f2_configuration_models.py tests/test_project_catalog_service.py tests/test_project_stage_creation_and_skills.py tests/test_agent_runner_multi_provider.py`.
- [ ] 1.5 Add focused failure-path coverage for post-claim ineligibility, terminal outcome persistence, idempotent claim release, no silent model substitution, and no orphaned `STARTED` attempt in `pytest tests/test_orchestration_continuity.py tests/test_agent_runner_multi_provider.py`.

## 2. Complete or explicitly deny OpenCode native Apply

- [ ] 2.1 Add an OpenRouter capacity observation source bound to billing account, exact model and quota scope; enforce adapter-verified source identity and 60-second expiry. Prove that `/models`, aggregate `/credits`, missing/stale observations, and fallback-role events cannot establish primary capacity in `pytest tests/test_generic_provider_adapters.py tests/test_provider_health.py tests/test_readonly_provider_capacity.py`.
- [ ] 2.2 Generalize primary budget reservation using a verified model price snapshot, explicit project/run authorization, input/output token ceilings, timeout, and invocation ownership; test reservation bounds, concurrency, idempotency, settlement, and rejection before claim in `pytest tests/test_budget_service.py tests/test_postgres_budget_concurrency.py tests/test_observed_cost_settlement.py`.
- [ ] 2.3 Trace and verify OpenCode CLI/headless invocation, native OpenSpec Apply workflow availability, editing/tool capabilities, enforceable token/timeout limits, output handling, and managed worktree confinement; cover deterministic capability rejection in `pytest tests/test_native_openspec_apply.py tests/test_opencode_adapter.py tests/test_f3_agent_runner_confinement.py`.
- [ ] 2.4 If all prerequisites are verified, connect OpenCode to native Apply through existing confinement and invocation ownership; otherwise return the specific missing-capability reason before claim. Add focused tests proving the selected branch and preventing catalog-only executors.

## 3. Enforce canonical reviewer independence and usage evidence

- [ ] 3.1 Execute a budget-authorized real M4/OpenRouter journey in an isolated candidate through Explore, planning, native Apply, Verify, and required review; capture invocation/result/effect evidence, capacity source and age, enforced bounds, effective model per stage, and cost settlement or explicit unavailability. Do not substitute a mock, rejection, or balance display for provider-backed positive evidence and do not modify/resume #254.
- [ ] 3.2 Execute a second compatible model from the same integration under the unchanged policy in an isolated candidate through review readiness; prove no model-name exception or policy-code change and retain the focused Codex/Antigravity regressions.
- [ ] 3.3 Normalize reviewer aliases to canonical effective model identity and enforce distinctness from both thinking and execution on save and dispatch; cover collisions with each author, aliases, same-billing-provider independence, and shared-thinking/execution in `pytest tests/test_project_f2_configuration_models.py tests/test_project_stage_creation_and_skills.py`.
- [ ] 3.4 Persist only invocation-attributable confirmed cost and explicit unavailable reasons; verify aggregate balances are not attributed as invocation cost with `pytest tests/test_observed_cost_settlement.py tests/test_dashboard_cost.py`.
- [ ] 3.5 Project effective model, billing provider, confirmed cost or unavailable reason per stage; run focused backend and frontend coverage `pytest tests/test_dashboard_cost.py` and `node --test frontend/tests/dashboard-capacity-balance.test.mjs` (plus any narrowly scoped new projection test).

## 4. Verify the candidate

- [ ] 4.1 Run the focused changed-file lint, backend tests, frontend tests, and strict native OpenSpec validation; keep commands scoped to touched modules/specs and capture exit codes and candidate SHA.
