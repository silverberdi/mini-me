"""Domain interfaces for repositories and external adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol, runtime_checkable

from minime.domain.enums import (
    ExternalActionStatus,
    ExternalOutcome,
    ExternalReasonCode,
    GitOperationStatus,
    HumanGate,
    OrchestrationStage,
    OrchestrationStopOutcome,
    SagaStatus,
    SagaType,
)
from minime.domain.models import (
    AuditFinding,
    AuditRecord,
    AuthAuditEvent,
    AuthorizedOperator,
    AuthSession,
    BlockerClaim,
    BudgetLedgerEntry,
    BudgetReservation,
    CandidateAuthorship,
    CandidateManifest,
    CapacityWindow,
    Change,
    CheckResult,
    DeferredTransition,
    DispatchAuthorization,
    DurableSaga,
    Event,
    EvidenceDiagnostic,
    ExternalActionAttempt,
    ExternalActionResult,
    GitOperation,
    IntakeWorkspaceOwnership,
    IntegrityAudit,
    Job,
    JobAttempt,
    JobHandoff,
    JobLog,
    MetricFact,
    OpenRouterPricingSnapshot,
    OperatorActionRecord,
    OrchestrationCandidate,
    OrchestrationExternalAction,
    OrchestrationRun,
    OrchestrationStageEvent,
    OrchestrationWorktreeOwnership,
    PreviewSession,
    Project,
    ProjectBinding,
    ProjectManagedRepositoryBinding,
    ProviderEfficiencyMetrics,
    ProviderHealth,
    RecoveryClaim,
    RecoveryClaimContext,
    RecoveryDecision,
    Review,
    ReviewFinding,
    TaskClassificationSnapshot,
    ValidationRun,
)


class ProjectRepositoryInterface(ABC):
    @abstractmethod
    def save(self, project: Project) -> None: ...

    @abstractmethod
    def get_by_id(self, project_id: str) -> Project | None: ...

    @abstractmethod
    def list_all(self) -> list[Project]: ...

    @abstractmethod
    def delete(self, project_id: str) -> None: ...


class ChangeRepositoryInterface(ABC):
    @abstractmethod
    def save(self, change: Change) -> None: ...

    @abstractmethod
    def get_by_id(self, change_id: str) -> Change | None: ...

    @abstractmethod
    def get_by_name(self, project_id: str, name: str) -> Change | None: ...

    @abstractmethod
    def list_by_project(self, project_id: str) -> list[Change]: ...


class ProjectBindingRepositoryInterface(ABC):
    @abstractmethod
    def save(self, binding: ProjectBinding) -> None: ...

    @abstractmethod
    def get_by_id(self, binding_id: str) -> ProjectBinding | None: ...

    @abstractmethod
    def get_by_project_and_change(
        self, project_id: str, change_name: str
    ) -> ProjectBinding | None: ...


class ProjectManagedRepositoryBindingRepositoryInterface(ABC):
    @abstractmethod
    def save(self, binding: ProjectManagedRepositoryBinding) -> None: ...

    @abstractmethod
    def list_all(self) -> list[ProjectManagedRepositoryBinding]: ...

    @abstractmethod
    def get_by_project_id(self, project_id: str) -> ProjectManagedRepositoryBinding | None: ...

    @abstractmethod
    def get_by_repository_identity(
        self, canonical_repository_identity: str
    ) -> ProjectManagedRepositoryBinding | None: ...


class OrchestrationWorktreeOwnershipRepositoryInterface(ABC):
    @abstractmethod
    def save(self, ownership: OrchestrationWorktreeOwnership) -> None: ...

    @abstractmethod
    def get_by_id(self, worktree_id: str) -> OrchestrationWorktreeOwnership | None: ...

    @abstractmethod
    def get_by_canonical_path(
        self, canonical_worktree_path: str
    ) -> OrchestrationWorktreeOwnership | None: ...

    @abstractmethod
    def get_by_job_id(self, job_id: str) -> OrchestrationWorktreeOwnership | None: ...

    @abstractmethod
    def list_by_project(self, project_id: str) -> list[OrchestrationWorktreeOwnership]: ...

    @abstractmethod
    def list_by_run(self, run_id: str) -> list[OrchestrationWorktreeOwnership]: ...

    @abstractmethod
    def list_active(self) -> list[OrchestrationWorktreeOwnership]: ...

    @abstractmethod
    def delete(self, worktree_id: str) -> None: ...


class IntakeWorkspaceOwnershipRepositoryInterface(ABC):
    @abstractmethod
    def save(self, ownership: IntakeWorkspaceOwnership) -> None: ...

    @abstractmethod
    def get_by_id(self, workspace_id: str) -> IntakeWorkspaceOwnership | None: ...

    @abstractmethod
    def get_by_canonical_path(
        self, canonical_workspace_path: str
    ) -> IntakeWorkspaceOwnership | None: ...

    @abstractmethod
    def get_by_item_key(
        self, project_id: str, item_key: str
    ) -> IntakeWorkspaceOwnership | None: ...

    @abstractmethod
    def get_by_saga_id(self, saga_id: str) -> IntakeWorkspaceOwnership | None: ...

    @abstractmethod
    def get_active_by_item_key(
        self, project_id: str, item_key: str
    ) -> IntakeWorkspaceOwnership | None: ...

    @abstractmethod
    def get_active_by_canonical_path(
        self, canonical_workspace_path: str
    ) -> IntakeWorkspaceOwnership | None: ...

    @abstractmethod
    def get_active_by_saga_id(self, saga_id: str) -> IntakeWorkspaceOwnership | None: ...

    @abstractmethod
    def list_by_project(self, project_id: str) -> list[IntakeWorkspaceOwnership]: ...

    @abstractmethod
    def list_active(self) -> list[IntakeWorkspaceOwnership]: ...

    @abstractmethod
    def delete(self, workspace_id: str) -> None: ...


class EventRepositoryInterface(ABC):
    @abstractmethod
    def save(self, event: Event) -> None: ...

    @abstractmethod
    def list_events(
        self,
        project_id: str | None = None,
        change_id: str | None = None,
        limit: int = 100,
    ) -> list[Event]: ...

    @abstractmethod
    def count_events(
        self,
        event_type: str,
        provider: str | None = None,
        since: datetime | None = None,
    ) -> int: ...


class MetricFactRepositoryInterface(ABC):
    @abstractmethod
    def save(self, fact: MetricFact) -> None: ...

    @abstractmethod
    def list_facts(
        self,
        project_id: str | None = None,
        change_id: str | None = None,
        metric_name: str | None = None,
        limit: int = 100,
    ) -> list[MetricFact]: ...


class JobRepositoryInterface(ABC):
    @abstractmethod
    def save(self, job: Job) -> None: ...

    @abstractmethod
    def get_by_id(self, job_id: str) -> Job | None: ...

    @abstractmethod
    def list_by_project(self, project_id: str, limit: int = 100) -> list[Job]: ...

    @abstractmethod
    def list_active_jobs(self) -> list[Job]: ...

    @abstractmethod
    def transition(
        self,
        job_id: str,
        new_status: str,
        error_message: str | None = None,
        claim_context: Any | None = None,
    ) -> Job: ...

    @abstractmethod
    def set_waiting_capacity(
        self,
        job_id: str,
        waiting_provider: str,
        reason: str,
        expected_reset_at: datetime | None = None,
        claim_context: Any | None = None,
    ) -> Job: ...

    @abstractmethod
    def set_recovery_blocked(
        self,
        job_id: str,
        reason: str,
        claim_context: Any | None = None,
    ) -> Job: ...

    @abstractmethod
    def update_executor_fenced(
        self,
        job_id: str,
        current_executor: str,
        claim_context: Any | None = None,
    ) -> Job: ...


class JobLogRepositoryInterface(ABC):
    @abstractmethod
    def save(self, log: JobLog) -> None: ...

    @abstractmethod
    def list_by_job(self, job_id: str, limit: int = 500) -> list[JobLog]: ...


class CheckResultRepositoryInterface(ABC):
    @abstractmethod
    def save(self, result: CheckResult) -> None: ...

    @abstractmethod
    def list_by_job(self, job_id: str) -> list[CheckResult]: ...


class ReviewRepositoryInterface(ABC):
    @abstractmethod
    def save(self, review: Review) -> None: ...

    @abstractmethod
    def get_by_id(self, review_id: str) -> Review | None: ...

    @abstractmethod
    def get_by_job_id(self, job_id: str) -> Review | None: ...

    @abstractmethod
    def get_by_job_stage(self, job_id: str, review_stage: str) -> Review | None: ...

    @abstractmethod
    def list_by_job(self, job_id: str) -> list[Review]: ...

    @abstractmethod
    def list_by_project(self, project_id: str, limit: int = 100) -> list[Review]: ...

    @abstractmethod
    def transition(
        self,
        review_id: str,
        new_status: str,
        verdict: str | None = None,
        summary: str | None = None,
        error_message: str | None = None,
    ) -> Review: ...


class ReviewFindingRepositoryInterface(ABC):
    @abstractmethod
    def save(self, finding: ReviewFinding) -> None: ...

    @abstractmethod
    def list_by_review(self, review_id: str) -> list[ReviewFinding]: ...


class AuditRepositoryInterface(ABC):
    @abstractmethod
    def save(self, audit: AuditRecord) -> None: ...

    @abstractmethod
    def get_by_id(self, audit_id: str) -> AuditRecord | None: ...

    @abstractmethod
    def get_by_job_id(self, job_id: str) -> AuditRecord | None: ...

    @abstractmethod
    def list_by_project(self, project_id: str, limit: int = 100) -> list[AuditRecord]: ...

    @abstractmethod
    def transition(
        self,
        audit_id: str,
        new_status: str,
        risk: str | None = None,
        summary: str | None = None,
        error_message: str | None = None,
    ) -> AuditRecord: ...


class AuditFindingRepositoryInterface(ABC):
    @abstractmethod
    def save(self, finding: AuditFinding) -> None: ...

    @abstractmethod
    def list_by_audit(self, audit_id: str) -> list[AuditFinding]: ...


class ProviderHealthRepositoryInterface(ABC):
    @abstractmethod
    def save(self, health: ProviderHealth) -> None: ...

    @abstractmethod
    def get_by_provider(self, provider: str) -> ProviderHealth | None: ...

    @abstractmethod
    def get_by_provider_for_update(self, provider: str) -> ProviderHealth | None: ...

    @abstractmethod
    def list_all(self) -> list[ProviderHealth]: ...

    @abstractmethod
    def update_health(
        self,
        provider: str,
        status: str,
        result_class: str | None = None,
        error_summary: str | None = None,
        consecutive_failures: int | None = None,
        observation_timestamp: datetime | None = None,
    ) -> ProviderHealth: ...


class CapacityWindowRepositoryInterface(ABC):
    @abstractmethod
    def save(self, window: CapacityWindow) -> None: ...

    @abstractmethod
    def get_latest_for_provider(self, provider: str) -> CapacityWindow | None: ...

    @abstractmethod
    def list_by_provider(self, provider: str, limit: int = 50) -> list[CapacityWindow]: ...


class GitOperationRepositoryInterface(ABC):
    @abstractmethod
    def save(self, operation: GitOperation) -> None: ...

    @abstractmethod
    def get_by_id(self, operation_id: str) -> GitOperation | None: ...

    @abstractmethod
    def list_by_job(self, job_id: str) -> list[GitOperation]: ...

    @abstractmethod
    def list_by_worktree(self, worktree_path: str) -> list[GitOperation]: ...

    @abstractmethod
    def update_status(
        self,
        operation_id: str,
        status: GitOperationStatus,
        completed_at: datetime | None = None,
    ) -> GitOperation | None: ...


class OpenRouterPricingSnapshotRepositoryInterface(ABC):
    @abstractmethod
    def save(self, snapshot: OpenRouterPricingSnapshot) -> None: ...

    @abstractmethod
    def get_by_id(self, snapshot_id: str) -> OpenRouterPricingSnapshot | None: ...


class BudgetReservationRepositoryInterface(ABC):
    @abstractmethod
    def save(self, reservation: BudgetReservation) -> None: ...

    @abstractmethod
    def get_by_id(self, reservation_id: str) -> BudgetReservation | None: ...

    @abstractmethod
    def get_by_idempotency_key(self, idempotency_key: str) -> BudgetReservation | None: ...

    def get_by_id_for_update(self, reservation_id: str) -> BudgetReservation | None:
        return self.get_by_id(reservation_id)

    def reserve_stage_request(
        self,
        *,
        reservation_id: str,
        project_id: str,
        run_id: str,
        model: str,
        provider: str,
        account_fingerprint: str,
        authorization_id: str,
        input_tokens: int,
        output_tokens: int,
        amount_usd: Decimal,
    ) -> tuple[bool, str, int | None, int, int, Decimal] | None:
        """Atomically consume one request from an explicitly authorized stage reservation."""
        return None

    @abstractmethod
    def list_by_project(self, project_id: str) -> list[BudgetReservation]: ...


class BudgetLedgerRepositoryInterface(ABC):
    @abstractmethod
    def save(self, entry: BudgetLedgerEntry) -> None: ...

    @abstractmethod
    def list_by_project(self, project_id: str) -> list[BudgetLedgerEntry]: ...

    @abstractmethod
    def get_by_usage_identity(self, usage_identity: str) -> BudgetLedgerEntry | None: ...


class JobAttemptRepositoryInterface(ABC):
    @abstractmethod
    def save(self, attempt: JobAttempt) -> None: ...

    @abstractmethod
    def get_by_id(self, attempt_id: str) -> JobAttempt | None: ...

    @abstractmethod
    def list_by_job(self, job_id: str) -> list[JobAttempt]: ...

    @abstractmethod
    def get_latest_attempt(self, job_id: str) -> JobAttempt | None: ...


class BlockerClaimRepositoryInterface(ABC):
    @abstractmethod
    def save(self, claim: BlockerClaim) -> None: ...

    @abstractmethod
    def get_by_id(self, claim_id: str) -> BlockerClaim | None: ...

    @abstractmethod
    def list_by_job(self, job_id: str) -> list[BlockerClaim]: ...

    @abstractmethod
    def list_by_attempt(self, attempt_id: str) -> list[BlockerClaim]: ...


class JobHandoffRepositoryInterface(ABC):
    @abstractmethod
    def save(self, handoff: JobHandoff) -> None: ...

    @abstractmethod
    def get_by_id(self, handoff_id: str) -> JobHandoff | None: ...

    @abstractmethod
    def get_latest_handoff(self, job_id: str) -> JobHandoff | None: ...

    @abstractmethod
    def list_by_job(self, job_id: str) -> list[JobHandoff]: ...


class CandidateManifestRepositoryInterface(ABC):
    @abstractmethod
    def save(self, manifest: CandidateManifest) -> None: ...

    @abstractmethod
    def get_by_id(self, manifest_id: str) -> CandidateManifest | None: ...

    @abstractmethod
    def get_by_candidate_sha(self, job_id: str, candidate_sha: str) -> CandidateManifest | None: ...

    @abstractmethod
    def get_latest_manifest(self, job_id: str) -> CandidateManifest | None: ...


class CandidateAuthorshipRepositoryInterface(ABC):
    @abstractmethod
    def save(self, authorship: CandidateAuthorship) -> None: ...

    @abstractmethod
    def list_by_job(self, job_id: str) -> list[CandidateAuthorship]: ...


class EvidenceDiagnosticRepositoryInterface(ABC):
    @abstractmethod
    def save(self, diagnostic: EvidenceDiagnostic) -> None: ...

    @abstractmethod
    def list_by_job(self, job_id: str) -> list[EvidenceDiagnostic]: ...

    @abstractmethod
    def list_by_attempt(self, attempt_id: str) -> list[EvidenceDiagnostic]: ...


class OrchestrationRunRepositoryInterface(ABC):
    @abstractmethod
    def save(self, run: OrchestrationRun) -> None: ...

    @abstractmethod
    def get_by_id(self, run_id: str) -> OrchestrationRun | None: ...

    def get_for_update(self, run_id: str) -> OrchestrationRun | None:
        return self.get_by_id(run_id)

    @abstractmethod
    def get_active_run(self, project_id: str, change_name: str) -> OrchestrationRun | None: ...

    @abstractmethod
    def list_runs(
        self,
        project_id: str | None = None,
        change_name: str | None = None,
        is_active: bool | None = None,
    ) -> list[OrchestrationRun]: ...

    @abstractmethod
    def update_stage(
        self,
        run_id: str,
        current_stage: OrchestrationStage,
        resumable_stage: OrchestrationStage,
        claim_context: RecoveryClaimContext | None = None,
    ) -> OrchestrationRun: ...

    @abstractmethod
    def update_stop_outcome(
        self,
        run_id: str,
        stop_outcome: OrchestrationStopOutcome,
        human_gate: HumanGate | None = None,
        stop_reason: str | None = None,
        stop_details: dict[str, Any] | None = None,
        is_active: bool = False,
        claim_context: RecoveryClaimContext | None = None,
    ) -> OrchestrationRun: ...

    @abstractmethod
    def update_candidate_binding(
        self,
        run_id: str,
        current_generation: int,
        current_candidate_sha: str | None,
    ) -> OrchestrationRun: ...

    @abstractmethod
    def update_active_job(
        self,
        run_id: str,
        active_job_id: str | None,
    ) -> OrchestrationRun: ...


class OrchestrationStageEventRepositoryInterface(ABC):
    @abstractmethod
    def save(self, event: OrchestrationStageEvent) -> None: ...

    @abstractmethod
    def list_by_run(self, run_id: str) -> list[OrchestrationStageEvent]: ...

    @abstractmethod
    def get_by_transition_key(self, transition_key: str) -> OrchestrationStageEvent | None: ...

    @abstractmethod
    def update_evidence(self, event_id: str, evidence: dict[str, Any]) -> None: ...


class OrchestrationCandidateRepositoryInterface(ABC):
    @abstractmethod
    def save(self, candidate: OrchestrationCandidate) -> None: ...

    @abstractmethod
    def get_by_id(self, candidate_id: str) -> OrchestrationCandidate | None: ...

    @abstractmethod
    def get_by_generation(self, run_id: str, generation: int) -> OrchestrationCandidate | None: ...

    @abstractmethod
    def get_latest_for_run(self, run_id: str) -> OrchestrationCandidate | None: ...

    @abstractmethod
    def list_by_run(self, run_id: str) -> list[OrchestrationCandidate]: ...

    @abstractmethod
    def supersede(self, candidate_id: str, superseded_by_id: str) -> None: ...



class DeferredTransitionRepositoryInterface(ABC):
    @abstractmethod
    def save(self, transition: DeferredTransition) -> None: ...

    @abstractmethod
    def get_by_id(self, transition_id: str) -> DeferredTransition | None: ...

    @abstractmethod
    def get_pending_by_project(self, project_id: str) -> list[DeferredTransition]: ...

    @abstractmethod
    def list_pending(self) -> list[DeferredTransition]: ...

class DurableSagaRepositoryInterface(ABC):
    @abstractmethod
    def save(self, saga: DurableSaga) -> None: ...

    @abstractmethod
    def get_by_id(self, saga_id: str) -> DurableSaga | None: ...

    @abstractmethod
    def get_for_update(self, saga_id: str) -> DurableSaga | None: ...

    @abstractmethod
    def get_active_saga(
        self,
        project_id: str,
        work_item_key: str,
        saga_type: SagaType | str,
    ) -> DurableSaga | None: ...

    @abstractmethod
    def list_by_project(
        self,
        project_id: str,
        saga_type: SagaType | str | None = None,
        status: SagaStatus | str | None = None,
    ) -> list[DurableSaga]: ...

    @abstractmethod
    def list_active(self, saga_type: SagaType | str | None = None) -> list[DurableSaga]: ...

    @abstractmethod
    def update_phase(
        self,
        saga_id: str,
        current_phase: str,
        evidence_references: dict[str, Any] | None = None,
        last_observed_outcome: ExternalOutcome | str | None = None,
        claim_context: RecoveryClaimContext | None = None,
    ) -> DurableSaga: ...

    @abstractmethod
    def update_status(
        self,
        saga_id: str,
        status: SagaStatus | str,
        blocking_reason: str | None = None,
        last_observed_outcome: ExternalOutcome | str | None = None,
        claim_context: RecoveryClaimContext | None = None,
    ) -> DurableSaga: ...


class OrchestrationExternalActionRepositoryInterface(ABC):
    @abstractmethod
    def reserve(self, action: OrchestrationExternalAction) -> None: ...

    @abstractmethod
    def get_by_action_key(self, action_key: str) -> OrchestrationExternalAction | None: ...

    @abstractmethod
    def list_by_run(self, run_id: str) -> list[OrchestrationExternalAction]: ...

    @abstractmethod
    def list_by_saga(self, saga_id: str) -> list[OrchestrationExternalAction]: ...

    @abstractmethod
    def update_status(
        self,
        action_key: str,
        status: ExternalActionStatus,
        remote_identifier: str | None = None,
        result_payload: dict[str, Any] | None = None,
        error_message: str | None = None,
    ) -> OrchestrationExternalAction: ...

    @abstractmethod
    def reconcile_observe_before_repeat(
        self,
        action_key: str,
        observed_result: Any,
        original_mutation_retry_authorized: bool = False,
    ) -> OrchestrationExternalAction: ...


class PreviewSessionRepositoryInterface(ABC):
    @abstractmethod
    def save(self, session: PreviewSession) -> None: ...

    @abstractmethod
    def get_by_id(self, preview_id: str) -> PreviewSession | None: ...

    @abstractmethod
    def get_latest_for_run(self, run_id: str) -> PreviewSession | None: ...

    @abstractmethod
    def get_latest_for_candidate(
        self, project_id: str, change_name: str, head_sha: str
    ) -> PreviewSession | None: ...

    @abstractmethod
    def list_by_change(self, project_id: str, change_name: str) -> list[PreviewSession]: ...

    @abstractmethod
    def list_active(self) -> list[PreviewSession]: ...

    @abstractmethod
    def get_active_for_change(self, project_id: str, change_name: str) -> PreviewSession | None: ...


class ValidationRunRepositoryInterface(ABC):
    @abstractmethod
    def save(self, validation: ValidationRun) -> None: ...

    @abstractmethod
    def get_by_id(self, validation_id: str) -> ValidationRun | None: ...

    @abstractmethod
    def get_latest_for_candidate(
        self,
        project_id: str,
        change_name: str,
        head_sha: str,
        base_sha: str,
        image_digest: str,
    ) -> ValidationRun | None: ...

    @abstractmethod
    def list_by_change(self, project_id: str, change_name: str) -> list[ValidationRun]: ...

    @abstractmethod
    def list_by_run(self, run_id: str) -> list[ValidationRun]: ...


class OperatorActionRepositoryInterface(ABC):
    @abstractmethod
    def save(self, record: OperatorActionRecord) -> None: ...

    @abstractmethod
    def get_by_id(self, record_id: str) -> OperatorActionRecord | None: ...

    @abstractmethod
    def get_by_request_id(self, action_request_id: str) -> OperatorActionRecord | None: ...

    @abstractmethod
    def consume_single_use(
        self,
        action_request_id: str,
        *,
        run_id: str,
        action_type: Any,
        expected_parameters: dict[str, Any],
    ) -> OperatorActionRecord | None: ...

    @abstractmethod
    def list_by_run(self, run_id: str, limit: int = 50) -> list[OperatorActionRecord]: ...

    @abstractmethod
    def list_by_project(self, project_id: str, limit: int = 50) -> list[OperatorActionRecord]: ...


class IntegrityFindingRepositoryInterface(ABC):
    @abstractmethod
    def save(self, audit: IntegrityAudit) -> None: ...

    @abstractmethod
    def get_latest(self, project_id: str) -> IntegrityAudit | None: ...


class PersistenceUnitOfWork(ABC):
    """Transactional persistence boundary: atomically persists state changes and emitted events."""

    projects: ProjectRepositoryInterface
    changes: ChangeRepositoryInterface
    bindings: ProjectBindingRepositoryInterface
    events: EventRepositoryInterface
    metrics: MetricFactRepositoryInterface
    jobs: JobRepositoryInterface
    job_logs: JobLogRepositoryInterface
    check_results: CheckResultRepositoryInterface
    reviews: ReviewRepositoryInterface
    review_findings: ReviewFindingRepositoryInterface
    audits: AuditRepositoryInterface
    audit_findings: AuditFindingRepositoryInterface
    provider_health: ProviderHealthRepositoryInterface
    capacity_windows: CapacityWindowRepositoryInterface
    git_operations: GitOperationRepositoryInterface
    pricing_snapshots: OpenRouterPricingSnapshotRepositoryInterface
    budget_reservations: BudgetReservationRepositoryInterface
    budget_ledger: BudgetLedgerRepositoryInterface
    job_attempts: JobAttemptRepositoryInterface
    blocker_claims: BlockerClaimRepositoryInterface
    job_handoffs: JobHandoffRepositoryInterface
    candidate_manifests: CandidateManifestRepositoryInterface
    candidate_authorships: CandidateAuthorshipRepositoryInterface
    evidence_diagnostics: EvidenceDiagnosticRepositoryInterface
    orchestration_runs: OrchestrationRunRepositoryInterface
    orchestration_stage_events: OrchestrationStageEventRepositoryInterface
    orchestration_candidates: OrchestrationCandidateRepositoryInterface
    orchestration_external_actions: OrchestrationExternalActionRepositoryInterface
    preview_sessions: PreviewSessionRepositoryInterface
    validation_runs: ValidationRunRepositoryInterface
    operator_actions: OperatorActionRepositoryInterface
    provider_efficiency: ProviderEfficiencyMetricsRepositoryInterface
    authorized_operators: AuthorizedOperatorRepositoryInterface
    auth_sessions: AuthSessionRepositoryInterface
    auth_audit_events: AuthAuditEventRepositoryInterface
    integrity_findings: IntegrityFindingRepositoryInterface
    classification_snapshots: TaskClassificationSnapshotRepositoryInterface
    project_managed_repository_bindings: ProjectManagedRepositoryBindingRepositoryInterface
    orchestration_worktree_ownerships: OrchestrationWorktreeOwnershipRepositoryInterface
    intake_workspace_ownerships: IntakeWorkspaceOwnershipRepositoryInterface
    claims: RecoveryClaimRepositoryInterface
    recovery_decisions: RecoveryDecisionRepositoryInterface
    external_action_attempts: ExternalActionAttemptRepositoryInterface
    durable_sagas: DurableSagaRepositoryInterface
    deferred_transitions: DeferredTransitionRepositoryInterface
    push_subscriptions: PushSubscriptionRepositoryInterface
    notification_preferences: OperatorNotificationPreferenceRepositoryInterface
    operational_notices: OperationalNoticeRepositoryInterface

    @abstractmethod
    def commit(self) -> None: ...

    def flush(self) -> None:
        """Flush pending changes to the underlying storage without committing transaction."""
        pass

    @abstractmethod
    def rollback(self) -> None: ...

    def acquire_advisory_lock(self, key: int, lock_timeout: str = "2s") -> None:
        """Acquire a transaction-scoped PostgreSQL 64-bit advisory lock."""
        pass


class ProviderEfficiencyMetricsRepositoryInterface(ABC):
    @abstractmethod
    def save(self, metrics: ProviderEfficiencyMetrics) -> None: ...

    @abstractmethod
    def get_by_id(self, metrics_id: str) -> ProviderEfficiencyMetrics | None: ...

    @abstractmethod
    def get_by_run_id(self, run_id: str) -> ProviderEfficiencyMetrics | None: ...

    @abstractmethod
    def get_by_project_and_change(
        self, project_id: str, change_name: str
    ) -> ProviderEfficiencyMetrics | None: ...

    @abstractmethod
    def list_by_project(
        self, project_id: str, limit: int | None = None
    ) -> list[ProviderEfficiencyMetrics]: ...


class OpenSpecAdapterInterface(ABC):
    @abstractmethod
    def prepare_change(
        self,
        change_name: str,
        project_root: str,
        *,
        openspec_path: str = "openspec",
        schema_name: str | None = None,
    ) -> dict[str, Any]: ...

    @abstractmethod
    def discover_changes(self, project: Project, project_root: str) -> list[Change]: ...

    @abstractmethod
    def evaluate_artifacts(
        self, project: Project, change_name: str, project_root: str
    ) -> dict[str, Any]: ...


@runtime_checkable
class TicketSourceAdapter(Protocol):
    """Narrow remote-ticket contract, independent of Git and pull requests."""

    def list_issues(
        self, repository: str, state: str = "open", limit: int = 50
    ) -> ExternalActionResult[list[dict[str, Any]]]: ...

    def get_issue(
        self, repository: str, issue_number: int
    ) -> ExternalActionResult[dict[str, Any]]: ...

    def list_issue_comments(
        self, repository: str, issue_number: int
    ) -> ExternalActionResult[list[dict[str, Any]]]: ...

    def update_issue_body(
        self,
        repository: str,
        issue_number: int,
        body: str,
        *,
        expected_body: str | None = None,
    ) -> ExternalActionResult[dict[str, Any]]: ...

    def create_issue(
        self,
        repository: str,
        title: str,
        body: str,
        labels: list[str] | None = None,
        operation_key: str | None = None,
    ) -> ExternalActionResult[dict[str, Any]]: ...

    def comment_issue(
        self, repository: str, issue_number: int, body: str, operation_key: str
    ) -> ExternalActionResult[dict[str, Any]]: ...

    def close_issue(
        self, repository: str, issue_number: int, comment: str | None = None
    ) -> ExternalActionResult[bool]: ...


@runtime_checkable
class GitPullRequestAdapter(Protocol):
    """Narrow repository/branch/PR contract, independent of ticket lifecycle."""

    def verify_repository(self, repository: str) -> ExternalActionResult[bool]: ...

    def get_repository_default_branch(self, repository: str) -> ExternalActionResult[str]: ...

    def get_repository_branch_head(
        self, repository: str, branch: str
    ) -> ExternalActionResult[str]: ...

    def create_remote_branch(
        self, repository: str, branch: str, base_sha: str
    ) -> ExternalActionResult[str]: ...

    def get_remote_branch_head(
        self, repository: str, branch: str, remote: str = "origin"
    ) -> ExternalActionResult[str]: ...

    def push_branch(
        self, worktree_path: str, remote: str, branch: str, candidate_sha: str
    ) -> ExternalActionResult[str]: ...

    def get_pull_request(
        self, repository: str, branch: str, base: str = "main"
    ) -> ExternalActionResult[dict[str, Any]]: ...

    def create_pull_request(
        self,
        repository: str,
        branch: str,
        base: str,
        title: str,
        body: str,
        head_sha: str,
    ) -> ExternalActionResult[dict[str, Any]]: ...

    def get_pull_request_details(
        self, repository: str, pr_number: int
    ) -> ExternalActionResult[dict[str, Any]]: ...

    def get_check_run_status(
        self, repository: str, head_sha: str, check_name: str
    ) -> ExternalActionResult[dict[str, Any]]: ...


class GitHubAdapterInterface(ABC):
    def get_repository_default_branch(self, repository: str) -> ExternalActionResult[str]:
        return ExternalActionResult[str](
            outcome=ExternalOutcome.UNKNOWN,
            source_adapter="interface",
            reason_code=ExternalReasonCode.UNSUPPORTED,
        )

    def create_remote_branch(
        self, repository: str, branch: str, base_sha: str
    ) -> ExternalActionResult[str]:
        return ExternalActionResult[str](
            outcome=ExternalOutcome.UNKNOWN,
            source_adapter="interface",
            reason_code=ExternalReasonCode.UNSUPPORTED,
        )

    def validate_issue_binding(
        self,
        expected_repository: str,
        issue_number: int,
        github_repository: str | None = None,
    ) -> ExternalActionResult[bool]:
        return ExternalActionResult[bool](
            outcome=ExternalOutcome.UNKNOWN,
            value=False,
            source_adapter="interface",
            reason_code=ExternalReasonCode.UNSUPPORTED,
        )

    def record_sync_failure(
        self,
        project_id: str,
        change_id: str | None,
        operation: str,
        error_message: str,
    ) -> Event:
        raise NotImplementedError

    def get_pull_request(
        self, repository: str, branch: str, base: str = "main"
    ) -> ExternalActionResult[dict[str, Any]]:
        return ExternalActionResult[dict[str, Any]](
            outcome=ExternalOutcome.UNKNOWN,
            value={},
            source_adapter="interface",
            reason_code=ExternalReasonCode.UNSUPPORTED,
        )

    def create_pull_request(
        self,
        repository: str,
        branch: str,
        base: str,
        title: str,
        body: str,
        head_sha: str,
    ) -> ExternalActionResult[dict[str, Any]]:
        return ExternalActionResult[dict[str, Any]](
            outcome=ExternalOutcome.UNKNOWN,
            value={},
            source_adapter="interface",
            reason_code=ExternalReasonCode.UNSUPPORTED,
        )

    def push_branch(
        self,
        worktree_path: str,
        remote: str,
        branch: str,
        candidate_sha: str,
    ) -> ExternalActionResult[str]:
        return ExternalActionResult[str](
            outcome=ExternalOutcome.UNKNOWN,
            value="",
            source_adapter="interface",
            reason_code=ExternalReasonCode.UNSUPPORTED,
        )

    def get_remote_branch_head(
        self, repository: str, branch: str, remote: str = "origin"
    ) -> ExternalActionResult[str]:
        return ExternalActionResult[str](
            outcome=ExternalOutcome.UNKNOWN,
            value="",
            source_adapter="interface",
            reason_code=ExternalReasonCode.UNSUPPORTED,
        )

    def verify_repository(self, repository: str) -> ExternalActionResult[bool]:
        return ExternalActionResult[bool](
            outcome=ExternalOutcome.UNKNOWN,
            value=False,
            source_adapter="interface",
            reason_code=ExternalReasonCode.UNSUPPORTED,
        )

    def list_issues(
        self, repository: str, state: str = "open", limit: int = 50
    ) -> ExternalActionResult[list[dict[str, Any]]]:
        return ExternalActionResult[list[dict[str, Any]]](
            outcome=ExternalOutcome.UNKNOWN,
            value=[],
            source_adapter="interface",
            reason_code=ExternalReasonCode.UNSUPPORTED,
        )

    def create_issue(
        self,
        repository: str,
        title: str,
        body: str,
        labels: list[str] | None = None,
        operation_key: str | None = None,
    ) -> ExternalActionResult[dict[str, Any]]:
        return ExternalActionResult[dict[str, Any]](
            outcome=ExternalOutcome.UNKNOWN,
            value={},
            source_adapter="interface",
            reason_code=ExternalReasonCode.UNSUPPORTED,
        )

    def get_pull_request_details(
        self, repository: str, pr_number: int
    ) -> ExternalActionResult[dict[str, Any]]:
        return ExternalActionResult[dict[str, Any]](
            outcome=ExternalOutcome.UNKNOWN,
            value={},
            source_adapter="interface",
            reason_code=ExternalReasonCode.UNSUPPORTED,
        )

    def get_check_run_status(
        self, repository: str, head_sha: str, check_name: str
    ) -> ExternalActionResult[dict[str, Any]]:
        return ExternalActionResult[dict[str, Any]](
            outcome=ExternalOutcome.UNKNOWN,
            value={},
            source_adapter="interface",
            reason_code=ExternalReasonCode.UNSUPPORTED,
        )

    def merge_pull_request(
        self,
        repository: str,
        pr_number: int,
        candidate_sha: str | None = None,
        commit_title: str | None = None,
        commit_message: str | None = None,
        merge_method: str = "merge",
    ) -> ExternalActionResult[dict[str, Any]]:
        return ExternalActionResult[dict[str, Any]](
            outcome=ExternalOutcome.UNKNOWN,
            value={},
            source_adapter="interface",
            reason_code=ExternalReasonCode.UNSUPPORTED,
        )

    def get_issue(self, repository: str, issue_number: int) -> ExternalActionResult[dict[str, Any]]:
        return ExternalActionResult[dict[str, Any]](
            outcome=ExternalOutcome.UNKNOWN,
            value={},
            source_adapter="interface",
            reason_code=ExternalReasonCode.UNSUPPORTED,
        )

    def close_issue(
        self, repository: str, issue_number: int, comment: str | None = None
    ) -> ExternalActionResult[bool]:
        return ExternalActionResult[bool](
            outcome=ExternalOutcome.UNKNOWN,
            value=False,
            source_adapter="interface",
            reason_code=ExternalReasonCode.UNSUPPORTED,
        )

    def delete_remote_branch(
        self, repository: str, branch: str, remote: str = "origin"
    ) -> ExternalActionResult[bool]:
        return ExternalActionResult[bool](
            outcome=ExternalOutcome.UNKNOWN,
            value=False,
            source_adapter="interface",
            reason_code=ExternalReasonCode.UNSUPPORTED,
        )



    def update_issue_state(
        self,
        repository: str,
        issue_number: int,
        *,
        state: str | None = None,
        labels: list[str] | None = None,
        title: str | None = None,
        body: str | None = None,
        expected_version: str | None = None,
        idempotency_key: str | None = None,
    ) -> ExternalActionResult[dict[str, Any]]:
        return ExternalActionResult[dict[str, Any]](
            outcome=ExternalOutcome.UNKNOWN,
            value={},
            source_adapter="interface",
            reason_code=ExternalReasonCode.UNSUPPORTED,
        )

class AuthorizedOperatorRepositoryInterface(ABC):
    @abstractmethod
    def save(self, operator: AuthorizedOperator) -> None: ...

    @abstractmethod
    def get_by_id(self, operator_id: str) -> AuthorizedOperator | None: ...

    @abstractmethod
    def get_by_email(self, email: str) -> AuthorizedOperator | None: ...

    @abstractmethod
    def get_by_google_sub(self, google_sub: str) -> AuthorizedOperator | None: ...

    @abstractmethod
    def list_all(self) -> list[AuthorizedOperator]: ...

    @abstractmethod
    def delete(self, operator_id: str) -> None: ...


class AuthSessionRepositoryInterface(ABC):
    @abstractmethod
    def save(self, session: AuthSession) -> None: ...

    @abstractmethod
    def get_by_id(self, session_id: str) -> AuthSession | None: ...

    @abstractmethod
    def get_by_token_hash(self, token_hash: str) -> AuthSession | None: ...

    @abstractmethod
    def list_by_operator_email(self, email: str) -> list[AuthSession]: ...

    @abstractmethod
    def revoke(self, session_id: str) -> None: ...

    @abstractmethod
    def revoke_all_for_operator(self, email: str) -> None: ...

    @abstractmethod
    def cleanup_expired(self) -> int: ...


class AuthAuditEventRepositoryInterface(ABC):
    @abstractmethod
    def save(self, event: AuthAuditEvent) -> None: ...

    @abstractmethod
    def list_events(
        self, operator_email: str | None = None, limit: int = 100
    ) -> list[AuthAuditEvent]: ...


class TaskClassificationSnapshotRepositoryInterface(ABC):
    @abstractmethod
    def save(self, snapshot: TaskClassificationSnapshot) -> None: ...

    @abstractmethod
    def get_by_id(self, snapshot_id: str) -> TaskClassificationSnapshot | None: ...

    @abstractmethod
    def find_by_change(
        self, change_id: str, stage: str | None = None
    ) -> list[TaskClassificationSnapshot]: ...

    @abstractmethod
    def find_by_job(
        self, job_id: str, stage: str | None = None
    ) -> list[TaskClassificationSnapshot]: ...

    @abstractmethod
    def find_latest_by_change(self, change_id: str) -> TaskClassificationSnapshot | None: ...

    @abstractmethod
    def find_latest_by_job(self, job_id: str) -> TaskClassificationSnapshot | None: ...


class RecoveryClaimRepositoryInterface(ABC):
    @abstractmethod
    def acquire_or_reacquire(
        self, claim_key: str, owner_instance_id: str, lease_seconds: int = 60, force: bool = False
    ) -> RecoveryClaim | None: ...

    @abstractmethod
    def renew_heartbeat(
        self, claim_key: str, owner_instance_id: str, fence_token: int, lease_seconds: int = 60
    ) -> bool: ...

    @abstractmethod
    def release(self, claim_key: str, owner_instance_id: str, fence_token: int) -> bool: ...

    def release_claim(
        self,
        claim_key_or_context: str | Any,
        owner_instance_id: str | None = None,
        fence_token: int | None = None,
    ) -> bool:
        """Strictly idempotent release of an operational recovery claim."""
        if hasattr(claim_key_or_context, "claim_key"):
            return self.release(
                claim_key=claim_key_or_context.claim_key,
                owner_instance_id=claim_key_or_context.owner_instance_id,
                fence_token=claim_key_or_context.fence_token,
            )
        return self.release(
            claim_key=str(claim_key_or_context),
            owner_instance_id=owner_instance_id or "",
            fence_token=fence_token or 0,
        )

    @abstractmethod
    def get_by_key(self, claim_key: str) -> RecoveryClaim | None: ...

    @abstractmethod
    def validate_cas(
        self,
        claim_key: str,
        owner_instance_id: str,
        fence_token: int,
        for_update: bool = False,
    ) -> bool: ...

    @abstractmethod
    def commit_fenced_dispatch_intent(
        self,
        claim_key: str,
        owner_instance_id: str,
        fence_token: int,
        action_key: str,
        attempt_number: int = 1,
        authorization: DispatchAuthorization | None = None,
    ) -> ExternalActionAttempt: ...


class RecoveryDecisionRepositoryInterface(ABC):
    @abstractmethod
    def create_decision(self, decision: RecoveryDecision) -> RecoveryDecision: ...

    @abstractmethod
    def get_by_id(self, decision_id: str) -> RecoveryDecision | None: ...

    @abstractmethod
    def get_by_cycle_and_claim(self, cycle_id: str, claim_key: str) -> RecoveryDecision | None: ...

    @abstractmethod
    def list_by_cycle(self, cycle_id: str) -> list[RecoveryDecision]: ...

    @abstractmethod
    def list_by_claim_key(self, claim_key: str) -> list[RecoveryDecision]: ...

    @abstractmethod
    def update_decision(
        self, decision: RecoveryDecision, claim_context: RecoveryClaimContext | None = None
    ) -> RecoveryDecision: ...


class ExternalActionAttemptRepositoryInterface(ABC):
    @abstractmethod
    def create_attempt(self, attempt: ExternalActionAttempt) -> ExternalActionAttempt: ...

    @abstractmethod
    def get_by_dispatch_intent_key(
        self, dispatch_intent_key: str
    ) -> ExternalActionAttempt | None: ...

    @abstractmethod
    def list_by_action_key(self, action_key: str) -> list[ExternalActionAttempt]: ...

    @abstractmethod
    def update_status(
        self,
        attempt_id: str,
        status: str,
        result_payload: dict[str, Any] | None = None,
        error_message: str | None = None,
    ) -> ExternalActionAttempt: ...


class PushSubscriptionRepositoryInterface(ABC):
    @abstractmethod
    def get_by_endpoint(self, endpoint: str) -> Any | None: ...

    @abstractmethod
    def list_by_operator(self, operator_id: str, active_only: bool = True) -> list[Any]: ...

    @abstractmethod
    def save(
        self,
        operator_id: str,
        endpoint: str,
        p256dh: str,
        auth: str,
        device_label: str | None = None,
        categories: dict[str, bool] | None = None,
    ) -> Any: ...

    @abstractmethod
    def deactivate(self, endpoint: str, error: str | None = None) -> bool: ...


class OperatorNotificationPreferenceRepositoryInterface(ABC):
    @abstractmethod
    def get_for_operator(self, operator_id: str) -> Any | None: ...

    @abstractmethod
    def upsert(
        self,
        operator_id: str,
        *,
        external_delivery_enabled: bool,
        human_required: bool,
        terminal_outcomes: bool,
        stage_transitions: bool,
    ) -> Any: ...


class OperationalNoticeRepositoryInterface(ABC):
    @abstractmethod
    def list_recent(self, limit: int = 50) -> list[Any]: ...

    @abstractmethod
    def count_unread(self) -> int: ...

    @abstractmethod
    def get_by_dedupe_key(self, dedupe_key: str) -> Any | None: ...

    @abstractmethod
    def create_idempotent(
        self,
        *,
        dedupe_key: str,
        notice_type: str,
        project_id: str,
        title: str,
        message: str,
        status: str,
        issue_number: int | None = None,
        run_id: str | None = None,
        failure_url: str | None = None,
        candidate_version: str | None = None,
        published_version: str | None = None,
    ) -> tuple[Any, bool]: ...

    @abstractmethod
    def mark_read(self, notice_id: str) -> Any | None: ...

    @abstractmethod
    def mark_all_read(self) -> int: ...
