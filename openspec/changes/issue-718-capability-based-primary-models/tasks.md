## 1. Trace and centralize stage eligibility

- [ ] 1.1 Trace profile save, catalog resolution, health/capacity policy, invocation claim, native Explore/Plan dispatch, and failure cleanup; identify current provider-specific branches and their consumers.
- [ ] 1.2 Implement a shared stage eligibility result covering integration, effective model, verified stage capability, authorization, health, bounded capacity, and budget; preserve harness, billing provider, and model as distinct evidence.
- [ ] 1.3 Apply the eligibility result at profile save and before claim/dispatch; reject unsupported profiles with actionable reasons and keep valid Codex/Antigravity behavior covered by `pytest tests/test_project_f2_configuration_models.py tests/test_project_catalog_service.py tests/test_project_stage_creation_and_skills.py tests/test_agent_runner_multi_provider.py tests/test_provider_health.py tests/test_readonly_provider_capacity.py`.
- [ ] 1.4 Add focused failure-path coverage for post-claim ineligibility, terminal outcome persistence, idempotent claim release, no silent model substitution, and no orphaned `STARTED` attempt in `pytest tests/test_orchestration_continuity.py tests/test_agent_runner_multi_provider.py`.

## 2. Complete or explicitly deny OpenCode native Apply

- [ ] 2.1 Trace and verify OpenCode CLI/headless invocation, native OpenSpec Apply workflow availability, editing/tool capabilities, output handling, and managed worktree confinement; cover deterministic capability rejection in `pytest tests/test_native_openspec_apply.py tests/test_opencode_adapter.py tests/test_f3_agent_runner_confinement.py`.
- [ ] 2.2 If all prerequisites are verified, connect OpenCode to native Apply through existing confinement and invocation ownership; otherwise return the specific missing-capability reason before claim. Add focused tests proving the selected branch and preventing catalog-only executors.
- [ ] 2.3 Execute an authorized, budget-bounded real provider journey in an isolated repository/candidate through Explore, planning, Apply, Verify, and required review; capture invocation/result/effect evidence, effective model per stage, and confirm no production mutation and no #254 resume. Run only the pertinent integration/E2E spec and report any unavailable provider capability without substituting mocks for real E2E evidence.

## 3. Enforce canonical reviewer independence and usage evidence

- [ ] 3.1 Normalize reviewer aliases to canonical effective model identity and enforce distinctness from thinking and execution on save and dispatch; cover same-billing-provider and shared-thinking/execution cases in focused tests such as `pytest tests/test_project_f2_configuration_models.py tests/test_project_stage_creation_and_skills.py`.
- [ ] 3.2 Persist only invocation-attributable confirmed cost and explicit unavailable reasons; verify aggregate balances are not attributed as invocation cost with `pytest tests/test_observed_cost_settlement.py tests/test_dashboard_cost.py`.
- [ ] 3.3 Project effective model, billing provider, confirmed cost or unavailable reason per stage; run focused backend and frontend coverage `pytest tests/test_dashboard_cost.py` and `node --test frontend/tests/dashboard-capacity-balance.test.mjs` (plus any narrowly scoped new projection test).

## 4. Verify the candidate

- [ ] 4.1 Run the focused changed-file lint, backend tests, frontend tests, and strict native OpenSpec validation; keep commands scoped to touched modules/specs and capture exit codes and candidate SHA.
