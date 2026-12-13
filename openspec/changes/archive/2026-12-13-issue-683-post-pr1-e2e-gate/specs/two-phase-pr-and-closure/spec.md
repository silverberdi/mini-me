## ADDED Requirements

### Requirement: Post-PR1 E2E Gate Conditioned by Project Test Environment
When a project has `deployment_preview.enabled = true`, mini me SHALL capture the exact `merge_commit_sha` produced by merging `PR1` and SHALL wait before entering documentation closure (`DOC_CLOSING`, native `Sync`/`Archive`, and `PR2`) until the configured GitHub Check Run (`e2e_check_name`, defaulting to `e2e-staging`) finishes for that exact SHA. Mini me SHALL record observable check evidence (execution/check URL, environment label, SHA, status, and conclusion) on the Run. While the check is queued or in progress (or within the initial dispatch grace window after `PR1` merge), mini me SHALL wait without failing or advancing to `PR2`. When the check completes with `success` for the exact `merge_commit_sha`, mini me SHALL advance to `DOC_CLOSING` and `PR2`. When the check completes with a failing conclusion for the exact `merge_commit_sha` and the project's `max_correction_attempts` policy permits another attempt, mini me SHALL record the failure evidence, clean/retire the superseded `PR1` candidate pointers, and return the Run to `IMPLEMENTING` from updated `main` with corrective evidence context. When retry limits are exhausted, the check remains missing beyond the initial grace window, GitHub lookup fails, or the observed SHA mismatches `merge_commit_sha`, mini me SHALL keep the Run open and blocked fail-closed with the recorded evidence and SHALL NOT start `PR2` or close the remote Issue. Projects with `deployment_preview.enabled = false` SHALL proceed directly from `PR1_MERGED` to `DOC_CLOSING` without waiting. After `PR2` merges following E2E `PASS`, mini me SHALL execute its normal closure flow without triggering or running any production deployment.

#### Scenario: Project with test environment passes post-PR1 E2E check
- **WHEN** `PR1` merges for a project with `deployment_preview.enabled = true`
- **AND** the required check run completes with `success` for the exact `merge_commit_sha`
- **THEN** mini me records the observable evidence (`url`, `environment`, `sha`, `status`, `conclusion`)
- **AND** advances to `DOC_CLOSING` (`Sync`/`Archive`) and `PR2`.

#### Scenario: Failing post-PR1 E2E check returns Run to IMPLEMENTING within retry budget
- **WHEN** `PR1` merges for a project with `deployment_preview.enabled = true`
- **AND** the required check run completes with failure for the exact `merge_commit_sha`
- **AND** `max_correction_attempts` permits another correction cycle
- **THEN** mini me records the failure evidence, resets the superseded `PR1` candidate pointers, and returns the Run to `IMPLEMENTING` with corrective context from updated `main`
- **AND** does NOT start `PR2` or close the Issue.

#### Scenario: Exhausted retries, missing check, lookup error, or SHA mismatch blocks fail-closed
- **WHEN** E2E correction retries are exhausted, the check stays missing past the initial dispatch window, GitHub check lookup fails, or the observed SHA does not match `merge_commit_sha`
- **THEN** mini me keeps the Run open and blocked fail-closed with the observable evidence
- **AND** does NOT start `PR2` or close the Issue.

#### Scenario: Project without test environment keeps current flow
- **WHEN** `PR1` merges for a project with `deployment_preview.enabled = false`
- **THEN** mini me transitions directly from `PR1_MERGED` to `DOC_CLOSING` without waiting for any staging check.

#### Scenario: Production promotion remains outside mini me after PR2 merge
- **WHEN** `PR2` merges after post-PR1 E2E `PASS` and the project's external CI/CD observes that event
- **THEN** mini me completes its normal closure without requesting or executing any production deployment.
