"""Domain models for mini me."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Generic, TypeVar

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    computed_field,
    field_validator,
    model_validator,
)

from minime.domain.enums import (
    ActionRiskLevel,
    AttemptProductivityClass,
    AuditFindingSeverity,
    AuditRiskLevel,
    AuditStatus,
    AuthEventType,
    BlockerValidationVerdict,
    CapacitySignalSource,
    ChangeStatus,
    ClassificationCompleteness,
    ClassificationStage,
    ContinuationDecision,
    EventType,
    EvidenceDiagnosticStatus,
    ExecutionOutcome,
    ExternalActionObservation,
    ExternalActionStatus,
    ExternalActionType,
    ExternalOutcome,
    ExternalReasonCode,
    FindingSeverity,
    GitOperationStatus,
    HumanGate,
    IntakeWorkspaceCreationState,
    IntakeWorkspacePublicationState,
    JobStatus,
    LockSafetyStatus,
    OperatorActionErrorCode,
    OperatorActionStatus,
    OperatorActionType,
    OrchestrationStage,
    OrchestrationStopOutcome,
    PremiumProviderReasonCode,
    PreviewStatus,
    ProgressClassification,
    ProjectOnboardingStatus,
    ProjectStatus,
    ProjectType,
    ProviderHealthStatus,
    ProviderResultClass,
    PullRequestLookupState,
    ReadinessState,
    RecoveryClassification,
    RecoveryDecisionStatus,
    RecoverySource,
    RemediationFailureCode,
    RemediationStatus,
    RetrySafety,
    ReviewStatus,
    ReviewVerdict,
    SagaStatus,
    SagaType,
    SchedulerMode,
    TaskClass,
    TaskComplexity,
    TaskSurfaceKind,
    ValidationVerdict,
    WorkspaceOperation,
    WorkspaceRole,
    WorktreeCreationState,
)


def utc_now() -> datetime:
    """Return the current datetime with UTC timezone."""
    return datetime.now(UTC)


def _is_valid_git_branch_name(value: str) -> bool:
    if not isinstance(value, str) or not value or value.startswith("-"):
        return False
    try:
        result = subprocess.run(
            ["git", "check-ref-format", "--branch", value],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def generate_uuid() -> str:
    """Generate a UUID4 hex string."""
    return str(uuid.uuid4())


class ProjectTestDatabase(BaseModel):
    """Non-secret identity and host environment reference for a project's PostgreSQL test DB."""

    model_config = ConfigDict(extra="forbid")

    host: str = Field(min_length=1, max_length=255)
    port: int = Field(ge=1, le=65535)
    database_name: str = Field(min_length=1, max_length=63)
    url_env: str = Field(min_length=1, max_length=128)
    production_database_names: list[str] = Field(default_factory=list)

    @field_validator("host")
    @classmethod
    def validate_host(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not normalized or any(char in normalized for char in "/\\@:#? "):
            raise ValueError("test database host must be a hostname or IP address only")
        return normalized

    @field_validator("database_name")
    @classmethod
    def validate_database_name(cls, value: str) -> str:
        normalized = value.strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$-]{0,62}", normalized):
            raise ValueError("test database name must be a safe PostgreSQL database identifier")
        if normalized.casefold() == "minime":
            raise ValueError("Mini Me databases cannot be configured as a project test database")
        return normalized

    @field_validator("url_env")
    @classmethod
    def validate_url_environment_name(cls, value: str) -> str:
        normalized = value.strip()
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*_TEST_DATABASE_URL", normalized):
            raise ValueError("test database URL reference must end in _TEST_DATABASE_URL")
        return normalized

    @field_validator("production_database_names")
    @classmethod
    def validate_production_database_names(cls, values: list[str]) -> list[str]:
        normalized: list[str] = []
        for value in values:
            name = value.strip()
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$-]{0,62}", name):
                raise ValueError("production database names must be safe PostgreSQL identifiers")
            if name.casefold() not in {item.casefold() for item in normalized}:
                normalized.append(name)
        return normalized

    @model_validator(mode="after")
    def validate_not_production_database(self) -> "ProjectTestDatabase":
        if self.database_name.casefold() in {
            name.casefold() for name in self.production_database_names
        }:
            raise ValueError("test database name cannot match a configured production database")
        return self


class Project(BaseModel):
    """Project domain model with immutable internal project_id."""

    project_id: str
    display_name: str
    repository: str
    project_type: ProjectType = ProjectType.BROWNFIELD
    base_branch: str = "main"
    openspec_path: str = "openspec"
    implementer: str = "codex"
    reviewer: str = "antigravity"
    checks: list[dict[str, Any]] = Field(default_factory=list)
    test_database: ProjectTestDatabase | None = None
    external_providers_allowed: list[str] = Field(
        default_factory=lambda: ["codex", "antigravity", "deepseek"]
    )
    independent_audit_required: bool = False
    strict_validation_required: bool = True
    verify_gate_required: bool = True
    sync_gate_required: bool = True
    archive_gate_required: bool = True
    deployment_preview: dict[str, Any] = Field(default_factory=dict)
    deployment_production: dict[str, Any] = Field(default_factory=dict)
    onboarding_status: ProjectOnboardingStatus = ProjectOnboardingStatus.CONFIGURED
    onboarding_reasons: list[str] = Field(default_factory=list)
    provider_connections: dict[str, Any] = Field(default_factory=dict)
    agent_profiles: dict[str, Any] = Field(default_factory=dict)
    execution_policy: dict[str, Any] = Field(default_factory=dict)
    onboarding_checkpoint: dict[str, Any] = Field(default_factory=dict)
    status: ProjectStatus = ProjectStatus.ACTIVE
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    def effective_execution_provider(self) -> str:
        """Authoritative execution provider derived from agent_profiles.execution with legacy fallback."""
        profile = (self.agent_profiles or {}).get("execution")
        if isinstance(profile, dict):
            provider = str(profile.get("provider_id") or profile.get("agent_id") or "").strip()
            if provider:
                return provider
        return self.implementer

    def effective_review_provider(self) -> str:
        """Authoritative review provider derived from agent_profiles.independent_review with legacy fallback."""
        profile = (self.agent_profiles or {}).get("independent_review")
        if isinstance(profile, dict):
            provider = str(profile.get("provider_id") or profile.get("agent_id") or "").strip()
            if provider:
                return provider
        return self.reviewer

    def sync_role_providers_from_profiles(self) -> None:
        """Keep projected implementer/reviewer fields aligned with agent_profiles."""
        if self.agent_profiles:
            self.implementer = self.effective_execution_provider()
            self.reviewer = self.effective_review_provider()


class ProjectProviderConnection(BaseModel):
    """Non-secret connection metadata for one project/provider responsibility."""

    model_config = ConfigDict(extra="forbid")

    provider_id: str
    repository_url: str
    auth_mode: str
    secret_reference: str | None = None

    @model_validator(mode="after")
    def validate_github_connection(self) -> "ProjectProviderConnection":
        if self.provider_id != "github":
            raise ValueError("Only the GitHub provider is implemented in F2")
        if self.auth_mode not in {"environment_app", "project_app"}:
            raise ValueError("auth_mode must be environment_app or project_app")
        if self.auth_mode == "environment_app" and self.secret_reference:
            raise ValueError("environment_app connections cannot reference project credentials")
        return self


class ProjectAgentProfile(BaseModel):
    """A selected, catalog-resolved agent capability profile; no free-form command."""

    model_config = ConfigDict(extra="forbid")

    agent_id: str = Field(min_length=1, max_length=64)
    model_id: str = Field(min_length=1, max_length=128)
    provider_id: str | None = Field(default=None, min_length=1, max_length=128)
    harness_id: str | None = Field(default=None, min_length=1, max_length=128)
    route: str | None = Field(default=None, min_length=1, max_length=128)
    effort: str = Field(min_length=1, max_length=32)
    workflows: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)


class ProjectExecutionPolicy(BaseModel):
    """Finite per-project review and correction limits."""

    model_config = ConfigDict(extra="forbid")

    max_review_rounds: int = Field(default=3, ge=1, le=5)
    max_correction_attempts: int = Field(default=1, ge=0, le=3)
    code_review_policy: str = Field(default="risk_based", pattern="^(required|risk_based|disabled)$")
    is_executor: bool = False
    rotation_enabled: bool = False
    effective_pause: bool = False
    global_pause: bool = False


class ProjectGitHubAppCredentials(BaseModel):
    """Transient authenticated intake; private key is never persisted in PostgreSQL."""

    app_id: str
    installation_id: str
    private_key: SecretStr


class ProjectDeploymentPreview(BaseModel):
    """Optional test environment configuration for post-PR1 E2E gating."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    environment_name: str = "staging"
    e2e_check_name: str = "e2e-staging"

    @field_validator("environment_name", mode="before")
    @classmethod
    def normalize_environment_name(cls, value: Any) -> str:
        text = str(value or "").strip()
        return text or "staging"

    @field_validator("e2e_check_name", mode="before")
    @classmethod
    def normalize_e2e_check_name(cls, value: Any) -> str:
        text = str(value or "").strip()
        return text or "e2e-staging"


class ProjectConfigurationInput(BaseModel):
    """Validated shared contract for project configuration before persistence."""

    model_config = ConfigDict(extra="forbid")

    project_id: str
    display_name: str
    project_type: ProjectType
    repository: str
    base_branch: str = "main"
    provider_connections: dict[str, ProjectProviderConnection]
    agent_profiles: dict[str, ProjectAgentProfile]
    execution_policy: ProjectExecutionPolicy = Field(default_factory=ProjectExecutionPolicy)
    deployment_preview: ProjectDeploymentPreview = Field(default_factory=ProjectDeploymentPreview)
    test_database: ProjectTestDatabase | None = None
    github_app_credentials: ProjectGitHubAppCredentials | None = None

    @model_validator(mode="after")
    def validate_required_profiles(self) -> "ProjectConfigurationInput":
        expected = {"thinking", "execution", "independent_review", "fallback"}
        missing = expected - set(self.agent_profiles)
        if missing:
            raise ValueError("Missing agent profiles: " + ", ".join(sorted(missing)))
        unknown = set(self.agent_profiles) - expected
        if unknown:
            raise ValueError("Unknown agent profiles: " + ", ".join(sorted(unknown)))
        if not self.project_id.strip() or not self.display_name.strip():
            raise ValueError("project_id and display_name are required")
        if not self.repository.strip():
            raise ValueError("repository is required")
        if not self.base_branch.strip():
            raise ValueError("base_branch must not be empty")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", self.project_id):
            raise ValueError("project_id must be a safe 1-64 character identifier")
        if not {"tickets", "git_pr"}.issubset(self.provider_connections):
            raise ValueError("tickets and git_pr provider connections are required")
        if set(self.provider_connections) - {"tickets", "git_pr"}:
            raise ValueError("Only tickets and git_pr provider responsibilities are supported in F2")
        for connection in self.provider_connections.values():
            if connection.auth_mode == "project_app" and not (
                connection.secret_reference or self.github_app_credentials
            ):
                raise ValueError("project_app connections require credentials or a protected reference")
            if connection.secret_reference and not self.github_app_credentials:
                raise ValueError("secret references are server-owned and cannot be supplied by operators")
        if self.github_app_credentials and not any(
            connection.auth_mode == "project_app"
            for connection in self.provider_connections.values()
        ):
            raise ValueError("GitHub App credentials were supplied but no connection selects project_app")
        return self

    @field_validator("base_branch")
    @classmethod
    def validate_base_branch(cls, value: str) -> str:
        if not _is_valid_git_branch_name(value):
            raise ValueError("base_branch must be a valid Git branch name")
        return value


class ProjectConfigurationPatch(BaseModel):
    """Mutable project configuration fields; identity is intentionally omitted."""

    model_config = ConfigDict(extra="forbid")

    display_name: str | None = None
    base_branch: str | None = None
    provider_connections: dict[str, ProjectProviderConnection] | None = None
    agent_profiles: dict[str, ProjectAgentProfile] | None = None
    execution_policy: ProjectExecutionPolicy | None = None
    deployment_preview: ProjectDeploymentPreview | None = None
    test_database: ProjectTestDatabase | None = None
    github_app_credentials: ProjectGitHubAppCredentials | None = None

    @model_validator(mode="after")
    def require_changes(self) -> "ProjectConfigurationPatch":
        if not self.model_fields_set - {"github_app_credentials"}:
            raise ValueError("at least one project setting must be provided")
        if self.display_name is not None and not self.display_name.strip():
            raise ValueError("display_name must not be empty")
        if self.base_branch is not None and not self.base_branch.strip():
            raise ValueError("base_branch must not be empty")
        if self.provider_connections is not None:
            if not {"tickets", "git_pr"}.issubset(self.provider_connections):
                raise ValueError("tickets and git_pr provider connections are required")
            if set(self.provider_connections) - {"tickets", "git_pr"}:
                raise ValueError("Only tickets and git_pr provider responsibilities are supported in F2")
        if self.agent_profiles is not None:
            expected = {"thinking", "execution", "independent_review", "fallback"}
            missing = expected - set(self.agent_profiles)
            if missing:
                raise ValueError("Missing agent profiles: " + ", ".join(sorted(missing)))
            unknown = set(self.agent_profiles) - expected
            if unknown:
                raise ValueError("Unknown agent profiles: " + ", ".join(sorted(unknown)))
        for connection in (self.provider_connections or {}).values():
            if connection.secret_reference and not self.github_app_credentials:
                raise ValueError("secret references are server-owned and cannot be supplied by operators")
            if connection.auth_mode == "project_app" and not (
                connection.secret_reference or self.github_app_credentials
            ):
                raise ValueError("project_app connections require credentials or an existing reference")
        return self

    @field_validator("base_branch")
    @classmethod
    def validate_base_branch(cls, value: str | None) -> str | None:
        if value is not None and not _is_valid_git_branch_name(value):
            raise ValueError("base_branch must be a valid Git branch name")
        return value


class ProjectBinding(BaseModel):
    """Durable project-repository-work binding model."""

    binding_id: str = Field(default_factory=generate_uuid)
    project_id: str
    repository: str
    github_issue_number: int | None = None
    github_project_item_id: str | None = None
    github_pr_number: int | None = None
    github_pr_url: str | None = None
    openspec_change_name: str
    is_valid: bool = True
    mismatch_reasons: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class PullRequestLookupResult(BaseModel):
    """Explicit remote PR lookup state; absence is never represented by None alone."""

    state: PullRequestLookupState
    pull_request: dict[str, Any] | None = None
    detail: str | None = None


T = TypeVar("T")


class ExternalActionResult(BaseModel, Generic[T]):
    """Unified fail-closed result container for external operations and queries."""

    outcome: ExternalOutcome
    source_adapter: str
    reason_code: ExternalReasonCode = ExternalReasonCode.EXECUTION_SUCCESS
    retry_safety: RetrySafety = RetrySafety.UNKNOWN
    provider_detail: str | None = None
    data: T | None = None
    observed_evidence: dict[str, Any] = Field(default_factory=dict)
    error_message: str | None = None
    external_id: str | None = None
    operation_key: str | None = None
    timestamp: datetime = Field(default_factory=utc_now)

    @property
    def is_success(self) -> bool:
        return self.outcome == ExternalOutcome.SUCCESS

    @property
    def is_failure(self) -> bool:
        return self.outcome == ExternalOutcome.FAILURE

    @property
    def is_unknown_or_ambiguous(self) -> bool:
        return self.outcome in (ExternalOutcome.UNKNOWN, ExternalOutcome.AMBIGUOUS)

    @property
    def is_retry_authorized(self) -> bool:
        return self.retry_safety == RetrySafety.SAFE


class Change(BaseModel):
    """OpenSpec change domain model."""

    change_id: str = Field(default_factory=generate_uuid)
    project_id: str
    name: str
    status: ChangeStatus = ChangeStatus.DISCOVERED
    stage: str | None = None
    schema_name: str = "spec-driven"
    proposal_path: str | None = None
    tasks_path: str | None = None
    design_path: str | None = None
    specs_paths: list[str] = Field(default_factory=list)
    last_readiness_status: ReadinessState = ReadinessState.NOT_READY
    last_readiness_reasons: list[str] = Field(default_factory=list)
    discovered_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    latest_classification_snapshot_id: str | None = None


class ReadinessCheck(BaseModel):
    """Individual readiness check outcome."""

    name: str
    passed: bool
    reason: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class ReadinessEvaluation(BaseModel):
    """Result of Definition of Ready (DoR) evaluation."""

    change_id: str
    project_id: str
    status: ReadinessState
    is_ready: bool
    unmet_reasons: list[str] = Field(default_factory=list)
    checks: list[ReadinessCheck] = Field(default_factory=list)
    evaluated_at: datetime = Field(default_factory=utc_now)


class Event(BaseModel):
    """Durable operational and audit event."""

    event_id: str = Field(default_factory=generate_uuid)
    event_type: EventType
    project_id: str | None = None
    change_id: str | None = None
    operation_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=utc_now)


class IntegrityAudit(BaseModel):
    """Point-in-time OpenSpec integrity audit result."""

    audit_id: str = Field(default_factory=generate_uuid)
    project_id: str
    executed_at: datetime = Field(default_factory=utc_now)
    overall_status: str = "UNKNOWN"
    findings: list[dict[str, Any]] = Field(default_factory=list)
    evidence_gaps: list[str] = Field(default_factory=list)


class MetricFact(BaseModel):
    """Timestamped fact for calculating cycle/lead time and attempt metrics."""

    fact_id: str = Field(default_factory=generate_uuid)
    metric_name: str
    project_id: str | None = None
    change_id: str | None = None
    stage: str | None = None
    duration_ms: int | None = None
    fact_value: float | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    recorded_at: datetime = Field(default_factory=utc_now)


class Job(BaseModel):
    """Durable execution job state for an implementation pipeline run."""

    job_id: str = Field(default_factory=generate_uuid)
    project_id: str
    change_name: str
    status: JobStatus = JobStatus.QUEUED
    implementer_role: str
    candidate_sha: str | None = None
    base_sha: str | None = None
    error_message: str | None = None
    waiting_provider: str | None = None
    capacity_block_reason: str | None = None
    recovery_blocked_reason: str | None = None
    expected_reset_at: datetime | None = None
    attempt_count: int = 1
    reassignment_count: int = 0
    current_executor: str | None = None
    latest_outcome: ExecutionOutcome | None = None
    latest_progress: ProgressClassification | None = None
    continuation_decision: ContinuationDecision | None = None
    is_mixed_authorship: bool = False
    escalation_reason: str | None = None
    classification_snapshot_id: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class RemediationContract(BaseModel):
    """Immutable, canonical authorization payload for one remediation identity."""

    contract_version: str = Field(min_length=1, max_length=32)
    run_id: str = Field(min_length=1, max_length=64)
    source_candidate_generation: int = Field(gt=0)
    source_candidate_sha: str = Field(min_length=1, max_length=64)
    source_candidate_base_sha: str = Field(min_length=1, max_length=64)
    change_name: str = Field(min_length=1, max_length=128)
    objective: str = Field(min_length=1, max_length=4000)
    allowed_paths: list[str] = Field(min_length=1)
    protected_paths: list[str] = Field(default_factory=list)
    required_outcomes: list[str] = Field(default_factory=list)
    verification_commands: list[str] = Field(default_factory=list)
    stop_conditions: list[str] = Field(default_factory=list)
    context: dict[str, Any] = Field(default_factory=dict)
    known_failures: list[str] = Field(default_factory=list)
    implementation_constraints: list[str] = Field(default_factory=list)

    model_config = ConfigDict(frozen=True, extra="forbid")

    def canonical_payload(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    def canonical_json(self) -> str:
        return json.dumps(
            self.canonical_payload(), sort_keys=True, separators=(",", ":"), ensure_ascii=True
        )

    def contract_hash(self) -> str:
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()


class CandidateRemediation(BaseModel):
    """Durable remediation request and resulting candidate identity."""

    remediation_id: str = Field(default_factory=generate_uuid)
    run_id: str
    job_id: str
    source_candidate_id: str
    source_generation: int
    source_candidate_sha: str
    source_base_sha: str
    contract_version: str
    contract_hash: str
    contract_payload: dict[str, Any]
    status: RemediationStatus = RemediationStatus.ADMITTED
    failure_code: RemediationFailureCode | None = None
    failure_reason: str | None = None
    workspace_path: str | None = None
    branch_name: str | None = None
    authorized_paths: list[str] = Field(default_factory=list)
    tree_fingerprint: str | None = None
    result_candidate_id: str | None = None
    result_generation: int | None = None
    result_candidate_sha: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class JobAttempt(BaseModel):
    """Durable execution attempt record for an executor run."""

    attempt_id: str = Field(default_factory=generate_uuid)
    job_id: str
    attempt_number: int
    executor_role: str
    model_identity: str
    start_sha: str | None = None
    end_sha: str | None = None
    normalized_outcome: ExecutionOutcome
    progress_classification: ProgressClassification | None = None
    continuation_decision: ContinuationDecision | None = None
    corrective_retries_count: int = 0
    same_outcome_streak: int = 1
    same_blocker_fingerprint_streak: int = 0
    started_at: datetime = Field(default_factory=utc_now)
    completed_at: datetime | None = None
    duration_ms: int | None = None
    corrective_prompt: str | None = None
    task_class: TaskClass | None = None
    productivity_class: AttemptProductivityClass | None = None
    premium_reason_code: PremiumProviderReasonCode | None = None
    is_same_sha_duplicate: bool = False
    error_details: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class BlockerClaim(BaseModel):
    """Durable validated blocker claim record."""

    claim_id: str = Field(default_factory=generate_uuid)
    job_id: str
    attempt_id: str
    blocker_type: str
    blocker_fingerprint: str
    affected_requirement: str | None = None
    failing_invariant: str | None = None
    evidence: dict[str, Any] = Field(default_factory=dict)
    attempted_remediation: str | None = None
    rationale: str | None = None
    is_agent_solvable: bool = True
    validation_verdict: BlockerValidationVerdict
    validation_rationale: str | None = None
    available_integration_points: list[dict[str, Any]] | list[str] | dict[str, Any] = Field(
        default_factory=list
    )
    created_at: datetime = Field(default_factory=utc_now)


class BlockerClaimPayload(BaseModel):
    """Parsed structured blocker payload from executor output."""

    blocker_type: str
    location: str | None = None
    affected_requirement: str | None = None
    failing_invariant: str | None = None
    evidence: dict[str, Any] | str | None = None
    attempted_remediation: str | None = None
    rationale: str | None = None
    is_agent_solvable: bool = True
    normalized_reason_code: str | None = None


class JobHandoff(BaseModel):
    """Durable structured handoff payload for executor takeover."""

    handoff_id: str = Field(default_factory=generate_uuid)
    job_id: str
    from_attempt_id: str
    to_attempt_id: str | None = None
    from_executor: str
    to_executor: str
    worktree_path: str
    base_sha: str
    candidate_sha: str
    completed_tasks: list[str] = Field(default_factory=list)
    remaining_tasks: list[str] = Field(default_factory=list)
    manifest_summary: dict[str, Any] = Field(default_factory=dict)
    checks_summary: dict[str, Any] = Field(default_factory=dict)
    blockers_summary: dict[str, Any] = Field(default_factory=dict)
    architectural_notes: dict[str, Any] = Field(default_factory=dict)
    do_not_redo_guidance: list[str] = Field(default_factory=list)
    authorship_history: list[dict[str, Any]] = Field(default_factory=list)
    is_consumed: bool = False
    created_at: datetime = Field(default_factory=utc_now)


class CandidateManifest(BaseModel):
    """Cryptographic and structural worktree manifest for candidate review."""

    manifest_id: str = Field(default_factory=generate_uuid)
    job_id: str
    attempt_id: str | None = None
    candidate_sha: str
    tracked_files: list[dict[str, Any]] = Field(default_factory=list)
    staged_files: list[dict[str, Any]] = Field(default_factory=list)
    untracked_files: list[dict[str, Any]] = Field(default_factory=list)
    deleted_files: list[str] = Field(default_factory=list)
    total_files_count: int = 0
    manifest_hash: str
    created_at: datetime = Field(default_factory=utc_now)


class CandidateAuthorship(BaseModel):
    """Author contribution record across execution attempts."""

    authorship_id: str = Field(default_factory=generate_uuid)
    job_id: str
    agent_role: str
    model_identity: str
    attempt_number: int
    files_touched: list[str] = Field(default_factory=list)
    is_primary_author: bool = False
    created_at: datetime = Field(default_factory=utc_now)


class EvidenceDiagnostic(BaseModel):
    """Machine-readable evidence and environment execution diagnostic."""

    diagnostic_id: str = Field(default_factory=generate_uuid)
    job_id: str
    attempt_id: str | None = None
    stage_type: str
    check_name: str | None = None
    diagnostic_status: EvidenceDiagnosticStatus
    environment_identity: str
    candidate_sha: str
    reason: str | None = None
    evidence_reference: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


AUTHORITATIVE_PRICING_SOURCES: frozenset[str] = frozenset(
    {
        "operator_verified",
        "openrouter_catalog_verified",
        "openrouter_catalog_api",
        "deepseek_official_pricing",
    }
)


class OpenRouterPricingSnapshot(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    snapshot_id: str = Field(alias="id")
    canonical_model_identity: str
    routed_model_identity: str
    prompt_price_per_token: Decimal
    output_price_per_token: Decimal
    additional_cost_per_request: Decimal = Field(default_factory=lambda: Decimal("0.0"))
    currency: str = "USD"
    source: str = "openrouter_catalog_api"
    provider: str = "openrouter"
    account_fingerprint: str | None = None
    billing_origin: str = "openrouter"
    observed_at: datetime = Field(default_factory=utc_now)
    created_at: datetime = Field(default_factory=utc_now)

    @property
    def is_verified(self) -> bool:
        if self.provider == "deepseek":
            return self.source in {"operator_verified", "deepseek_official_pricing"}
        if self.provider == "openrouter":
            return self.source in AUTHORITATIVE_PRICING_SOURCES
        # A sandboxed OpenAI-compatible endpoint is a locally controlled,
        # non-billed route.  Its zero-cost snapshot is verified by the
        # operator-owned endpoint identity, not by a third-party catalog.
        return (
            self.source == "local_endpoint"
            and self.billing_origin == self.provider
            and self.currency == "USD"
            and self.prompt_price_per_token >= 0
            and self.output_price_per_token >= 0
            and self.additional_cost_per_request >= 0
        )


class BudgetReservation(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    reservation_id: str = Field(default_factory=generate_uuid, alias="id")
    project_id: str
    job_id: str
    run_id: str | None = None
    change_id: str
    role: str
    canonical_model_identity: str
    reserved_amount_usd: Decimal
    status: str
    pricing_snapshot_id: str
    correlation_id: str | None = None
    provider: str = "openrouter"
    account_fingerprint: str | None = None
    stage: str = "LEGACY_OPENROUTER"
    billing_origin: str = "openrouter"
    authorization_id: str | None = None
    idempotency_key: str | None = None
    max_requests: int | None = None
    max_input_tokens: int | None = None
    max_output_tokens: int | None = None
    consumed_requests: int = 0
    consumed_input_tokens: int = 0
    consumed_output_tokens: int = 0
    consumed_amount_usd: Decimal = Decimal("0")
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class BudgetLedgerEntry(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    entry_id: str = Field(default_factory=generate_uuid, alias="id")
    reservation_id: str | None = None
    project_id: str
    job_id: str
    change_id: str
    provider: str = "openrouter"
    account_fingerprint: str | None = None
    stage: str = "LEGACY_OPENROUTER"
    billing_origin: str = "openrouter"
    role: str
    canonical_model_identity: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    amount_usd: Decimal
    entry_type: str
    usage_identity: str | None = None
    source: str | None = None
    observed_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)


class NormalizedProviderResult(BaseModel):
    """Normalized provider result conforming to schemas/provider-result.schema.json."""

    result_class: ProviderResultClass
    provider: str
    role: str
    model: str | None = None
    retry_after: str | None = None
    capacity_reset_at: datetime | None = None
    summary: str | None = None
    raw_output: str | None = None


class ProviderHealth(BaseModel):
    """Durable primary provider health and availability record."""

    health_id: str = Field(default_factory=generate_uuid)
    provider: str
    model: str | None = None
    status: ProviderHealthStatus = ProviderHealthStatus.AVAILABLE
    consecutive_failures: int = 0
    last_probe_at: datetime | None = None
    consecutive_probe_failures: int = 0
    probe_window_started_at: datetime | None = None
    probe_count_in_window: int = 0
    last_result_class: ProviderResultClass | None = None
    last_error_summary: str | None = None
    last_success_at: datetime | None = None
    last_failure_at: datetime | None = None
    updated_at: datetime = Field(default_factory=utc_now)

    def validate_primary(self) -> None:
        """Validate the provider identity without hard-coding today's adapters."""
        if not isinstance(self.provider, str) or not self.provider.strip():
            raise ValueError("Provider identity is required for bounded capacity tracking.")


class CapacityWindow(BaseModel):
    """Durable record of quota exhaustion and reset window."""

    window_id: str = Field(default_factory=generate_uuid)
    provider: str
    model: str | None = None
    quota_exhausted_at: datetime = Field(default_factory=utc_now)
    capacity_reset_at: datetime | None = None
    retry_after_seconds: int | None = None
    source_signal: CapacitySignalSource = CapacitySignalSource.UNKNOWN
    created_at: datetime = Field(default_factory=utc_now)

    def validate_primary(self) -> None:
        """Validate the provider identity without hard-coding today's adapters."""
        if not isinstance(self.provider, str) or not self.provider.strip():
            raise ValueError("Provider identity is required for capacity windows.")


class SchedulerStatus(BaseModel):
    """Runtime status of the scheduler and capacity gating."""

    mode: SchedulerMode
    admission_allowed: bool
    active_jobs_count: int
    primary_capacity_available: bool
    reason: str | None = None
    recovery_state: str | None = None
    updated_at: datetime = Field(default_factory=utc_now)


class LockInspectionResult(BaseModel):
    """Result of safe Git lock ownership and boundary inspection."""

    verdict: LockSafetyStatus
    lock_path: str
    reason: str
    owning_pid: int | None = None
    operation_id: str | None = None
    inspected_at: datetime = Field(default_factory=utc_now)


class GitOperation(BaseModel):
    """Durable record of a Git operation launched by mini me."""

    operation_id: str = Field(default_factory=generate_uuid)
    job_id: str
    project_id: str
    worktree_path: str
    operation_type: str
    pid: int | None = None
    status: GitOperationStatus = GitOperationStatus.RUNNING
    started_at: datetime = Field(default_factory=utc_now)
    completed_at: datetime | None = None


class JobLog(BaseModel):
    """Redacted job output or system log line."""

    log_id: str = Field(default_factory=generate_uuid)
    job_id: str
    stream: str
    message: str
    timestamp: datetime = Field(default_factory=utc_now)


class CheckResult(BaseModel):
    """Evidence record for a deterministic check command."""

    result_id: str = Field(default_factory=generate_uuid)
    job_id: str
    check_name: str
    command: str
    exit_code: int
    duration_ms: int
    output_snippet: str
    candidate_sha: str = ""
    candidate_generation: int | None = None
    created_at: datetime = Field(default_factory=utc_now)


class ReviewFinding(BaseModel):
    """Structured finding emitted by a complementary reviewer."""

    finding_id: str = Field(default_factory=generate_uuid)
    review_id: str
    severity: FindingSeverity
    location: str | None = None
    violated_requirement: str
    expected_correction: str
    created_at: datetime = Field(default_factory=utc_now)


class Review(BaseModel):
    """Durable review state record for an implementation candidate."""

    review_id: str = Field(default_factory=generate_uuid)
    job_id: str
    project_id: str
    change_name: str
    reviewer_role: str
    reviewer_model: str | None = None
    review_stage: str = "CODE_REVIEW"
    contract_hash: str | None = None
    provider: str | None = None
    account_fingerprint: str | None = None
    budget_authorization_id: str | None = None
    budget_reservation_id: str | None = None
    billing_origin: str | None = None
    orchestration_run_id: str | None = None
    candidate_generation: int | None = None
    candidate_sha: str
    base_sha: str
    manifest_id: str | None = None
    manifest_hash: str | None = None
    status: ReviewStatus = ReviewStatus.REVIEW_PENDING
    verdict: ReviewVerdict | None = None
    summary: str | None = None
    error_message: str | None = None
    is_mixed_authorship: bool = False
    authorship_evidence: dict[str, Any] = Field(default_factory=dict)
    findings: list[ReviewFinding] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class ReviewFindingPayload(BaseModel):
    """Finding item within structured reviewer payload."""

    severity: FindingSeverity
    location: str | None = None
    violated_requirement: str
    expected_correction: str


class ReviewVerdictPayload(BaseModel):
    """Structured payload contract required from complementary reviewer."""

    verdict: ReviewVerdict
    summary: str = ""
    findings: list[ReviewFindingPayload] = Field(default_factory=list)


class ContractReviewVerdictPayload(BaseModel):
    """Read-only OpenSpec contract review; intentionally not a code/merge verdict."""

    verdict: ReviewVerdict
    summary: str
    findings: list[ReviewFindingPayload] = Field(default_factory=list)

    model_config = {"extra": "forbid"}


class AuditFinding(BaseModel):
    """Structured finding emitted by DeepSeek Direct audit."""

    finding_id: str = Field(default_factory=generate_uuid)
    audit_id: str
    severity: AuditFindingSeverity
    category: str
    message: str
    file: str | None = None
    location: str | None = None
    created_at: datetime = Field(default_factory=utc_now)


class AuditRecord(BaseModel):
    """Durable DeepSeek Direct audit lifecycle record."""

    audit_id: str = Field(default_factory=generate_uuid)
    job_id: str
    project_id: str
    change_name: str
    provider: str = "deepseek_direct"
    model: str = "deepseek-chat"
    orchestration_run_id: str | None = None
    candidate_generation: int | None = None
    candidate_sha: str
    base_sha: str
    manifest_id: str | None = None
    manifest_hash: str | None = None
    is_full_candidate: bool | None = None
    review_id: str | None = None
    review_verdict: ReviewVerdict | None = None
    status: AuditStatus = AuditStatus.AUDIT_PENDING
    risk: AuditRiskLevel | None = None
    summary: str | None = None
    error_message: str | None = None
    findings: list[AuditFinding] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class AuditFindingPayload(BaseModel):
    """Finding item in DeepSeek audit result schema."""

    severity: AuditFindingSeverity
    category: str
    message: str
    file: str | None = None
    location: str | None = None

    model_config = {"extra": "forbid"}


class AuditResult(BaseModel):
    """Strict DeepSeek audit result payload."""

    risk: AuditRiskLevel
    findings: list[AuditFindingPayload] = Field(default_factory=list)
    summary: str

    model_config = {"extra": "forbid"}


class OrchestrationRun(BaseModel):
    """Durable orchestration run state for one-change autonomous coordination."""

    run_id: str = Field(default_factory=generate_uuid)
    project_id: str
    change_name: str
    base_sha: str
    current_stage: OrchestrationStage = OrchestrationStage.ADMITTED
    resumable_stage: OrchestrationStage = OrchestrationStage.ADMITTED
    stop_outcome: OrchestrationStopOutcome | None = None
    human_gate: HumanGate | None = None
    stop_reason: str | None = None
    stop_details: dict[str, Any] = Field(default_factory=dict)
    active_job_id: str | None = None
    current_generation: int = 1
    current_candidate_sha: str | None = None
    retry_count: int = 0
    reassignment_count: int = 0
    pending_handoff: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="before")
    @classmethod
    def _map_candidate_sha(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if "candidate_sha" in data and "current_candidate_sha" not in data:
                data["current_candidate_sha"] = data.pop("candidate_sha")
        return data

    @property
    def candidate_sha(self) -> str | None:
        return self.current_candidate_sha

    @candidate_sha.setter
    def candidate_sha(self, val: str | None) -> None:
        self.current_candidate_sha = val

    def get_active_human_payload(self) -> dict[str, Any] | None:
        """Resolve the authoritative active human gate payload for this run."""
        return get_active_human_payload(self)


def get_active_human_payload(run: Any) -> dict[str, Any] | None:
    """Resolve the authoritative active human gate payload for an orchestration run.

    Returns None if the run is terminal, inactive, or has no unresolved gate.
    Unifies current human_payload, Explore checkpoint, and stage-specific escalations.
    """
    if run is None:
        return None

    is_active = getattr(run, "is_active", True) if not isinstance(run, dict) else run.get("is_active", True)
    if not is_active:
        return None

    current_stage_raw = getattr(run, "current_stage", None) if not isinstance(run, dict) else run.get("current_stage")
    current_stage = getattr(current_stage_raw, "value", current_stage_raw)

    stop_outcome_raw = getattr(run, "stop_outcome", None) if not isinstance(run, dict) else run.get("stop_outcome")
    stop_outcome = getattr(stop_outcome_raw, "value", stop_outcome_raw)

    if stop_outcome in {"COMPLETED", "FAILED", "CANCELLED"} or current_stage == "COMPLETED":
        return None

    stop_details = getattr(run, "stop_details", None) if not isinstance(run, dict) else run.get("stop_details")
    if not isinstance(stop_details, dict):
        return None

    human_gate_raw = getattr(run, "human_gate", None) if not isinstance(run, dict) else run.get("human_gate")
    human_gate = getattr(human_gate_raw, "value", human_gate_raw)

    # 1. Primary active human_payload (only when the Run is actively gated)
    if human_gate == "NEEDS_HUMAN" or stop_outcome == "NEEDS_HUMAN":
        human_payload = stop_details.get("human_payload")
        if isinstance(human_payload, dict) and human_payload:
            stage = human_payload.get("stage")
            if not stage or stage == current_stage:
                return dict(human_payload)

    # 2. Explore checkpoint
    if current_stage == "EXPLORING":
        explore_cp = stop_details.get("explore_checkpoint")
        if isinstance(explore_cp, dict) and explore_cp.get("status") == "HUMAN_REQUIRED":
            payload = explore_cp.get("human_payload")
            if isinstance(payload, dict) and payload:
                payload_copy = dict(payload)
                payload_copy.setdefault("stage", "EXPLORING")
                payload_copy.setdefault("gate", "explore_clarification")
                payload_copy.setdefault("gate_id", explore_cp.get("attempt_id") or "explore-gate")
                return payload_copy

    # 3. Propose human required
    if current_stage == "PROPOSING":
        propose_hr = stop_details.get("propose_human_required")
        if isinstance(propose_hr, dict) and propose_hr.get("status") != "RESOLVED":
            payload = propose_hr.get("human_payload") or propose_hr
            if isinstance(payload, dict) and payload.get("question"):
                payload_copy = dict(payload)
                payload_copy.setdefault("stage", "PROPOSING")
                payload_copy.setdefault("gate", "propose_clarification")
                return payload_copy

    return None



class OrchestrationStageEvent(BaseModel):
    """Durable stage transition event for an orchestration run."""

    event_id: str = Field(default_factory=generate_uuid)
    run_id: str
    from_stage: OrchestrationStage | None = None
    to_stage: OrchestrationStage
    event_type: str = "STAGE_TRANSITION"
    transition_key: str | None = None
    evidence_references: dict[str, Any] = Field(default_factory=dict)
    actor: str = "system"
    created_at: datetime = Field(default_factory=utc_now)


class OrchestrationCandidate(BaseModel):
    """Durable immutable candidate generation record."""

    candidate_id: str = Field(default_factory=generate_uuid)
    run_id: str
    generation: int
    base_sha: str
    candidate_sha: str
    candidate_ref: str | None = None
    manifest_id: str | None = None
    manifest_hash: str
    authorship_summary: dict[str, Any] = Field(default_factory=dict)
    is_frozen: bool = True
    superseded_by_id: str | None = None
    created_at: datetime = Field(default_factory=utc_now)


class DurableSaga(BaseModel):
    """Durable intake or closure saga lifecycle record in PostgreSQL."""

    id: str = Field(default_factory=generate_uuid)
    saga_type: SagaType
    project_id: str
    work_item_key: str
    change_name: str | None = None
    run_id: str | None = None
    job_id: str | None = None
    generation: int = 1
    current_phase: str
    status: SagaStatus = SagaStatus.IN_PROGRESS
    last_observed_outcome: ExternalOutcome | None = None
    blocking_reason: str | None = None
    evidence_references: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class OrchestrationExternalAction(BaseModel):
    """Durable idempotency reservation record for mutating Git/GitHub actions."""

    action_id: str = Field(default_factory=generate_uuid)
    run_id: str | None = None
    saga_id: str | None = None
    action_key: str
    action_type: ExternalActionType
    target_identity: str
    request_fingerprint: str
    candidate_sha: str | None = None
    generation: int = 1
    status: ExternalActionStatus = ExternalActionStatus.RESERVED
    remote_identifier: str | None = None
    result_payload: dict[str, Any] = Field(default_factory=dict)
    error_message: str | None = None
    last_claim_key: str | None = None
    last_fence_token: int | None = None
    last_dispatch_intent_id: str | None = None
    reserved_at: datetime = Field(default_factory=utc_now)
    reconciled_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def validate_ownership(self) -> OrchestrationExternalAction:
        if self.run_id is None and self.saga_id is None:
            raise ValueError(
                "OrchestrationExternalAction must have at least run_id or saga_id set."
            )
        return self


class AdmissionResult(BaseModel):
    """Result of single-change orchestration admission evaluation."""

    admitted: bool
    run: OrchestrationRun | None = None
    refusal_reason: str | None = None
    refusal_details: dict[str, Any] = Field(default_factory=dict)
    existing_run_id: str | None = None


class OrchestrationStatusView(BaseModel):
    """Comprehensive observability view for an orchestration run."""

    run_id: str
    project_id: str
    change_name: str
    current_stage: OrchestrationStage
    resumable_stage: OrchestrationStage
    is_active: bool
    active_job_id: str | None = None
    current_executor: str | None = None
    current_generation: int = 1
    base_sha: str
    candidate_sha: str | None = None
    manifest_hash: str | None = None
    checks_status: str | None = None
    review_verdict: str | None = None
    review_candidate_binding: dict[str, Any] | None = None
    audit_status: str | None = None
    audit_risk: str | None = None
    audit_candidate_binding: dict[str, Any] | None = None
    provider_capacity_state: dict[str, Any] = Field(default_factory=dict)
    retry_count: int = 0
    reassignment_count: int = 0
    pending_handoff: dict[str, Any] | None = None
    pr_number: int | None = None
    pr_url: str | None = None
    pr_head_sha: str | None = None
    stop_outcome: OrchestrationStopOutcome | None = None
    human_gate: HumanGate | None = None
    stop_reason: str | None = None
    stop_details: dict[str, Any] = Field(default_factory=dict)

    remediation: dict[str, Any] | None = None
    last_transition: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime


class PreviewSession(BaseModel):
    """Durable preview session for an isolated candidate container environment."""

    preview_id: str = Field(default_factory=generate_uuid)
    project_id: str
    change_name: str
    run_id: str | None = None
    job_id: str | None = None
    candidate_generation: int = 1
    head_sha: str
    base_sha: str
    image_digest: str = ""
    status: PreviewStatus = PreviewStatus.REQUESTED
    container_id: str | None = None
    container_name: str | None = None
    allocated_port: int | None = None
    preview_url: str | None = None
    failure_reason: str | None = None
    failure_code: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    ready_at: datetime | None = None
    terminated_at: datetime | None = None


class ValidationScenario(BaseModel):
    """Structured visual / user-facing scenario for guided human validation."""

    scenario_id: str
    title: str
    description: str = ""
    ordered_steps: list[str] = Field(default_factory=list)
    expected_result: str = ""
    viewport: str | None = "desktop"
    required: bool = True


class ValidationRun(BaseModel):
    """Authoritative recorded validation run tied strictly to candidate identity."""

    validation_id: str = Field(default_factory=generate_uuid)
    preview_id: str | None = None
    project_id: str
    change_name: str
    run_id: str | None = None
    candidate_generation: int = 1
    head_sha: str
    base_sha: str
    image_digest: str
    verdict: ValidationVerdict = ValidationVerdict.PASS
    scenario_results: list[dict[str, Any]] = Field(default_factory=list)
    notes: str | None = None
    operator: str | None = "operator"
    created_at: datetime = Field(default_factory=utc_now)


class ActionDescriptor(BaseModel):
    """Structured descriptor for action discovery presented to operators / clients."""

    action: OperatorActionType
    display_name: str
    description: str = ""
    enabled: bool = True
    disabled_reason: str | None = None
    requires_confirmation: bool = False
    confirmation_prompt: str | None = None
    risk_level: ActionRiskLevel = ActionRiskLevel.LOW
    parameters_schema: dict[str, Any] = Field(default_factory=dict)


class OperatorActionRequest(BaseModel):
    """Governed operator action request payload."""

    action_request_id: str = Field(default_factory=generate_uuid)
    project_id: str
    change_name: str
    run_id: str
    action_type: OperatorActionType
    parameters: dict[str, Any] = Field(default_factory=dict)
    actor_identity: str = "operator"
    source_interface: str = "tui"
    expected_stage: OrchestrationStage | None = None
    expected_generation: int | None = None
    expected_candidate_sha: str | None = None
    expected_human_gate: HumanGate | None = None
    requested_at: datetime = Field(default_factory=utc_now)


class OperatorActionResult(BaseModel):
    """Governed operator action execution result."""

    action_request_id: str
    action_type: OperatorActionType
    status: OperatorActionStatus
    error_code: OperatorActionErrorCode | None = None
    summary: str
    resulting_stage: OrchestrationStage | None = None
    resulting_outcome: OrchestrationStopOutcome | None = None
    resulting_gate: HumanGate | None = None
    evidence_reference: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    executed_at: datetime = Field(default_factory=utc_now)

    @computed_field
    @property
    def success(self) -> bool:
        return self.status in {OperatorActionStatus.COMPLETED, OperatorActionStatus.ACCEPTED}


class OperatorActionRecord(BaseModel):
    """Durable audit record of an operator action execution."""

    id: str = Field(default_factory=generate_uuid)
    action_request_id: str
    project_id: str
    change_name: str
    run_id: str | None = None
    job_id: str | None = None
    action_type: OperatorActionType
    actor_identity: str = "operator"
    source_interface: str = "tui"
    precondition_stage: str | None = None
    precondition_gate: str | None = None
    status: OperatorActionStatus = OperatorActionStatus.ACCEPTED
    error_code: OperatorActionErrorCode | None = None
    summary: str = ""
    resulting_stage: str | None = None
    resulting_outcome: str | None = None
    resulting_gate: str | None = None
    evidence_reference: str | None = None
    parameters_json: dict[str, Any] = Field(default_factory=dict)
    result_payload_json: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class TaskClassificationResult(BaseModel):
    """Deterministic result of evaluating task and attempt classification."""

    task_class: TaskClass
    rationale: str
    signals: dict[str, Any] = Field(default_factory=dict)
    evaluated_at: datetime = Field(default_factory=utc_now)


class ProviderSelectionExplanation(BaseModel):
    """Deterministic multi-factor provider selection decision and explanation."""

    selected_provider: str
    role: str
    task_class: TaskClass
    is_premium: bool = False
    premium_reason_code: PremiumProviderReasonCode | None = None
    explanation: str
    factors: dict[str, Any] = Field(default_factory=dict)
    evaluated_at: datetime = Field(default_factory=utc_now)


class MaterialAuthorshipSummary(BaseModel):
    """Candidate-level material authorship provenance and reviewer independence eligibility."""

    candidate_sha: str
    generation: int = 1
    material_authors: list[str] = Field(default_factory=list)
    material_author_roles: list[str] = Field(default_factory=list)
    configured_reviewers: list[str] = Field(default_factory=list)
    eligible_reviewers: list[str] = Field(default_factory=list)
    disqualified_reviewers: list[str] = Field(default_factory=list)
    is_independent: bool = True
    evaluated_at: datetime = Field(default_factory=utc_now)


class ProviderEfficiencyMetrics(BaseModel):
    """Durable per-change and per-run provider efficiency and telemetry facts."""

    metrics_id: str = Field(default_factory=generate_uuid)
    run_id: str
    project_id: str
    change_name: str
    attempts_by_provider: dict[str, int] = Field(default_factory=dict)
    duration_by_provider_ms: dict[str, int] = Field(default_factory=dict)
    productive_attempt_count: int = 0
    no_progress_attempt_count: int = 0
    same_sha_retry_count: int = 0
    same_sha_retry_suppressed_count: int = 0
    corrective_retry_count: int = 0
    reassignments_count: int = 0
    reassignment_reason_codes: list[str] = Field(default_factory=list)
    provider_exhaustion_events: list[dict[str, Any]] = Field(default_factory=list)
    drain_transitions: list[dict[str, Any]] = Field(default_factory=list)
    premium_provider_assignments: int = 0
    premium_provider_reason_codes: list[str] = Field(default_factory=list)
    candidate_generations_count: int = 1
    time_to_candidate_ms: int | None = None
    time_to_checks_ms: int | None = None
    time_to_review_ms: int | None = None
    time_to_pr_ms: int | None = None
    total_cycle_time_ms: int | None = None
    human_gates_count: int = 0
    operator_actions_count: int = 0
    self_hosting_native_phases: int = 0
    self_hosting_total_phases: int = 0
    self_hosting_percentage: float = 0.0
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class EfficiencyTelemetryView(BaseModel):
    """Aggregated operational view of provider efficiency telemetry."""

    project_id: str
    change_name: str
    run_id: str
    metrics: ProviderEfficiencyMetrics
    provider_summary: list[dict[str, Any]] = Field(default_factory=list)
    evaluated_at: datetime = Field(default_factory=utc_now)


class AuthorizedOperator(BaseModel):
    """Allowlisted operator identity authorized to operate mini me."""

    operator_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    email: str
    google_sub: str | None = None
    display_name: str | None = None
    is_active: bool = True
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class AuthSession(BaseModel):
    """Server-side authenticated operator session record."""

    session_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    session_token_hash: str
    operator_email: str
    google_sub: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    expires_at: datetime
    last_seen_at: datetime | None = None
    revoked_at: datetime | None = None
    ip_address: str | None = None
    user_agent: str | None = None

    @property
    def is_valid(self) -> bool:
        """Check if session is active, unrevoked, and not expired."""
        if self.revoked_at is not None:
            return False
        return utc_now() < self.expires_at


class AuthAuditEvent(BaseModel):
    """Audit log record for security-relevant authentication and authorization events."""

    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    event_type: AuthEventType
    operator_email: str | None = None
    google_sub: str | None = None
    ip_address: str | None = None
    user_agent: str | None = None
    reason: str | None = None
    timestamp: datetime = Field(default_factory=utc_now)


class OperatorIdentityDTO(BaseModel):
    """Public operator identity representation for UI and API client."""

    email: str
    display_name: str | None = None
    provider: str = "google"


class AuthStatusDTO(BaseModel):
    """Public authentication status returned by /api/v1/auth/me."""

    authenticated: bool
    operator: OperatorIdentityDTO | None = None
    session_expires_at: str | None = None


class DiscoveredContextFact(BaseModel):
    """Structured fact discovered from repository context."""

    source_file: str
    category: str
    title: str
    detail: str
    is_fact: bool = True


class ContextDiscoveryReport(BaseModel):
    """Report categorizing discovered facts, inferred structure, and missing context."""

    project_id: str
    discovered_facts: list[DiscoveredContextFact] = Field(default_factory=list)
    inferred_structure: list[str] = Field(default_factory=list)
    missing_required_context: list[str] = Field(default_factory=list)
    discovered_items_count: int = 0
    discovered_at: datetime = Field(default_factory=utc_now)


class ProjectOnboardingResult(BaseModel):
    """Result of project onboarding evaluation and registration."""

    project: Project
    status: ProjectOnboardingStatus
    reasons: list[str] = Field(default_factory=list)
    discovered_context: ContextDiscoveryReport | None = None

    @computed_field
    @property
    def discovered_items_count(self) -> int:
        return self.discovered_context.discovered_items_count if self.discovered_context else 0


class TaskRiskProfile(BaseModel):
    """Multi-dimensional risk profile with independently assessed dimensions.

    No single composite numeric score is produced. Each dimension derives
    deterministically from observable evidence.
    """

    code_change_breadth: str = "NONE"
    architectural_impact: str = "NONE"
    persistence_impact: str = "NONE"
    security_auth_impact: str = "NONE"
    production_runtime: str = "NONE"
    provider_orchestration: str = "NONE"
    destructive_operations: str = "NONE"
    deployment_config: str = "NONE"

    @computed_field
    @property
    def requires_review_sensitivity(self) -> bool:
        return any(
            v == "HIGH" or v == "PRESENT"
            for v in [
                self.code_change_breadth,
                self.architectural_impact,
                self.persistence_impact,
                self.security_auth_impact,
                self.production_runtime,
                self.provider_orchestration,
                self.destructive_operations,
                self.deployment_config,
            ]
        )


class TaskClassificationSnapshot(BaseModel):
    """Durable, immutable classification observation for a change or job.

    Stored at change/job level, not duplicated per attempt.
    Pre-execution snapshots are historical evidence; post-materialization
    snapshots reference their pre-execution snapshot when available.
    """

    id: str = Field(default_factory=generate_uuid)
    change_id: str | None = None
    job_id: str | None = None
    stage: ClassificationStage
    classifier_version: str
    complexity: TaskComplexity
    risk_profile: TaskRiskProfile = Field(default_factory=TaskRiskProfile)
    surface_kind: TaskSurfaceKind
    surface_details: dict[str, Any] = Field(default_factory=dict)
    signals: dict[str, Any] = Field(default_factory=dict)
    rule_identifiers: list[str] = Field(default_factory=list)
    evidence_source: str
    classification_completeness: ClassificationCompleteness
    missing_signals: list[str] = Field(default_factory=list)
    pre_execution_snapshot_id: str | None = None
    breadth_mismatch_detected: bool = False
    composite_surface: bool = False
    is_legacy: bool = False
    created_at: datetime = Field(default_factory=utc_now)


class TaskClassificationProfile(BaseModel):
    """Lightweight in-memory profile bundling complexity, risk, and surface."""

    complexity: TaskComplexity
    risk_profile: TaskRiskProfile = Field(default_factory=TaskRiskProfile)
    surface_kind: TaskSurfaceKind


SYNTHETIC_AUTHORITY_PLACEHOLDERS: frozenset[str] = frozenset(
    {
        "run-default",
        "change-default",
        "base-default",
        "unknown-repo",
    }
)


class WorktreeCleanupResult(BaseModel):
    """Typed outcome of a canonical worktree cleanup operation."""

    outcome: ExternalOutcome
    reason_code: ExternalReasonCode
    provider_detail: str | None = None


class ProjectManagedRepositoryBinding(BaseModel):
    """Durable project managed-repository binding model for physical/logical workspace isolation."""

    binding_id: str = Field(default_factory=generate_uuid)
    project_id: str
    canonical_repository_identity: str
    remote_name: str = "origin"
    managed_repository_root: str
    worktree_parent_dir: str
    default_base_branch: str = "main"
    ownership_marker_filename: str = ".minime-managed-project.json"
    is_valid: bool = True
    mismatch_reasons: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class OrchestrationWorktreeOwnership(BaseModel):
    """Durable database ownership record for an execution worktree outside the mutable filesystem."""

    worktree_id: str = Field(default_factory=generate_uuid)
    project_id: str
    job_id: str
    run_id: str
    change_name: str
    canonical_worktree_path: str
    source_repository_identity: str
    source_base_sha: str
    branch: str
    creation_state: WorktreeCreationState = WorktreeCreationState.PENDING
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @property
    def branch_name(self) -> str:
        return self.branch

    @property
    def has_synthetic_placeholder(self) -> bool:
        """Return True if any authorization-capable identity field contains synthetic placeholders."""
        fields_to_check = [
            self.run_id,
            self.change_name,
            self.source_repository_identity,
            self.source_base_sha,
            self.branch,
        ]
        return any(f in SYNTHETIC_AUTHORITY_PLACEHOLDERS for f in fields_to_check if f)


class IntakeWorkspaceOwnership(BaseModel):
    """Durable database ownership record for an isolated intake authoring workspace."""

    workspace_id: str = Field(default_factory=generate_uuid)
    project_id: str
    item_key: str
    saga_id: str
    change_name: str
    canonical_workspace_path: str
    canonical_repository_identity: str
    base_sha: str
    head_sha: str | None = None
    creation_state: IntakeWorkspaceCreationState = IntakeWorkspaceCreationState.RESERVED
    publication_state: IntakeWorkspacePublicationState = IntakeWorkspacePublicationState.UNPUBLISHED
    published_ref: str | None = None
    published_sha: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    released_at: datetime | None = None

    @property
    def id(self) -> str:
        return self.workspace_id

    @property
    def is_active(self) -> bool:
        return self.creation_state in (
            IntakeWorkspaceCreationState.RESERVED,
            IntakeWorkspaceCreationState.CREATING,
            IntakeWorkspaceCreationState.ACTIVE,
        )

    @property
    def is_published(self) -> bool:
        return self.publication_state == IntakeWorkspacePublicationState.PUBLISHED


class PublishedIntakeArtifact(BaseModel):
    """Immutable metadata representation of a published intake OpenSpec artifact ref."""

    project_id: str
    change_name: str
    published_ref: str
    published_sha: str
    canonical_repository_identity: str


class WorkspaceMutationRequest(BaseModel):
    """Request payload submitted to ManagedWorkspaceGuard for policy evaluation."""

    project_id: str
    target_path: str
    requested_operation: WorkspaceOperation
    job_id: str | None = None
    run_id: str | None = None


class WorkspaceMutationDecision(BaseModel):
    """Policy authorization decision returned by ManagedWorkspaceGuard."""

    allowed: bool
    outcome: ExternalOutcome
    reason_code: ExternalReasonCode
    workspace_role: WorkspaceRole
    resolved_path: str
    provider_detail: str | None = None


class RecoveryClaim(BaseModel):
    """Durable recovery claim lease/fence for slow continuation ownership."""

    claim_key: str
    fence_token: int = 1
    owner_instance_id: str
    claimed_at: datetime = Field(default_factory=utc_now)
    heartbeat_at: datetime = Field(default_factory=utc_now)
    lease_expires_at: datetime
    released_at: datetime | None = None
    last_decision_id: str | None = None

    @property
    def is_expired(self) -> bool:
        return utc_now() >= self.lease_expires_at

    @property
    def is_released(self) -> bool:
        return self.released_at is not None

    @property
    def is_active(self) -> bool:
        return not self.is_released and not self.is_expired


class RecoveryDecision(BaseModel):
    """Durable recovery decision record with UNIQUE(cycle_id, claim_key)."""

    decision_id: str = Field(default_factory=generate_uuid)
    cycle_id: str
    claim_key: str
    identity_type: str
    identity_id: str
    project_id: str | None = None
    change_name: str | None = None
    source: RecoverySource
    prior_checkpoint: dict[str, Any] = Field(default_factory=dict)
    observation_refs: dict[str, Any] = Field(default_factory=dict)
    classification: RecoveryClassification
    planned_action: str
    fence_token: int | None = None
    status: RecoveryDecisionStatus = RecoveryDecisionStatus.PLANNED
    result_payload: dict[str, Any] = Field(default_factory=dict)
    reason_code: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class ExternalActionAttempt(BaseModel):
    """Durable dispatch attempt record for external mutation idempotency."""

    attempt_id: str = Field(default_factory=generate_uuid)
    action_key: str
    claim_key: str
    fence_token: int
    attempt_number: int = 1
    dispatch_intent_key: str
    status: str = "EXECUTING"
    result_payload: dict[str, Any] = Field(default_factory=dict)
    error_message: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @property
    def id(self) -> str:
        return self.attempt_id


class RecoveryClaimContext(BaseModel):
    """Validated context required for running slow continuation and provider/pipeline primitives."""

    claim_key: str
    owner_instance_id: str
    fence_token: int
    lease_expires_at: datetime

    def is_valid(self) -> bool:
        return utc_now() < self.lease_expires_at


def validate_claim_context_authoritative(
    uow: Any, claim_context: RecoveryClaimContext | None, for_update: bool = False
) -> None:
    """Validate claim context against PostgreSQL / repository authoritative current ownership."""
    from minime.domain.exceptions import MissingRecoveryClaimContextError, StaleClaimError

    if claim_context is None:
        raise MissingRecoveryClaimContextError(
            "Recovery claim context is required for this operation."
        )
    if not claim_context.is_valid():
        raise StaleClaimError("Recovery claim context is locally expired or invalid.")
    if not hasattr(uow, "claims") or uow.claims is None:
        return
    try:
        is_valid = uow.claims.validate_cas(
            claim_key=claim_context.claim_key,
            owner_instance_id=claim_context.owner_instance_id,
            fence_token=claim_context.fence_token,
            for_update=for_update,
        )
    except TypeError:
        is_valid = uow.claims.validate_cas(
            claim_key=claim_context.claim_key,
            owner_instance_id=claim_context.owner_instance_id,
            fence_token=claim_context.fence_token,
        )
    if not is_valid:
        raise StaleClaimError(
            f"Recovery claim context for '{claim_context.claim_key}' (fence token {claim_context.fence_token}) is stale, expired, or superseded in database."
        )


@dataclass(frozen=True)
class DispatchAuthorization:
    """Stage B/D proof authorizing an external mutation attempt."""

    action_key: str
    is_authorized: bool
    authorization_reason: str
    is_retry: bool = False
    observation_proven_absent: bool = False


@dataclass(frozen=True)
class FencedDispatchResult:
    """Structured dispatch result representing fenced external action execution and lifecycle application authorization."""

    action_key: str
    result: Any = None
    outcome: ExternalOutcome | str | None = None
    result_application_authorized: bool = False
    fence_token: int = 0
    is_stale: bool = False
    remote_identifier: str | None = None
    result_payload: dict[str, Any] | None = None
    error_message: str | None = None

    @property
    def data(self) -> Any:
        if isinstance(self.result, dict):
            return self.result.get("data", self.result)
        return getattr(self.result, "data", self.result)

    @property
    def external_id(self) -> str | None:
        return self.remote_identifier or getattr(self.result, "external_id", None)


def evaluate_dispatch_authorization(
    action: OrchestrationExternalAction,
    observation: ExternalActionObservation | None = None,
    is_original_request: bool = True,
    observation_proven_absent: bool = False,
) -> DispatchAuthorization:
    """Evaluate Stage B/D authorization policy before dispatch-intent persistence."""
    if action.status == ExternalActionStatus.COMPLETED:
        return DispatchAuthorization(
            action_key=action.action_key,
            is_authorized=False,
            authorization_reason="COMPLETED actions must never dispatch again.",
        )

    if action.status == ExternalActionStatus.RESERVED:
        if observation is None:
            if action.last_dispatch_intent_id or action.remote_identifier:
                obs = ExternalActionObservation.POSSIBLY_DISPATCHED
            else:
                obs = ExternalActionObservation.PROVEN_NEVER_DISPATCHED
        else:
            obs = observation

        if obs == ExternalActionObservation.PROVEN_NEVER_DISPATCHED and is_original_request:
            return DispatchAuthorization(
                action_key=action.action_key,
                is_authorized=True,
                authorization_reason="Authorized original mutation for RESERVED action.",
                is_retry=False,
            )
        elif observation_proven_absent:
            return DispatchAuthorization(
                action_key=action.action_key,
                is_authorized=True,
                authorization_reason="Authorized retry following observation proving absence of remote effect.",
                is_retry=True,
                observation_proven_absent=True,
            )
        else:
            return DispatchAuthorization(
                action_key=action.action_key,
                is_authorized=False,
                authorization_reason="RESERVED action is POSSIBLY_DISPATCHED or lacks proof of absence; observation required before dispatch.",
            )

    if action.status in (
        ExternalActionStatus.EXECUTING,
        ExternalActionStatus.FAILED,
        ExternalActionStatus.UNKNOWN,
        ExternalActionStatus.AMBIGUOUS,
    ):
        is_retry_auth = (
            action.result_payload.get("is_retry_authorized") is True
            or action.result_payload.get("retry_safety") in ("SAFE", "RETRY_SAFE")
            or getattr(action, "original_mutation_retry_authorized", False) is True
        )
        if observation_proven_absent and is_retry_auth:
            return DispatchAuthorization(
                action_key=action.action_key,
                is_authorized=True,
                authorization_reason=f"Authorized retry for {action.status.value} action following observation proving absence of remote effect and explicit retry authorization.",
                is_retry=True,
                observation_proven_absent=True,
            )
        return DispatchAuthorization(
            action_key=action.action_key,
            is_authorized=False,
            authorization_reason=f"Action in {action.status.value} state requires both observation proving absence AND explicit retry authorization before repeat.",
        )

    return DispatchAuthorization(
        action_key=action.action_key,
        is_authorized=False,
        authorization_reason=f"Unhandled action status '{action.status.value}'.",
    )


@dataclass
class DeferredTransition:
    id: str
    project_id: str
    transition_type: str
    target_project_id: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)
    status: str = "PENDING"
    created_at: datetime = field(default_factory=utc_now)
    applied_at: datetime | None = None
