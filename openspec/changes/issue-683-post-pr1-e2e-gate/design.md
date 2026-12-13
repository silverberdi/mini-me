## Context

See `proposal.md` for motivation. Today `Project.deployment_preview` (`dict[str, Any]`) already exists in PostgreSQL (`src/minime/db/models.py`) and the domain model (`src/minime/domain/models.py`), `GitHubAdapter.get_check_run_status` already queries `/commits/{head_sha}/check-runs` with exact SHA filtering, and `OrchestrationCoordinator` already supports `pending_corrections` + `ProjectExecutionPolicy.max_correction_attempts` for returning a Run to `IMPLEMENTING`.

## Goals / Non-Goals

**Goals:**
- Reuse `Project.deployment_preview` without any destructive or unnecessary DB table migration.
- Expose minimal, ergonomic configuration (`enabled` toggle, default check `e2e-staging`, optional `e2e_check_name` override) in `ProjectConfigurationInput`, `ProjectConfigurationPatch`, and the frontend Projects form.
- Enforce exact-SHA (`merge_commit_sha` of `PR1`) post-merge E2E verification before `DOC_CLOSING`, with bounded return to `IMPLEMENTING` on `FAIL` and fail-closed blocking on exhausted retries, missing check, lookup errors, or SHA mismatch.

**Non-Goals:**
- Provisioning, running, or managing staging/production containers or deployments from `mini me`.
- Adding new arbitrary timeout or retry-counter settings when GitHub check status (`queued`/`in_progress`/`completed`) and `ProjectExecutionPolicy.max_correction_attempts` already exist.
- Redesigning pipeline stage cards into progress bars (tracked separately in issue `#684`).

## Decisions

1. **Reuse `Project.deployment_preview` with typed Pydantic validation (`ProjectDeploymentPreview`):**
   - Fields: `enabled: bool = False`, `e2e_check_name: str = "e2e-staging"`, `environment_name: str = "staging"`.
   - Exposed optionally on `ProjectConfigurationInput` and `ProjectConfigurationPatch`, and serialized in `public_project_payload` / `public_project_runtime_payload`.
   - Alternative considered: adding separate top-level DB columns on `projects` via Alembic migration. Rejected because `deployment_preview` already exists as JSON column in `projects` and avoids schema churn.

2. **Explicit stage `POST_PR1_E2E_PENDING` between `PR1_MERGED` and `DOC_CLOSING`:**
   - Adding `OrchestrationStage.POST_PR1_E2E_PENDING` makes waiting for staging E2E clearly distinguishable in the Run state, scheduler re-evaluation, and UI instead of overloading `PR1_MERGED` or `DOC_CLOSING`.
   - When `deployment_preview.enabled` is `False`, `PR1_MERGED` continues straight to `DOC_CLOSING` as before.
   - When `enabled` is `True`, `_confirm_pr_merged` captures `merge_commit_sha` into `stop_details["pr1_merge_commit_sha"]` and transitions to `POST_PR1_E2E_PENDING`.

3. **Distinguish active wait vs missing check vs `FAIL` vs `PASS`:**
   - While GitHub reports `status` in `{"queued", "in_progress", "pending"}`, or `status == "missing"` within a short initial dispatch grace window (`POST_PR1_E2E_MISSING_GRACE_SECONDS`, e.g. 180s from `PR1` merge), the Run stays in `POST_PR1_E2E_PENDING` waiting (not a human gate, so the scheduler re-polls on normal cadence).
   - Once `status == "missing"` exceeds the grace window, or GitHub lookup fails/returns an unexpected SHA, the Run pauses `fail-closed` with a human gate / clear blocker message and recorded evidence.
   - When `status == "completed"` and `conclusion == "success"`, evidence is saved in `stop_details["post_pr1_e2e_evidence"]` and the Run advances to `DOC_CLOSING`.
   - When `status == "completed"` and `conclusion` is failing (`failure`, `timed_out`, `cancelled`, `action_required`, `startup_failure`), `mini me` checks `post_pr1_e2e_correction_attempts` against `ProjectExecutionPolicy.max_correction_attempts`:
     - If within budget: records the failure evidence, clears superseded `pr1_number`, `pr1_url`, `pr1_merge_commit_sha`, `candidate_sha`, removes/archives the stale PR1 worktree so `IMPLEMENTING` starts fresh from updated `origin/<base_branch>`, appends the E2E failure details into `pending_corrections`, and transitions to `IMPLEMENTING`.
     - If exhausted: records a `fail-closed` human gate with the observable E2E evidence and does not start `PR2`.

## Risks / Trade-offs

- [GitHub Actions workflow uses `paths:` filter and does not trigger on a non-matching PR1] → `mini me` detects `missing` after the dispatch grace window and fails closed with clear evidence rather than silently skipping E2E or allowing `PR2` promotion of an untested SHA.
- [Scheduler polling frequency while waiting in `POST_PR1_E2E_PENDING`] → Reusing the existing scheduler loop when `status == "RUNNING"`/`"WAITING"` (or `POST_PR1_E2E_PENDING` without `human_gate`) avoids adding any new scheduler or background timer.
