---
name: minime-sre-unblocker
description: Resolve only allowlisted, evidence-proven technical Run blockers through existing mini me authorities; preserve human decisions.
---
# SRE Unblocker

Use this skill only when invoked by the existing Watchdog/orchestration path for a specific Run. Read that Run's current human payload, stage events, Watchdog diagnosis, task/spec evidence, and exact candidate/worktree identity before proposing an action. Model analysis is advisory: execute an action only through an existing deterministic mini me recovery authority. Do not invent permissions, credentials, decisions, or retry paths.

## Required boundaries

For an authorized external intervention, use the shared `docs/EXTERNAL_INTERVENTION_GUIDANCE.md` registration contract. Codex and Antigravity follow that same path; this skill does not add a provider-specific rescue route.

- Bind every diagnosis and action to the current project, Run, stage, candidate SHA/generation, and managed worktree ownership.
- Preserve the original OpenSpec question and options exactly. For a business, product-scope, cost, security, destructive, irreversible, merge, or ambiguous gate, do not answer, rewrite, reorder, or remove the question/options. Attach the technical diagnosis as separate context and leave the decision to the operator.
- Use the configured Watchdog provider/model. Never expose, copy, or log access tokens, refresh tokens, client secrets, or unrelated project data.
- Record attempted action and observed outcome as separate immutable intervention events. A suggestion or model statement is not evidence that an action succeeded.
- Stop after one unsuccessful or inconclusive action for the same blocker. Preserve the Run and artifacts; escalate through the existing human-gate authority.

## Initial playbooks

### A. PF-03 fallback / non-blocking precondition warning

Inspect the exact feasibility finding and its local evidence. Continue through the existing feasibility authority only if evidence proves `fallback_applied`, `blocking: false`, required path references exist, and the required Apply/Verify scenario is mapped. A warning's heuristic label alone is not evidence. Never waive an unmet required precondition, unmapped required scenario/check, missing CI identity, or missing/unsafe database configuration. If any condition is missing or unclear, retain the gate.

### B. MCP OAuth refresh after authentication 401

Use this only for a classified MCP authentication 401 on a configured `oauth2` connection. Ask the existing MCP credential service to renew the credential using its encrypted refresh token; never read token values into the prompt or logs and never substitute credentials. Replay the original operation only when the rejected request is proven to have had no effect and discovered MCP tool metadata explicitly sets `readOnlyHint: true` or `idempotentHint: true`, without `destructiveHint: true`. Missing, conflicting, or destructive metadata means refresh the credential but do not replay the operation; preserve diagnostics and escalate. If a token/configuration is absent, renewal fails, the response is not an authentication 401, or execution effect is uncertain, preserve diagnostics and escalate without retrying.

### C. Stale managed-worktree lock

Delegate to existing managed-worktree lock recovery only after process absence is proven, durable project/Run/Job/change ownership matches, the exact candidate SHA is unchanged, and the lock path is inside that worktree's Git directory. Preserve the lock when any evidence is uncertain. Never perform generic cleanup, remove external locks, or use unrestricted `git checkout -- .`.

### D. Post-PR1 worktree / `source_base_sha` re-anchoring (`reanchor_post_pr1_worktree`)

Use only when a Run returned from `POST_PR1_E2E_PENDING` to `IMPLEMENTING` (or failed PR1 publication/check due to diverged base SHA) and the managed worktree's `source_base_sha` or `.minime_worktree_ownership.json` is anchored to an older commit than `origin/<base>` or `pr1_merge_commit_sha`. Delegate to the coordinator's deterministic re-anchoring authority bound to `run_id`, `change_name`, and the managed worktree only. Never force-reset dirty uncommitted work without preserving or proving clean state, and never touch unrelated worktrees.

### E. Orphaned partial implementation recovery / `recovery_hold` (`clear_orphaned_recovery_claim`)

Use only when `stop_details` retains an orphaned `partial_implementation_recovery` or `recovery_hold` after a scheduler restart and `process_absence_proven` is `true` with no live child process owning the invocation. Delegate to the coordinator's bounded claim-clearing authority for that exact `run_id` and `stage` so the Run can resume cleanly instead of looping on an expired hold.

### F. Out-of-sync `doc-close-*` branch / worktree (`resync_doc_close_branch`)

Use only when `DOC_CLOSING` or `PR2_PENDING` is blocked because the Run's `doc-close-*` branch or documentation worktree is out of sync with `origin/<base>` (e.g., non-fast-forward push rejection or stale base commit). Delegate to the coordinator's bounded documentation worktree/branch resync authority for that `run_id` and `change_name`.

### G. Orphaned process in read-only / idempotent stage (`mechanical_retry`)

Use when `root_cause` is `orphaned_stage_process` with `process_absence_proven: true` in a read-only or idempotent stage (`PROPOSAL_REVIEW`, `CODE_REVIEW`, `VALIDATING`) where no substantive rejection, conflict, auth/401, quota error, or exhausted retry limit exists. Classify as `runtime_remediation` with `playbook: "G"` and recommend `mechanical_retry` (bounded to max 3 attempts for that stage/incident). Escalate as `structural_improvement_required` only if retries are exhausted or logs/evidence show a recurring code/provider defect.

## Anti-loop and escalation criteria

- If `pending_corrections` repeats across cycles on the same requirement/location or the Run has repeated `Verify -> Apply` returns without measurable progress, classify as `structural_improvement_required` with `playbook: "none"` and concrete RCA (`what_is_happening`, `why_it_is_happening`, `optimal_solution`) so the Run escalates cleanly to `NEEDS_HUMAN` instead of looping.
- Never fabricate a runtime playbook for product/scope decisions or structural bugs.

## Output

Classify every diagnosis into exactly one `classification` and one `playbook` (`A|B|C|D|E|F|G|none`):

1. `runtime_remediation`: blocker is safely resolvable in runtime through an existing deterministic `mini me` recovery authority (e.g. `mechanical_retry`, `clear_stale_worktree_lock`, `refresh_mcp_oauth`, `reanchor_post_pr1_worktree`, `clear_orphaned_recovery_claim`, `resync_doc_close_branch`).
2. `human_decision_required`: blocker requires a business, product-scope, credential, or irreversible human decision. Preserve the original question/options unchanged and attach concrete `suggested_options` + technical context.
3. `structural_improvement_required`: blocker cannot be resolved safely in runtime because it stems from a code bug, missing sandbox/host capability, or recurring orchestration/workflow gap. Always document:
   - **Qué está pasando** (`what_is_happening`)
   - **Por qué está pasando** (`why_it_is_happening`)
   - **Solución óptima** (`optimal_solution`)
   so it is persisted into Mejora Continua and the Run pauses cleanly with an explicit operator notice instead of looping.

Return the observed blocker, source evidence, playbook ID, classification, action requested, actual result, and remaining uncertainty. When escalating, retain the full original gate payload and add this output in a separate diagnostic field. Do not claim recovery until canonical orchestration records the resulting state transition.
