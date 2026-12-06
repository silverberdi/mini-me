# Spec Delta

## MODIFIED Requirements

### Requirement: Execution job API surface
The system SHALL provide REST API endpoints to list, inspect, trigger, and cancel execution jobs for registered projects, including review and DeepSeek audit status, attempt histories, normalized outcomes, continuation decisions, blocker fingerprints and validation records, evidence diagnostics, handoffs, and NEEDS_HUMAN escalation details with secret redaction. Native invocation output SHALL be captured as a bounded, redacted extract in the existing `job_logs` persistence and remain available to the job log and Watchdog observation surfaces without streaming individual lines to PostgreSQL.

#### Scenario: Query job status via API
- **WHEN** a client sends `GET /projects/{project_id}/jobs` or `GET /jobs/{job_id}`
- **THEN** the API returns structured JSON with the job's current status, timestamps, candidate SHA, current executor, previous executors, attempt count, latest normalized outcome, progress classification, blocker status, continuation decision, reassignment count, summary check outcomes, review verdict, evidence diagnostics, audit status, audit risk rating, and escalation reason if in `NEEDS_HUMAN`.

#### Scenario: Query job execution logs via API
- **WHEN** a client sends `GET /jobs/{job_id}/logs`
- **THEN** the API returns the chronological, redacted log stream for the specified job without exposing provider secrets or API keys.

#### Scenario: Query job execution attempts via API
- **WHEN** a client sends `GET /jobs/{job_id}/attempts`
- **THEN** the API returns a structured list of all execution attempts for the job, including attempt number, executor role and model, start/end timestamps, outcome classification, deterministic progress signals, blocker fingerprints, corrective prompts, and generated handoff IDs.

#### Scenario: Query review details via API
- **WHEN** a client sends `GET /jobs/{job_id}/review`
- **THEN** the API returns structured JSON containing review status, reviewer identity, verdict, candidate SHA, evidence diagnostics (including `REVIEW_ENVIRONMENT_INVALID` if present), mixed authorship disclosure, and individual structured findings with severities.

#### Scenario: Query audit details via API
- **WHEN** a client sends `GET /jobs/{job_id}/audit`
- **THEN** the API returns structured JSON containing audit status (`AUDIT_COMPLETED`, `AUDIT_BLOCKED`, `AUDIT_FAILED`, etc.), overall risk (`low`, `medium`, `high`, `critical`), summary narrative, candidate SHA binding, error messages if any, and individual structured findings with severities, categories, and file locations with secret redaction.

#### Scenario: Native invocation output is persisted for diagnosis
- **WHEN** a native invocation succeeds, fails, or is interrupted
- **THEN** the runner persists a bounded redacted output extract in the existing `job_logs` table at periodic flush or attempt close/failure, and subsequent API and Watchdog observations can read that extract without a new table or line-by-line PostgreSQL stream.
