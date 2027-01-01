"""SQLAlchemy models for PostgreSQL operational persistence."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


def utc_now() -> datetime:
    return datetime.now(UTC)


class ProviderModelRegistryModel(Base):
    """Canonical, non-secret observation of a provider/harness/model route."""

    __tablename__ = "provider_model_registry"
    __table_args__ = (
        UniqueConstraint(
            "provider_id", "harness_id", "canonical_model_id",
            name="uq_provider_model_registry_identity",
        ),
        CheckConstraint("origin IN ('static', 'discovered', 'custom')", name="ck_provider_model_registry_origin"),
        CheckConstraint("discovery_status IN ('available', 'unavailable', 'blocked')", name="ck_provider_model_registry_status"),
        CheckConstraint("max_context_tokens IS NULL OR max_context_tokens >= 0", name="ck_provider_model_registry_context_nonnegative"),
        CheckConstraint("version > 0", name="ck_provider_model_registry_version_positive"),
        CheckConstraint("length(trim(canonical_model_id)) > 0", name="ck_provider_model_registry_model_nonempty"),
        Index("ix_provider_model_registry_status_updated", "discovery_status", "updated_at"),
        Index("ix_provider_model_registry_origin_provider_harness", "origin", "provider_id", "harness_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider_id: Mapped[str] = mapped_column(String(128), nullable=False)
    harness_id: Mapped[str] = mapped_column(String(128), nullable=False)
    canonical_model_id: Mapped[str] = mapped_column(String(255), nullable=False)
    origin: Mapped[str] = mapped_column(String(16), nullable=False)
    max_context_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    capabilities: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
    )
    discovery_status: Mapped[str] = mapped_column(String(16), nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    diagnostic_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    diagnostic_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    observed_cli_version: Mapped[str | None] = mapped_column(String(128), nullable=True)
    last_observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class ProjectModel(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    repository: Mapped[str] = mapped_column(String(255), nullable=False)
    project_type: Mapped[str] = mapped_column(
        String(16), default="BROWNFIELD", server_default="BROWNFIELD", nullable=False
    )
    provider_connections: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, server_default="{}", nullable=False
    )
    agent_profiles: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, server_default="{}", nullable=False
    )
    execution_policy: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, server_default="{}", nullable=False
    )
    onboarding_checkpoint: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, server_default="{}", nullable=False
    )
    base_branch: Mapped[str] = mapped_column(String(128), default="main", nullable=False)
    openspec_path: Mapped[str] = mapped_column(String(255), default="openspec", nullable=False)
    implementer: Mapped[str] = mapped_column(String(64), default="codex", nullable=False)
    reviewer: Mapped[str] = mapped_column(String(64), default="antigravity", nullable=False)
    checks: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    test_database: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    external_providers_allowed: Mapped[list[str]] = mapped_column(
        JSON, default=lambda: ["codex", "antigravity", "deepseek"], nullable=False
    )
    independent_audit_required: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    strict_validation_required: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    verify_gate_required: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    sync_gate_required: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    archive_gate_required: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    deployment_preview: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    deployment_production: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, nullable=False
    )
    onboarding_status: Mapped[str] = mapped_column(
        String(32), default="CONFIGURED", server_default="CONFIGURED", nullable=False
    )
    onboarding_reasons: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="ACTIVE", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    changes: Mapped[list[ChangeModel]] = relationship(
        "ChangeModel", back_populates="project", cascade="all, delete-orphan"
    )
    bindings: Mapped[list[ProjectBindingModel]] = relationship(
        "ProjectBindingModel", back_populates="project", cascade="all, delete-orphan"
    )
    jobs: Mapped[list[JobModel]] = relationship(
        "JobModel", back_populates="project", cascade="all, delete-orphan"
    )
    sagas: Mapped[list[DurableSagaModel]] = relationship(
        "DurableSagaModel", back_populates="project", cascade="all, delete-orphan"
    )
    mcp_connections: Mapped[list["MCPConnectionModel"]] = relationship(
        "MCPConnectionModel", back_populates="project", cascade="all, delete-orphan"
    )


class MCPConnectionModel(Base):
    """Local or global MCP connection; secret material is always encrypted."""

    __tablename__ = "mcp_connections"
    __table_args__ = (
        UniqueConstraint("project_id", "endpoint", name="uq_mcp_connection_project_endpoint"),
        CheckConstraint("transport IN ('http', 'sse', 'stdio')", name="ck_mcp_connection_transport"),
        CheckConstraint("auth_type IN ('oauth2', 'api_key', 'bearer')", name="ck_mcp_connection_auth_type"),
        CheckConstraint("status IN ('PENDING', 'ACTIVE', 'ERROR', 'DISCONNECTED', 'REVOKED')", name="ck_mcp_connection_status"),
        Index("ix_mcp_connections_project_status", "project_id", "status"),
        Index(
            "uq_mcp_connection_global_endpoint",
            "endpoint",
            unique=True,
            postgresql_where=text("project_id IS NULL"),
            sqlite_where=text("project_id IS NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE"), nullable=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    endpoint: Mapped[str] = mapped_column(String(1024), nullable=False)
    transport: Mapped[str] = mapped_column(String(16), nullable=False)
    auth_type: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="PENDING")
    encrypted_credentials: Mapped[bytes | None] = mapped_column(sa.LargeBinary, nullable=True)
    diagnostic_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    diagnostic_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    oauth_state_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    oauth_state_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    access_token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)

    project: Mapped[ProjectModel | None] = relationship("ProjectModel", back_populates="mcp_connections")
    capabilities: Mapped[list["MCPCapabilityModel"]] = relationship(
        "MCPCapabilityModel", back_populates="connection", cascade="all, delete-orphan"
    )


class MCPCapabilityModel(Base):
    """Sanitized, observed MCP tool/resource metadata."""

    __tablename__ = "mcp_capabilities"
    __table_args__ = (
        UniqueConstraint("connection_id", "kind", "name", name="uq_mcp_capability_identity"),
        CheckConstraint("kind IN ('tool', 'resource')", name="ck_mcp_capability_kind"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    connection_id: Mapped[str] = mapped_column(String(64), ForeignKey("mcp_connections.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON().with_variant(JSONB, "postgresql"), nullable=False, default=dict)

    connection: Mapped[MCPConnectionModel] = relationship("MCPConnectionModel", back_populates="capabilities")


class ProjectBindingModel(Base):
    __tablename__ = "project_bindings"
    __table_args__ = (
        UniqueConstraint(
            "project_id", "openspec_change_name", name="uq_project_bindings_project_change"
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    repository: Mapped[str] = mapped_column(String(255), nullable=False)
    github_issue_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    github_project_item_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    github_pr_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    github_pr_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    openspec_change_name: Mapped[str] = mapped_column(String(128), nullable=False)
    is_valid: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    mismatch_reasons: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    project: Mapped[ProjectModel] = relationship("ProjectModel", back_populates="bindings")


class ChangeModel(Base):
    __tablename__ = "changes"

    __table_args__ = (UniqueConstraint("project_id", "name", name="uq_changes_project_name"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), default="DISCOVERED", nullable=False)
    stage: Mapped[str | None] = mapped_column(String(64), nullable=True)
    schema_name: Mapped[str] = mapped_column(String(64), default="spec-driven", nullable=False)
    proposal_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    tasks_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    design_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    specs_paths: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    last_readiness_status: Mapped[str] = mapped_column(
        String(32), default="NOT_READY", nullable=False
    )
    last_readiness_reasons: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    latest_classification_snapshot_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey(
            "task_classification_snapshots.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_changes_latest_classification_snapshot",
        ),
        nullable=True,
    )

    project: Mapped[ProjectModel] = relationship("ProjectModel", back_populates="changes")


class EventModel(Base):
    __tablename__ = "events"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    project_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    change_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    operation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )




class JobModel(Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    change_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    implementer_role: Mapped[str] = mapped_column(String(64), nullable=False)
    candidate_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    base_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    waiting_provider: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    capacity_block_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    recovery_blocked_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    expected_reset_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    attempt_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    reassignment_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    current_executor: Mapped[str | None] = mapped_column(String(64), nullable=True)
    latest_outcome: Mapped[str | None] = mapped_column(String(64), nullable=True)
    latest_progress: Mapped[str | None] = mapped_column(String(64), nullable=True)
    continuation_decision: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_mixed_authorship: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    escalation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    classification_snapshot_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey(
            "task_classification_snapshots.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_jobs_classification_snapshot",
        ),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    project: Mapped[ProjectModel] = relationship("ProjectModel", back_populates="jobs")
    logs: Mapped[list[JobLogModel]] = relationship(
        "JobLogModel", back_populates="job", cascade="all, delete-orphan"
    )
    check_results: Mapped[list[CheckResultModel]] = relationship(
        "CheckResultModel", back_populates="job", cascade="all, delete-orphan"
    )
    reviews: Mapped[list[ReviewModel]] = relationship(
        "ReviewModel", back_populates="job", cascade="all, delete-orphan"
    )
    audits: Mapped[list[AuditModel]] = relationship(
        "AuditModel", back_populates="job", cascade="all, delete-orphan"
    )
    attempts: Mapped[list[JobAttemptModel]] = relationship(
        "JobAttemptModel", back_populates="job", cascade="all, delete-orphan"
    )
    blocker_claims: Mapped[list[BlockerClaimModel]] = relationship(
        "BlockerClaimModel", back_populates="job", cascade="all, delete-orphan"
    )
    handoffs: Mapped[list[JobHandoffModel]] = relationship(
        "JobHandoffModel", back_populates="job", cascade="all, delete-orphan"
    )
    manifests: Mapped[list[CandidateManifestModel]] = relationship(
        "CandidateManifestModel", back_populates="job", cascade="all, delete-orphan"
    )
    authorships: Mapped[list[CandidateAuthorshipModel]] = relationship(
        "CandidateAuthorshipModel", back_populates="job", cascade="all, delete-orphan"
    )
    diagnostics: Mapped[list[EvidenceDiagnosticModel]] = relationship(
        "EvidenceDiagnosticModel", back_populates="job", cascade="all, delete-orphan"
    )


class JobAttemptModel(Base):
    __tablename__ = "job_attempts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    executor_role: Mapped[str] = mapped_column(String(64), nullable=False)
    model_identity: Mapped[str] = mapped_column(String(128), nullable=False)
    start_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    end_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    normalized_outcome: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    progress_classification: Mapped[str | None] = mapped_column(String(64), nullable=True)
    continuation_decision: Mapped[str | None] = mapped_column(String(64), nullable=True)
    corrective_retries_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    same_outcome_streak: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    same_blocker_fingerprint_streak: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    corrective_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    task_class: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    productivity_class: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    premium_reason_code: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    is_same_sha_duplicate: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    error_details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )

    job: Mapped[JobModel] = relationship("JobModel", back_populates="attempts")
    blocker_claims: Mapped[list[BlockerClaimModel]] = relationship(
        "BlockerClaimModel", back_populates="attempt", cascade="all, delete-orphan"
    )


class BlockerClaimModel(Base):
    __tablename__ = "blocker_claims"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    attempt_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("job_attempts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    blocker_type: Mapped[str] = mapped_column(String(64), nullable=False)
    blocker_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    affected_requirement: Mapped[str | None] = mapped_column(String(255), nullable=True)
    failing_invariant: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    attempted_remediation: Mapped[str | None] = mapped_column(Text, nullable=True)
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_agent_solvable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    validation_verdict: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    validation_rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    available_integration_points: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )

    job: Mapped[JobModel] = relationship("JobModel", back_populates="blocker_claims")
    attempt: Mapped[JobAttemptModel] = relationship(
        "JobAttemptModel", back_populates="blocker_claims"
    )


class JobHandoffModel(Base):
    __tablename__ = "job_handoffs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    from_attempt_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("job_attempts.id", ondelete="CASCADE"), nullable=False
    )
    to_attempt_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("job_attempts.id", ondelete="SET NULL"), nullable=True
    )
    from_executor: Mapped[str] = mapped_column(String(64), nullable=False)
    to_executor: Mapped[str] = mapped_column(String(64), nullable=False)
    worktree_path: Mapped[str] = mapped_column(String(512), nullable=False)
    base_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    candidate_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    completed_tasks: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    remaining_tasks: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    manifest_summary: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    checks_summary: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    blockers_summary: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    architectural_notes: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    do_not_redo_guidance: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    authorship_history: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    is_consumed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )

    job: Mapped[JobModel] = relationship("JobModel", back_populates="handoffs")


class CandidateManifestModel(Base):
    __tablename__ = "candidate_manifests"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    attempt_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("job_attempts.id", ondelete="SET NULL"), nullable=True
    )
    candidate_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    tracked_files: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    staged_files: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    untracked_files: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    deleted_files: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    total_files_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    manifest_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )

    job: Mapped[JobModel] = relationship("JobModel", back_populates="manifests")


class CandidateAuthorshipModel(Base):
    __tablename__ = "candidate_authorships"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_role: Mapped[str] = mapped_column(String(64), nullable=False)
    model_identity: Mapped[str] = mapped_column(String(128), nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    files_touched: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    is_primary_author: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )

    job: Mapped[JobModel] = relationship("JobModel", back_populates="authorships")


class EvidenceDiagnosticModel(Base):
    __tablename__ = "evidence_diagnostics"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    attempt_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("job_attempts.id", ondelete="SET NULL"), nullable=True
    )
    stage_type: Mapped[str] = mapped_column(String(64), nullable=False)
    check_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    diagnostic_status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    environment_identity: Mapped[str] = mapped_column(String(128), nullable=False)
    candidate_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_reference: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )

    job: Mapped[JobModel] = relationship("JobModel", back_populates="diagnostics")


class ProviderHealthModel(Base):
    __tablename__ = "provider_health"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="available", nullable=False, index=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_probe_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    consecutive_probe_failures: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    probe_window_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    probe_count_in_window: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_result_class: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_failure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class CapacityWindowModel(Base):
    __tablename__ = "capacity_windows"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    quota_exhausted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )
    capacity_reset_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    retry_after_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_signal: Mapped[str] = mapped_column(String(64), default="unknown", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )


class GitOperationModel(Base):
    __tablename__ = "git_operations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    worktree_path: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    operation_type: Mapped[str] = mapped_column(String(64), nullable=False)
    pid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="RUNNING", nullable=False, index=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class JobLogModel(Base):
    __tablename__ = "job_logs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    stream: Mapped[str] = mapped_column(String(16), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )

    job: Mapped[JobModel] = relationship("JobModel", back_populates="logs")


class CheckResultModel(Base):
    __tablename__ = "check_results"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    check_name: Mapped[str] = mapped_column(String(128), nullable=False)
    command: Mapped[str] = mapped_column(Text, nullable=False)
    exit_code: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    output_snippet: Mapped[str] = mapped_column(Text, nullable=False)
    candidate_sha: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    candidate_generation: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )

    job: Mapped[JobModel] = relationship("JobModel", back_populates="check_results")


class ReviewModel(Base):
    __tablename__ = "reviews"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    change_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    reviewer_role: Mapped[str] = mapped_column(String(64), nullable=False)
    reviewer_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    review_stage: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="CODE_REVIEW", index=True
    )
    contract_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    account_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    budget_authorization_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    budget_reservation_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    billing_origin: Mapped[str | None] = mapped_column(String(64), nullable=True)
    orchestration_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    candidate_generation: Mapped[int | None] = mapped_column(Integer, nullable=True)
    candidate_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    base_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    manifest_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    manifest_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    verdict: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_mixed_authorship: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sa.false()
    )
    authorship_evidence: Mapped[dict] = mapped_column(JSON, nullable=False, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    job: Mapped[JobModel] = relationship("JobModel", back_populates="reviews")
    findings: Mapped[list[ReviewFindingModel]] = relationship(
        "ReviewFindingModel", back_populates="review", cascade="all, delete-orphan"
    )


class ReviewFindingModel(Base):
    __tablename__ = "review_findings"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    review_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("reviews.id", ondelete="CASCADE"), nullable=False, index=True
    )
    severity: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    violated_requirement: Mapped[str] = mapped_column(Text, nullable=False)
    expected_correction: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )

    review: Mapped[ReviewModel] = relationship("ReviewModel", back_populates="findings")


class AuditModel(Base):
    __tablename__ = "audits"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    change_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(64), default="deepseek", nullable=False)
    model: Mapped[str] = mapped_column(String(128), default="deepseek-chat", nullable=False)
    orchestration_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    candidate_generation: Mapped[int | None] = mapped_column(Integer, nullable=True)
    candidate_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    base_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    manifest_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    manifest_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_full_candidate: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    review_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("reviews.id", ondelete="SET NULL"), nullable=True, index=True
    )
    review_verdict: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    risk: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    job: Mapped[JobModel] = relationship("JobModel", back_populates="audits")
    findings: Mapped[list[AuditFindingModel]] = relationship(
        "AuditFindingModel", back_populates="audit", cascade="all, delete-orphan"
    )


class AuditFindingModel(Base):
    __tablename__ = "audit_findings"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    audit_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("audits.id", ondelete="CASCADE"), nullable=False, index=True
    )
    severity: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    file: Mapped[str | None] = mapped_column(String(255), nullable=True)
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )

    audit: Mapped[AuditModel] = relationship("AuditModel", back_populates="findings")


class OpenRouterPricingSnapshotModel(Base):
    __tablename__ = "openrouter_pricing_snapshots"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    canonical_model_identity: Mapped[str] = mapped_column(String(128), nullable=False)
    routed_model_identity: Mapped[str] = mapped_column(String(128), nullable=False)
    prompt_price_per_token: Mapped[Decimal] = mapped_column(Numeric(14, 10), nullable=False)
    output_price_per_token: Mapped[Decimal] = mapped_column(Numeric(14, 10), nullable=False)
    additional_cost_per_request: Mapped[Decimal] = mapped_column(
        Numeric(10, 6), default=Decimal("0.0"), nullable=False
    )
    currency: Mapped[str] = mapped_column(String(3), default="USD", nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, server_default="openrouter")
    account_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    billing_origin: Mapped[str] = mapped_column(
        String(64), nullable=False, server_default="openrouter"
    )
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class BudgetReservationModel(Base):
    __tablename__ = "budget_reservations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    change_id: Mapped[str] = mapped_column(String(128), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    canonical_model_identity: Mapped[str] = mapped_column(String(128), nullable=False)
    reserved_amount_usd: Mapped[Decimal] = mapped_column(Numeric(10, 6), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    pricing_snapshot_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("openrouter_pricing_snapshots.id", ondelete="RESTRICT"),
        nullable=False,
    )
    correlation_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, server_default="openrouter")
    account_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    stage: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="LEGACY_OPENROUTER"
    )
    billing_origin: Mapped[str] = mapped_column(
        String(64), nullable=False, server_default="openrouter"
    )
    authorization_id: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True)
    max_requests: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    consumed_requests: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    consumed_input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    consumed_output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    consumed_amount_usd: Mapped[Decimal] = mapped_column(
        Numeric(10, 6), nullable=False, server_default="0"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class BudgetLedgerModel(Base):
    __tablename__ = "budget_ledger"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    reservation_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("budget_reservations.id", ondelete="SET NULL"), nullable=True
    )
    project_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    change_id: Mapped[str] = mapped_column(String(128), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), default="openrouter", nullable=False)
    account_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    stage: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="LEGACY_OPENROUTER"
    )
    billing_origin: Mapped[str] = mapped_column(
        String(64), nullable=False, server_default="openrouter"
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    canonical_model_identity: Mapped[str] = mapped_column(String(128), nullable=False)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completion_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cache_read_input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cache_miss_input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cache_creation_input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    amount_usd: Mapped[Decimal] = mapped_column(Numeric(10, 6), nullable=False)
    entry_type: Mapped[str] = mapped_column(String(32), nullable=False)
    usage_identity: Mapped[str | None] = mapped_column(String(256), nullable=True, unique=True)
    source: Mapped[str | None] = mapped_column(String(128), nullable=True)
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )


class OrchestrationRunModel(Base):
    __tablename__ = "orchestration_runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    change_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    base_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    current_stage: Mapped[str] = mapped_column(
        String(32), default="ADMITTED", nullable=False, index=True
    )
    resumable_stage: Mapped[str] = mapped_column(String(32), default="ADMITTED", nullable=False)
    stop_outcome: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    human_gate: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    stop_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    stop_details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    active_job_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    current_generation: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    current_candidate_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    project: Mapped[ProjectModel] = relationship("ProjectModel")
    active_job: Mapped[JobModel | None] = relationship("JobModel")
    stage_events: Mapped[list[OrchestrationStageEventModel]] = relationship(
        "OrchestrationStageEventModel", back_populates="run", cascade="all, delete-orphan"
    )
    candidates: Mapped[list[OrchestrationCandidateModel]] = relationship(
        "OrchestrationCandidateModel", back_populates="run", cascade="all, delete-orphan"
    )
    external_actions: Mapped[list[OrchestrationExternalActionModel]] = relationship(
        "OrchestrationExternalActionModel", back_populates="run", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index(
            "uq_active_orchestration_run",
            "project_id",
            "change_name",
            unique=True,
            postgresql_where=text("is_active = true"),
            sqlite_where=text("is_active = 1"),
        ),
    )


class OrchestrationStageEventModel(Base):
    __tablename__ = "orchestration_stage_events"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("orchestration_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    from_stage: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_stage: Mapped[str] = mapped_column(String(32), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), default="STAGE_TRANSITION", nullable=False)
    transition_key: Mapped[str | None] = mapped_column(
        String(128), unique=True, nullable=True, index=True
    )
    evidence_references: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    actor: Mapped[str] = mapped_column(String(64), default="system", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )

    run: Mapped[OrchestrationRunModel] = relationship(
        "OrchestrationRunModel", back_populates="stage_events"
    )


class OrchestrationCandidateModel(Base):
    __tablename__ = "orchestration_candidates"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("orchestration_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    generation: Mapped[int] = mapped_column(Integer, nullable=False)
    base_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    candidate_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    candidate_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    manifest_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("candidate_manifests.id", ondelete="SET NULL"), nullable=True
    )
    manifest_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    authorship_summary: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    is_frozen: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    superseded_by_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )

    run: Mapped[OrchestrationRunModel] = relationship(
        "OrchestrationRunModel", back_populates="candidates"
    )
    manifest: Mapped[CandidateManifestModel | None] = relationship("CandidateManifestModel")

    __table_args__ = (
        UniqueConstraint("run_id", "generation", name="uq_orchestration_candidate_generation"),
    )


class CandidateRemediationModel(Base):
    __tablename__ = "candidate_remediations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("orchestration_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_candidate_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_generation: Mapped[int] = mapped_column(Integer, nullable=False)
    source_candidate_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    source_base_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    contract_version: Mapped[str] = mapped_column(String(32), nullable=False)
    contract_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    contract_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    failure_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    workspace_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    branch_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    authorized_paths: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    tree_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    result_candidate_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    result_generation: Mapped[int | None] = mapped_column(Integer, nullable=True)
    result_candidate_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "run_id",
            "source_generation",
            "source_candidate_sha",
            "contract_hash",
            name="uq_candidate_remediation_identity",
        ),
    )


class DurableSagaModel(Base):
    __tablename__ = "durable_sagas"

    __table_args__ = (
        Index(
            "uq_active_intake_saga",
            "project_id",
            "work_item_key",
            unique=True,
            postgresql_where=text("saga_type = 'INTAKE' AND status IN ('IN_PROGRESS', 'BLOCKED')"),
            sqlite_where=text("saga_type = 'INTAKE' AND status IN ('IN_PROGRESS', 'BLOCKED')"),
        ),
        Index(
            "uq_active_closure_saga",
            "project_id",
            "work_item_key",
            unique=True,
            postgresql_where=text("saga_type = 'CLOSURE' AND status IN ('IN_PROGRESS', 'BLOCKED')"),
            sqlite_where=text("saga_type = 'CLOSURE' AND status IN ('IN_PROGRESS', 'BLOCKED')"),
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    saga_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    work_item_key: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    change_name: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    run_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("orchestration_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    job_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    generation: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    current_phase: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default="IN_PROGRESS", nullable=False, index=True
    )
    last_observed_outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    blocking_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_references: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    project: Mapped[ProjectModel] = relationship("ProjectModel", back_populates="sagas")
    external_actions: Mapped[list[OrchestrationExternalActionModel]] = relationship(
        "OrchestrationExternalActionModel", back_populates="saga", cascade="all, delete-orphan"
    )


class OrchestrationExternalActionModel(Base):
    __tablename__ = "orchestration_external_actions"
    __table_args__ = (
        CheckConstraint(
            "run_id IS NOT NULL OR saga_id IS NOT NULL", name="ck_external_action_ownership"
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("orchestration_runs.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    saga_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("durable_sagas.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    action_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    action_type: Mapped[str] = mapped_column(String(32), nullable=False)
    target_identity: Mapped[str] = mapped_column(String(255), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    candidate_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    generation: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="RESERVED", nullable=False, index=True)
    remote_identifier: Mapped[str | None] = mapped_column(String(255), nullable=True)
    result_payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_claim_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_fence_token: Mapped[int | None] = mapped_column(sa.BigInteger, nullable=True)
    last_dispatch_intent_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reserved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    reconciled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    run: Mapped[OrchestrationRunModel | None] = relationship(
        "OrchestrationRunModel", back_populates="external_actions"
    )
    saga: Mapped[DurableSagaModel | None] = relationship(
        "DurableSagaModel", back_populates="external_actions"
    )




class OperatorActionRecordModel(Base):
    __tablename__ = "operator_action_records"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    action_request_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    project_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    change_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    run_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("orchestration_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    job_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    action_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    actor_identity: Mapped[str] = mapped_column(String(128), default="operator", nullable=False)
    source_interface: Mapped[str] = mapped_column(String(64), default="tui", nullable=False)
    precondition_stage: Mapped[str | None] = mapped_column(String(64), nullable=True)
    precondition_gate: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="ACCEPTED", nullable=False, index=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    resulting_stage: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resulting_outcome: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resulting_gate: Mapped[str | None] = mapped_column(String(64), nullable=True)
    evidence_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    parameters_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    result_payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )

    project: Mapped[ProjectModel] = relationship("ProjectModel")
    run: Mapped[OrchestrationRunModel | None] = relationship("OrchestrationRunModel")


class ProviderEfficiencyMetricsModel(Base):
    __tablename__ = "provider_efficiency_metrics"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("orchestration_runs.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    change_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    attempts_by_provider: Mapped[dict[str, int]] = mapped_column(JSON, default=dict, nullable=False)
    duration_by_provider_ms: Mapped[dict[str, int]] = mapped_column(
        JSON, default=dict, nullable=False
    )
    productive_attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    no_progress_attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    same_sha_retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    same_sha_retry_suppressed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    corrective_retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reassignments_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reassignment_reason_codes: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    provider_exhaustion_events: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    drain_transitions: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    premium_provider_assignments: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    premium_provider_reason_codes: Mapped[list[str]] = mapped_column(
        JSON, default=list, nullable=False
    )
    candidate_generations_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    time_to_candidate_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    time_to_checks_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    time_to_review_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    time_to_pr_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_cycle_time_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    human_gates_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    operator_actions_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    self_hosting_native_phases: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    self_hosting_total_phases: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    self_hosting_percentage: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )

    project: Mapped[ProjectModel] = relationship("ProjectModel")
    run: Mapped[OrchestrationRunModel] = relationship("OrchestrationRunModel")


class AuthorizedOperatorModel(Base):
    __tablename__ = "authorized_operators"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    google_sub: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class AuthSessionModel(Base):
    __tablename__ = "auth_sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_token_hash: Mapped[str] = mapped_column(
        String(128), unique=True, nullable=False, index=True
    )
    operator_email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    google_sub: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(Text, nullable=True)


class AuthAuditEventModel(Base):
    __tablename__ = "auth_audit_events"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    operator_email: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    google_sub: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(Text, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )


class TaskClassificationSnapshotModel(Base):
    __tablename__ = "task_classification_snapshots"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    change_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey(
            "changes.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_task_classification_snapshots_change_id",
        ),
        nullable=True,
        index=True,
    )
    job_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey(
            "jobs.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_task_classification_snapshots_job_id",
        ),
        nullable=True,
        index=True,
    )
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    classifier_version: Mapped[str] = mapped_column(String(16), nullable=False)
    complexity: Mapped[str] = mapped_column(String(16), nullable=False)
    risk_profile: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, server_default=sa.text("'{}'"), nullable=False
    )
    surface_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    surface_details: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, server_default=sa.text("'{}'"), nullable=False
    )
    signals: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, server_default=sa.text("'{}'"), nullable=False
    )
    rule_identifiers: Mapped[list[str]] = mapped_column(
        JSON, default=list, server_default=sa.text("'[]'"), nullable=False
    )
    evidence_source: Mapped[str] = mapped_column(String(32), nullable=False)
    classification_completeness: Mapped[str] = mapped_column(String(16), nullable=False)
    missing_signals: Mapped[list[str]] = mapped_column(
        JSON, default=list, server_default=sa.text("'[]'"), nullable=False
    )
    pre_execution_snapshot_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey(
            "task_classification_snapshots.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_task_classification_snapshots_pre_execution_snapshot_id",
        ),
        nullable=True,
        index=True,
    )
    composite_surface: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sa.false(), nullable=False
    )
    breadth_mismatch_detected: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sa.false(), nullable=False
    )
    is_legacy: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sa.false(), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )

    pre_execution_snapshot: Mapped[TaskClassificationSnapshotModel | None] = relationship(
        "TaskClassificationSnapshotModel",
        remote_side="TaskClassificationSnapshotModel.id",
        foreign_keys=[pre_execution_snapshot_id],
    )


class ProjectManagedRepositoryBindingModel(Base):
    __tablename__ = "project_managed_repository_bindings"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    canonical_repository_identity: Mapped[str] = mapped_column(
        String(255), nullable=False, index=True
    )
    remote_name: Mapped[str] = mapped_column(String(64), default="origin", nullable=False)
    managed_repository_root: Mapped[str] = mapped_column(String(512), nullable=False)
    worktree_parent_dir: Mapped[str] = mapped_column(String(512), nullable=False)
    default_base_branch: Mapped[str] = mapped_column(String(128), default="main", nullable=False)
    ownership_marker_filename: Mapped[str] = mapped_column(
        String(128), default=".minime-managed-project.json", nullable=False
    )
    is_valid: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    mismatch_reasons: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    project: Mapped[ProjectModel] = relationship("ProjectModel")


class OrchestrationWorktreeOwnershipModel(Base):
    __tablename__ = "orchestration_worktree_ownerships"
    __table_args__ = (
        UniqueConstraint(
            "canonical_worktree_path", name="uq_orchestration_worktree_ownership_path"
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    run_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    change_name: Mapped[str] = mapped_column(String(128), nullable=False)
    canonical_worktree_path: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    source_repository_identity: Mapped[str] = mapped_column(String(255), nullable=False)
    source_base_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    branch: Mapped[str] = mapped_column(String(128), nullable=False)
    creation_state: Mapped[str] = mapped_column(
        String(32), default="PENDING", nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    project: Mapped[ProjectModel] = relationship("ProjectModel")


class IntakeWorkspaceOwnershipModel(Base):
    __tablename__ = "intake_workspace_ownerships"
    __table_args__ = (
        Index(
            "uq_intake_workspace_active_item",
            "project_id",
            "item_key",
            unique=True,
            postgresql_where=text("creation_state IN ('RESERVED', 'CREATING', 'ACTIVE')"),
            sqlite_where=text("creation_state IN ('RESERVED', 'CREATING', 'ACTIVE')"),
        ),
        Index(
            "uq_intake_workspace_active_path",
            "canonical_workspace_path",
            unique=True,
            postgresql_where=text("creation_state IN ('RESERVED', 'CREATING', 'ACTIVE')"),
            sqlite_where=text("creation_state IN ('RESERVED', 'CREATING', 'ACTIVE')"),
        ),
        Index(
            "uq_intake_workspace_active_saga",
            "saga_id",
            unique=True,
            postgresql_where=text("creation_state IN ('RESERVED', 'CREATING', 'ACTIVE')"),
            sqlite_where=text("creation_state IN ('RESERVED', 'CREATING', 'ACTIVE')"),
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    item_key: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    saga_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    change_name: Mapped[str] = mapped_column(String(128), nullable=False)
    canonical_workspace_path: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    canonical_repository_identity: Mapped[str] = mapped_column(String(255), nullable=False)
    base_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    head_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    creation_state: Mapped[str] = mapped_column(
        String(32), default="RESERVED", nullable=False, index=True
    )
    publication_state: Mapped[str] = mapped_column(
        String(32), default="UNPUBLISHED", nullable=False, index=True
    )
    published_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    published_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    project: Mapped[ProjectModel] = relationship("ProjectModel")


class RecoveryClaimModel(Base):
    __tablename__ = "recovery_claims"

    claim_key: Mapped[str] = mapped_column(String(255), primary_key=True)
    fence_token: Mapped[int] = mapped_column(sa.BigInteger, default=1, nullable=False)
    owner_instance_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    claimed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    heartbeat_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    lease_expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_decision_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class RecoveryDecisionModel(Base):
    __tablename__ = "recovery_decisions"
    __table_args__ = (
        UniqueConstraint("cycle_id", "claim_key", name="uq_recovery_decisions_cycle_claim"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    cycle_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    claim_key: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    identity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    identity_id: Mapped[str] = mapped_column(String(255), nullable=False)
    project_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    change_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    prior_checkpoint: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    observation_refs: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    classification: Mapped[str] = mapped_column(String(64), nullable=False)
    planned_action: Mapped[str] = mapped_column(String(64), nullable=False)
    fence_token: Mapped[int | None] = mapped_column(sa.BigInteger, nullable=True)
    status: Mapped[str] = mapped_column(String(64), default="PLANNED", nullable=False)
    result_payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class WatchdogSettingsModel(Base):
    """Single global, non-secret Watchdog configuration."""

    __tablename__ = "watchdog_settings"
    __table_args__ = (
        CheckConstraint("settings_id = 'global'", name="ck_watchdog_settings_singleton"),
        CheckConstraint("inactivity_threshold_minutes > 0", name="ck_watchdog_threshold_positive"),
        CheckConstraint("mode IN ('diagnostic_only', 'mechanical_remediation')", name="ck_watchdog_mode"),
        CheckConstraint(
            "(provider_id IS NULL AND harness_id IS NULL AND canonical_model_id IS NULL) OR "
            "(provider_id IS NOT NULL AND harness_id IS NOT NULL AND canonical_model_id IS NOT NULL)",
            name="ck_watchdog_model_selection_complete",
        ),
    )

    settings_id: Mapped[str] = mapped_column(String(16), primary_key=True, default="global")
    provider_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    harness_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    canonical_model_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    inactivity_threshold_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=3, server_default="3")
    mode: Mapped[str] = mapped_column(String(32), nullable=False, default="diagnostic_only", server_default="diagnostic_only")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class WatchdogDiagnosisModel(Base):
    """Sanitized, candidate-bound diagnosis and optional improvement draft."""

    __tablename__ = "watchdog_diagnoses"
    __table_args__ = (
        UniqueConstraint(
            "run_id",
            "stage",
            "candidate_generation",
            "event_identity",
            name="uq_watchdog_run_stage_generation_event",
        ),
        CheckConstraint("suggestion_status IN ('pending', 'converted', 'discarded')", name="ck_watchdog_suggestion_status"),
        Index("ix_watchdog_diagnoses_feed", "project_id", "suggestion_status", "created_at"),
        Index("ix_watchdog_diagnoses_run", "run_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    run_id: Mapped[str] = mapped_column(String(64), ForeignKey("orchestration_runs.id", ondelete="CASCADE"), nullable=False)
    change_name: Mapped[str] = mapped_column(String(128), nullable=False)
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    candidate_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    candidate_generation: Mapped[int] = mapped_column(Integer, nullable=False)
    event_identity: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    transition_key: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    root_cause: Mapped[str] = mapped_column(String(128), nullable=False)
    affected_component: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    action: Mapped[str | None] = mapped_column(String(128), nullable=True)
    action_result: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    improvement_suggestion: Mapped[str | None] = mapped_column(Text, nullable=True)
    suggestion_status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", server_default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class ExternalActionAttemptModel(Base):
    __tablename__ = "external_action_attempts"
    __table_args__ = (
        UniqueConstraint("dispatch_intent_key", name="uq_external_action_dispatch_intent"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    action_key: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("orchestration_external_actions.action_key", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    claim_key: Mapped[str] = mapped_column(String(255), nullable=False)
    fence_token: Mapped[int] = mapped_column(sa.BigInteger, nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    dispatch_intent_key: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), default="EXECUTING", nullable=False)
    result_payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class DeferredTransitionModel(Base):
    __tablename__ = "deferred_transitions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    transition_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_project_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="PENDING", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PushSubscriptionModel(Base):
    __tablename__ = "push_subscriptions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    operator_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    endpoint: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    p256dh: Mapped[str] = mapped_column(Text, nullable=False)
    auth: Mapped[str] = mapped_column(Text, nullable=False)
    device_label: Mapped[str | None] = mapped_column(String(128), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    category_stage_transitions: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    category_human_required: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    category_terminal_outcomes: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class OperatorNotificationPreferenceModel(Base):
    """Per-operator external notification delivery preferences (independent of device push subs)."""

    __tablename__ = "operator_notification_preferences"

    operator_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    external_delivery_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    human_required: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    terminal_outcomes: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    stage_transitions: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class OperationalNoticeModel(Base):
    """Durable in-app operational notices shown in the global header bell inbox."""

    __tablename__ = "operational_notices"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    dedupe_key: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    notice_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    issue_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(64), nullable=False)
    failure_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    candidate_version: Mapped[str | None] = mapped_column(String(128), nullable=True)
    published_version: Mapped[str | None] = mapped_column(String(128), nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )
