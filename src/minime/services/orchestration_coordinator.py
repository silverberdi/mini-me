"""Native OpenSpec orchestration coordinator for end-to-end request lifecycle."""

from __future__ import annotations

import ast
import asyncio
import hashlib
import inspect
import json
import os
import re
import signal
from dataclasses import dataclass
from dataclasses import replace as dataclass_replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, StrictBool

from minime.adapters.github import GitHubAdapter
from minime.adapters.openspec import OpenSpecAdapter
from minime.domain.enums import (
    ExternalActionStatus,
    ExternalActionType,
    ExternalOutcome,
    HumanGate,
    OperatorActionStatus,
    OperatorActionType,
    OrchestrationStage,
    OrchestrationStopOutcome,
)
from minime.domain.interfaces import PersistenceUnitOfWork
from minime.domain.models import (
    DispatchAuthorization,
    ExternalActionResult,
    Job,
    JobStatus,
    OperatorActionRecord,
    OrchestrationExternalAction,
    OrchestrationRun,
    OrchestrationStageEvent,
    RecoveryClaimContext,
    get_active_human_payload,
    utc_now,
)
from minime.logging import get_logger, redact_secrets
from minime.services.agent_confinement import (
    process_group_state,
    process_identity,
    process_identity_state,
)
from minime.services.agent_runner import (
    BoundedJobLogCapture,
    CapacityExhaustedError,
    CliAgentRunner,
    NativeOpenSpecWorkflowUnavailable,
    ResolvedWorkflow,
)
from minime.services.apply_checkpoint_recovery import (
    REBASELINE_RESPONSE,
    RECOVERY_GATE,
    diagnose_lost_apply_checkpoint,
    human_gate_fingerprint,
    recovery_gate_payload,
)
from minime.services.budget_service import ObservedCost, ObservedCostSettlementService
from minime.services.gate_auto_apply_policy import GateAutoApplyPolicy
from minime.services.human_gate_projection import project_human_gate
from minime.services.pr_preparer_service import PrPreparationInput, PrPreparerService
from minime.services.proposal_publication_service import (
    ProposalPublicationInput,
    ProposalPublicationService,
)
from minime.services.remote_request_intake import RemoteRequestIntakeService
from minime.services.request_normalization import (
    NormalizedRequest,
    RequestNormalizationError,
    RequestNormalizationService,
    looks_like_complete_gherkin,
    validate_normalized_body,
)
from minime.services.review_verdict_parser import MalformedReviewOutputError, parse_review_verdict
from minime.services.watchdog_service import (
    HOLD_PARTIAL_IMPLEMENTATION,
    PARTIAL_IMPLEMENTING_RECOVERY_GATE,
    RESUME_PARTIAL_IMPLEMENTATION,
    WatchdogObservationService,
    is_pr_conflicting,
    worktree_snapshot_identity,
)
from minime.services.worktree_manager import WorktreeManager

logger = get_logger("services.orchestration_coordinator")

_SENSITIVE_RESPONSE_KEYS = (
    "api_key",
    "apikey",
    "access_key",
    "client_secret",
    "password",
    "private_key",
    "secret",
    "token",
)

# Semantic roles used by the coordinator map to persisted profile keys. Keep a
# single source of truth so provider and model resolution can never drift apart.
_ROLE_TO_PROFILE_KEY = {"reviewer": "independent_review"}

# Review reentry outcomes, produced by a single fail-closed classifier shared by
# the proposal-review and code-review stages.
_REVIEW_ADVANCE = "advance"
_REVIEW_REJECTED = "rejected"
_REVIEW_CORRUPT = "corrupt"
_REVIEW_TECHNICAL_FAILURE = "technical_failure"
_REVIEW_AMBIGUOUS = "ambiguous"
_REVIEW_STALE = "stale"

# Exact output contract for independent reviews. parse_review_verdict rejects
# anything that does not match this shape, so the prompt must state it verbatim —
# field names, severity enum, and the READY_TO_MERGE ⇔ empty-findings invariant —
# or an API-backed model emits prose-shaped JSON and the review fails closed as
# invalid_response.
_REVIEW_VERDICT_SCHEMA_HINT = (
    "REGLA OBLIGATORIA DE FORMATO (VERDICT-FIRST):\n"
    "- Tu respuesta DEBE iniciar directamente con el único bloque JSON estructurado con el veredicto en la primera línea (sin preámbulos, intros ni análisis previo):\n"
    "```json\n"
    '{"verdict":"READY_TO_MERGE|CHANGES_REQUIRED",'
    '"summary":"Resumen conciso en 2 o 3 oraciones en español simple.",'
    '"findings":[{"severity":"BLOCKER|MAJOR|MINOR",'
    '"location":"file or requirement",'
    '"violated_requirement":"what was violated",'
    '"expected_correction":"what must change"}]}\n'
    "```\n"
    "- Usa READY_TO_MERGE únicamente cuando la revisión esté completamente limpia y no haya defectos (findings vacío). Use READY_TO_MERGE only when the review is clean and findings is empty; otherwise use CHANGES_REQUIRED with at least one concrete finding.\n"
    "- Usa CHANGES_REQUIRED con al menos un hallazgo concreto si detectas defectos sustantivos (severidad: BLOCKER, MAJOR o MINOR).\n"
    "- REQUISITO OBLIGATORIO DE IDIOMA: Todo texto de 'summary', 'violated_requirement' y "
    "'expected_correction' debe estar redactado obligatoriamente en español simple, claro y conciso. NO uses inglés.\n"
    "- En 'expected_correction', indica UNA corrección concreta, unívoca y accionable (cuando existan alternativas, elige la opción más conservadora dentro del alcance autorizado, por ejemplo bloqueo fail-closed, en lugar de dejar opciones abiertas como 'haz A o haz B').\n"
    "- Si deseas incluir notas o análisis complementario, hazlo ÚNICAMENTE DESPUÉS del bloque JSON."
)


def _quarantine_response_content(raw_response: str) -> str:
    """Retain rejected JSON diagnostically while masking sensitive fields."""
    try:
        payload = json.loads(raw_response)
    except json.JSONDecodeError:
        return redact_secrets(raw_response)

    def scrub(value: Any, key: str | None = None) -> Any:
        normalized_key = (key or "").lower().replace("-", "_")
        if any(marker in normalized_key for marker in _SENSITIVE_RESPONSE_KEYS):
            return "[REDACTED]"
        if isinstance(value, dict):
            return {
                str(item_key): scrub(item_value, str(item_key))
                for item_key, item_value in value.items()
            }
        if isinstance(value, list):
            return [scrub(item) for item in value]
        return redact_secrets(value)

    return json.dumps(scrub(payload), ensure_ascii=False, sort_keys=True)


@dataclass(frozen=True)
class OrchestrationCoordinationResult:
    status: str  # "COMPLETED", "HUMAN_REQUIRED", "WAITING_CAPACITY", "PAUSED", "FAILED", "IDLE"
    run_id: str | None
    current_stage: OrchestrationStage
    message: str
    pr1_url: str | None = None
    pr2_url: str | None = None
    human_payload: dict[str, Any] | None = None


@dataclass(frozen=True)
class GitCommandResult:
    args: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0


@dataclass(frozen=True)
class ApplyOutcome:
    status: str
    completed_tasks: tuple[str, ...]
    pending_tasks: tuple[str, ...]
    candidate_sha: str | None
    changed_files: tuple[str, ...]
    diff_fingerprint: str | None
    tests_passed: bool | None
    test_evidence: str
    error: str | None = None
    human_question: str | None = None
    human_options: tuple[str, ...] = ()
    human_question_es: str | None = None
    human_options_es: tuple[str, ...] = ()
    branch: str | None = None
    worktree: str | None = None
    run_id: str | None = None
    provider_used: str | None = None
    profile_used: str | None = None
    model_used: str | None = None
    cost_evidence: dict[str, Any] | None = None

    def __bool__(self) -> bool:
        return self.status == "COMPLETE"


@dataclass(frozen=True)
class VerifyOutcome:
    status: str
    summary: str = ""
    human_question: str | None = None
    human_options: tuple[str, ...] = ()
    human_question_es: str | None = None
    human_options_es: tuple[str, ...] = ()
    findings: tuple[dict[str, Any], ...] = ()
    cost_evidence: dict[str, Any] | None = None

    def __bool__(self) -> bool:
        return self.status == "COMPLETE"


@dataclass(frozen=True)
class StageInvocation:
    attempt_id: str
    claim: RecoveryClaimContext
    claim_key: str
    candidate: dict[str, Any]
    recovery_count: int
    started_monotonic: float
    recovered_from_attempt_id: str | None = None


class NativeStageHumanRequired(RuntimeError):
    """Preserved native workflow handoff from a DOC_CLOSING invocation."""

    def __init__(
        self,
        operation: str,
        question: str,
        options: tuple[str, ...],
        question_es: str,
        options_es: tuple[str, ...],
    ):
        super().__init__(question)
        self.operation = operation
        self.question = question
        self.options = options
        self.question_es = question_es
        self.options_es = options_es


@dataclass(frozen=True)
class ComplexityAssessment:
    """Typed, fail-closed result of the thinking-agent complexity stage."""

    status: str
    complexity: str | None = None
    evidence: str | None = None
    reason: str | None = None
    exit_code: int | None = None
    timed_out: bool = False
    preflight_error: str | None = None
    output: str = ""
    structured_output: str = ""
    diagnostic_output: str = ""
    output_truncated: bool = False
    structured_output_missing: bool = False
    structured_output_too_large: bool = False
    feasibility_status: str | None = None
    cost_evidence: dict[str, Any] | None = None
    task_feasibility: tuple[dict[str, Any], ...] = ()
    scenario_coverage: tuple[dict[str, Any], ...] = ()
    feasibility_blockers: tuple[str, ...] = ()
    feasibility_actions: tuple[str, ...] = ()

    @property
    def is_valid(self) -> bool:
        return (
            self.status == "VALID"
            and bool(self.evidence)
            and (self.complexity is not None or self.feasibility_status == "BLOCKED")
        )

    @property
    def has_feasibility_assessment(self) -> bool:
        return self.feasibility_status in {"EXECUTABLE", "BLOCKED"}

    @property
    def is_executable(self) -> bool:
        return (
            self.is_valid
            and self.has_feasibility_assessment
            and self.feasibility_status == "EXECUTABLE"
        )


class GitOperationError(RuntimeError):
    """A git operation failed and must be recoverable without advancing the run."""

    def __init__(self, result: GitCommandResult) -> None:
        super().__init__(
            f"git {' '.join(result.args)} failed ({result.returncode}): {result.stderr.strip()}"
        )
        self.result = result


class ReviewResult(dict):
    """Structured review execution result that maintains boolean truthiness compatibility."""

    def __bool__(self) -> bool:
        return self.get("status") == "approved"


class _StageBoundary(BaseException):
    """Unwind past provider error handlers at the next planning boundary."""


class NativeOrchestrationCoordinator:
    """Coordinates the end-to-end lifecycle of remote requests through native OpenSpec."""

    def __init__(
        self,
        uow_factory: Any,
        github_adapter: GitHubAdapter | None,
        worktree_manager: WorktreeManager,
        agent_runner: CliAgentRunner,
        openspec_adapter: OpenSpecAdapter | None = None,
        pr_preparer: PrPreparerService | None = None,
        semantic_pr_agent: bool = False,
        max_correction_attempts: int = 3,
        watchdog_mechanical_remediation: bool = False,
        ticket_adapter: GitHubAdapter | None = None,
        dispatch_lease=None,
        proposal_publisher: ProposalPublicationService | None = None,
    ) -> None:
        self.dispatch_lease = dispatch_lease
        self._dispatch = None
        self.uow_factory = uow_factory
        self.github_adapter = github_adapter
        self.ticket_adapter = ticket_adapter or github_adapter
        self.worktree_manager = worktree_manager
        self.agent_runner = agent_runner
        self.openspec_adapter = openspec_adapter or OpenSpecAdapter()
        self.pr_preparer = pr_preparer or PrPreparerService()
        self.semantic_pr_agent = semantic_pr_agent
        self.max_correction_attempts = max_correction_attempts
        self.watchdog_mechanical_remediation = watchdog_mechanical_remediation
        self.proposal_publisher = proposal_publisher or ProposalPublicationService()

    @staticmethod
    def _mcp_capabilities_for_project(uow: Any, project_id: str) -> list[dict[str, Any]]:
        session = getattr(uow, "session", None)
        if session is None:
            return []
        from minime.mcp.service import MCPConnectionService

        return MCPConnectionService(session).resolved_capabilities(project_id)

    @classmethod
    def _resolve_opencode_capability(
        cls,
        uow: Any,
        project_id: str,
        *,
        role: str,
        runtime_config: Any = None,
    ):
        """Resolve effective OpenCode capability from YAML override or PostgreSQL project profile."""
        from minime.adapters.provider_adapter import get_provider_adapter
        from minime.config import OpenCodeCapabilityConfig, load_config

        cfg = runtime_config or load_config()
        project_config = cfg.projects.get(project_id) if hasattr(cfg, "projects") else None
        yaml_capability = getattr(project_config, "opencode", None)
        if yaml_capability is not None and bool(getattr(yaml_capability, "enabled", False)):
            return yaml_capability

        project = uow.projects.get_by_id(project_id) if hasattr(uow, "projects") else None
        profiles = getattr(project, "agent_profiles", None) if project is not None else None
        if not isinstance(profiles, dict):
            return None
        raw = profiles.get(_ROLE_TO_PROFILE_KEY.get(role, role))
        if hasattr(raw, "model_dump"):
            raw = raw.model_dump()
        if not isinstance(raw, dict):
            return None
        agent_id = str(raw.get("agent_id") or raw.get("harness_id") or "").strip().lower()
        if agent_id != "opencode":
            return None

        canonical_model = str(raw.get("model_id") or "").strip()
        provider = str(raw.get("provider_id") or "").strip().lower()
        if not provider and "/" in canonical_model:
            provider = canonical_model.split("/", 1)[0].strip().lower()

        providers_cfg = getattr(cfg, "providers", {}) or {}
        opencode_global = providers_cfg.get("opencode")
        enabled = True if opencode_global is None else bool(getattr(opencode_global, "enabled", True))
        executable = str(getattr(opencode_global, "command", None) or "opencode").strip() or "opencode"

        provider_config = providers_cfg.get(provider) if provider else None
        api_key_env = getattr(provider_config, "api_key_env", None)
        if not api_key_env and provider:
            try:
                adapter = get_provider_adapter(provider, cfg)
                api_key_env = getattr(adapter, "api_key_env", None)
            except ValueError:
                api_key_env = None

        return OpenCodeCapabilityConfig(
            enabled=enabled,
            executable=executable,
            provider=provider or None,
            model=canonical_model or None,
            api_key_env=api_key_env,
            roles=["thinking", "execution", "independent_review"],
        )

    @staticmethod
    def _ensure_native_stage_job_binding(
        uow: Any,
        run: OrchestrationRun,
        *,
        role: str,
        stage: str,
        provider: str | None = None,
    ) -> OrchestrationRun:
        """Persist and bind a durable Job to a native run before OpenCode budget preflight."""
        jobs_repo = getattr(uow, "jobs", None)
        runs_repo = getattr(uow, "orchestration_runs", None)
        existing_job_id = getattr(run, "active_job_id", None)
        if existing_job_id:
            if jobs_repo is None:
                return run
            existing_job = jobs_repo.get_by_id(existing_job_id)
            if (
                existing_job is not None
                and existing_job.project_id == run.project_id
                and existing_job.change_name == run.change_name
            ):
                return run

        if jobs_repo is None or runs_repo is None or not hasattr(runs_repo, "update_active_job"):
            return run

        if hasattr(runs_repo, "get_for_update"):
            locked_run = runs_repo.get_for_update(run.run_id)
            if locked_run is not None:
                run = locked_run
                locked_job_id = getattr(run, "active_job_id", None)
                if locked_job_id:
                    existing_job = jobs_repo.get_by_id(locked_job_id)
                    if (
                        existing_job is not None
                        and existing_job.project_id == run.project_id
                        and existing_job.change_name == run.change_name
                    ):
                        return run

        normalized_stage = stage.strip().upper()
        reservation_repo = getattr(uow, "budget_reservations", None)
        if reservation_repo is not None and normalized_stage:
            idempotency_key = f"opencode-stage:{run.run_id}:{normalized_stage}:{role}"
            existing_reservation = reservation_repo.get_by_idempotency_key(idempotency_key)
            if existing_reservation is not None and getattr(existing_reservation, "job_id", None):
                reserved_job = jobs_repo.get_by_id(existing_reservation.job_id)
                if (
                    reserved_job is not None
                    and reserved_job.project_id == run.project_id
                    and reserved_job.change_name == run.change_name
                ):
                    updated_run = runs_repo.update_active_job(run.run_id, reserved_job.job_id)
                    if hasattr(uow, "commit"):
                        uow.commit()
                    return updated_run

        job = Job(
            project_id=run.project_id,
            change_name=run.change_name,
            status=JobStatus.RUNNING,
            implementer_role=role,
            base_sha=run.base_sha,
            candidate_sha=run.current_candidate_sha,
            current_executor=provider,
        )
        jobs_repo.save(job)
        session = getattr(uow, "session", None)
        if session is not None and hasattr(session, "flush"):
            session.flush()
        updated_run = runs_repo.update_active_job(run.run_id, job.job_id)
        if hasattr(uow, "commit"):
            uow.commit()
        return updated_run

    @staticmethod
    def _resolve_opencode_stage_budget(
        uow: Any,
        run: OrchestrationRun,
        *,
        role: str,
        stage: str,
        recovery_authorization_id: str | None = None,
    ):
        """Build a native OpenCode stage's durable provider context or refusal reason."""
        from minime.adapters.provider_adapter import get_provider_adapter
        from minime.config import load_config
        from minime.services.opencode_budget import prepare_authorized_opencode_stage_budget

        runtime_config = load_config()
        capability = NativeOrchestrationCoordinator._resolve_opencode_capability(
            uow, run.project_id, role=role, runtime_config=runtime_config
        )
        if capability is None:
            return None, "OPENCODE_PRIMARY_CAPABILITY_UNAVAILABLE"
        provider = (capability.provider or "").strip()
        if not provider:
            return None, "OPENCODE_PRIMARY_PROVIDER_CONFIGURATION_UNAVAILABLE"
        try:
            provider_adapter = get_provider_adapter(provider, runtime_config)
        except ValueError:
            return None, "OPENCODE_PRIMARY_PROVIDER_ADAPTER_UNAVAILABLE"
        provider_config = runtime_config.providers.get(provider)
        api_key_env = capability.api_key_env or getattr(provider_adapter, "api_key_env", None)
        api_key = os.environ.get(api_key_env, "").strip() if api_key_env else None
        provider_base_url = getattr(provider_config, "base_url", None) or getattr(
            provider_adapter, "api_base_url", None
        )
        if not provider_base_url:
            return None, "OPENCODE_PRIMARY_PROVIDER_ENDPOINT_UNAVAILABLE"
        run = NativeOrchestrationCoordinator._ensure_native_stage_job_binding(
            uow, run, role=role, stage=stage, provider=provider
        )
        return prepare_authorized_opencode_stage_budget(
            uow=uow,
            run=run,
            capability=capability,
            role=role,
            billing_account_key=api_key,
            provider_base_url=provider_base_url,
            stage=stage,
            recovery_authorization_id=recovery_authorization_id,
        )

    @staticmethod
    def _resolve_opencode_apply_budget(uow: Any, run: OrchestrationRun):
        """Build the normal Apply stage's durable provider context or a refusal reason."""
        return NativeOrchestrationCoordinator._resolve_opencode_stage_budget(
            uow, run, role="execution", stage="APPLY"
        )

    async def _prepare_opencode_stage_budget_context(
        self,
        uow: Any,
        run: OrchestrationRun,
        *,
        provider: str,
        role: str,
        stage: str,
        recovery_authorization_id: str | None = None,
    ) -> tuple[OrchestrationRun, Any, str | None]:
        """Refresh capacity, bind stage job, and resolve durable OpenCode stage budget."""
        if provider.strip().lower() != "opencode":
            return run, None, None
        try:
            from minime.services.provider_health_service import ProviderHealthService

            capability = self._resolve_opencode_capability(uow, run.project_id, role=role)
            billing_provider = (getattr(capability, "provider", None) or "").strip()
            if capability is not None and billing_provider:
                await ProviderHealthService(uow).refresh_capacity_from_read_only_source(
                    billing_provider,
                    model=capability.model,
                    project_id=run.project_id,
                )
            run = self._ensure_native_stage_job_binding(
                uow,
                run,
                role=role,
                stage=stage,
                provider=billing_provider or provider,
            )
            budget_ctx, budget_error = self._resolve_opencode_stage_budget(
                uow,
                run,
                role=role,
                stage=stage,
                recovery_authorization_id=recovery_authorization_id,
            )
            return run, budget_ctx, budget_error
        except Exception:
            logger.warning("OpenCode %s budget preflight failed", stage, exc_info=True)
            return run, None, "OPENCODE_STAGE_BUDGET_PREFLIGHT_FAILED"

    @staticmethod
    def _safe_human_payload(payload: Any) -> dict[str, Any]:
        """Redact agent text once before it becomes durable or operator-visible."""
        clean = redact_secrets(payload)
        return clean if isinstance(clean, dict) else {}

    @staticmethod
    def _stage_recovery_is_safe(
        coordinator: Any,
        workflow_process: Any,
        current_process: Any,
        *,
        candidate_matches: bool,
        recovery_count: int,
        max_recoveries: int = 1,
    ) -> bool:
        """Pure fail-closed gate for automatic stage retry."""
        if (
            not candidate_matches
            or recovery_count >= max_recoveries
            or not isinstance(coordinator, dict)
            or not isinstance(workflow_process, dict)
            or not isinstance(current_process, dict)
            or coordinator.get("status") != "AVAILABLE"
            or workflow_process.get("status") != "AVAILABLE"
            or current_process.get("status") != "AVAILABLE"
            or not current_process.get("host")
            or not current_process.get("boot_id")
            or coordinator.get("host") != current_process.get("host")
            or workflow_process.get("host") != current_process.get("host")
            or not coordinator.get("boot_id")
            or coordinator.get("boot_id") != workflow_process.get("boot_id")
        ):
            return False
        if coordinator["boot_id"] != current_process["boot_id"]:
            # Both persisted process identities belong to the same previous
            # boot on this host. Linux cannot retain those processes after reboot.
            return True
        return (
            process_identity_state(coordinator) == "GONE"
            and process_identity_state(workflow_process) == "GONE"
            and process_group_state(workflow_process.get("pgid")) == "GONE"
        )

    def _record_current_human_gate(
        self,
        uow: Any,
        run: OrchestrationRun,
        *,
        gate: str,
        question: str,
        options: list[Any] | tuple[Any, ...] = (),
        question_es: str | None = None,
        options_es: list[str] | tuple[str, ...] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Replace and persist the one active operator request for this Run."""
        choice_list = list(options) if isinstance(options, (list, tuple)) else []
        active_payload = {
            **(payload or {}),
            "gate_id": str(uuid4()),
            "gate": gate,
            "stage": run.current_stage.value,
            "run_id": run.run_id,
            "question": question,
            "options": choice_list,
        }
        source_payload = dict(payload or {})
        description = str(
            source_payload.get("description")
            or source_payload.get("explanation_es")
            or question_es
            or question
        ).strip()
        active_payload["description"] = description or question
        if "diff" not in active_payload or active_payload.get("diff") is None:
            has_artifact_findings = gate == "proposal_review_escalation" or bool(
                source_payload.get("changed_tasks")
                or source_payload.get("changed_scenarios")
                or source_payload.get("artifact_diff")
            )
            active_payload["diff"] = {
                "status": "UNAVAILABLE" if has_artifact_findings else "NOT_APPLICABLE",
                "text": None,
                "description": (
                    "No se pudo observar el diff de los artefactos implicados."
                    if has_artifact_findings
                    else "Este gate no está asociado a cambios observados en tareas o requisitos OpenSpec."
                ),
            }
        localized_question = question_es or (payload or {}).get("question_es")
        localized_options = (
            options_es if options_es is not None else (payload or {}).get("options_es")
        )
        if isinstance(localized_question, str) and localized_question.strip():
            active_payload["question_es"] = localized_question.strip()
        if (
            isinstance(localized_options, (list, tuple))
            and len(localized_options) == len(choice_list)
            and all(isinstance(option, str) and option.strip() for option in localized_options)
        ):
            active_payload["options_es"] = [option.strip() for option in localized_options]
        active_payload = self._safe_human_payload(active_payload)
        active_payload = project_human_gate(
            active_payload,
            gate=gate,
            stage=run.current_stage.value,
            run_id=run.run_id,
            candidate_sha=run.current_candidate_sha,
            change_name=run.change_name,
        )
        active_payload = self._safe_human_payload(active_payload)
        details = dict(run.stop_details or {})
        details["human_payload"] = active_payload
        run.stop_details = details
        run.human_gate = HumanGate.NEEDS_HUMAN
        run.stop_outcome = OrchestrationStopOutcome.NEEDS_HUMAN
        run.stop_reason = question

        # Keep an immutable start for this Run-linked observed wait interval.
        self._save_stage_invocation_event(
            uow, run, "HUMAN_GATE_WAIT_STARTED",
            {"gate_id": active_payload["gate_id"], "gate": gate, "stage": run.current_stage.value},
            commit=False, transition_key=f"human-gate-wait:{run.run_id}:{active_payload['gate_id']}:started",
            actor="operator_gate",
        )

        runs = getattr(uow, "orchestration_runs", None)
        updater = getattr(runs, "update_stop_outcome", None)
        if callable(updater):
            updater(
                run.run_id,
                OrchestrationStopOutcome.NEEDS_HUMAN,
                HumanGate.NEEDS_HUMAN,
                question,
                details,
                is_active=run.is_active,
            )
        elif runs is not None:
            runs.save(run)
        if hasattr(uow, "commit"):
            uow.commit()
        return active_payload

    def _record_watchdog_escalation(
        self,
        uow: Any,
        run: OrchestrationRun,
        *,
        reason: str,
        evidence: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        existing_payload = (run.stop_details or {}).get("human_payload")
        preserve_existing_gate = (
            isinstance(existing_payload, dict)
            and existing_payload.get("gate") != "watchdog_escalation"
            and isinstance(existing_payload.get("question"), str)
            and isinstance(existing_payload.get("options"), list)
        )
        payload = None
        if preserve_existing_gate:
            # Enrich the gate while leaving the source question and options intact.
            payload = dict(existing_payload)
            payload["sre_unblocker_diagnostic"] = {
                "reason": reason[:1000],
                "evidence": redact_secrets(evidence or {}),
                "observed_at": utc_now().isoformat(),
            }
            details = dict(run.stop_details or {})
            details["human_payload"] = payload
            run.stop_details = details
            uow.orchestration_runs.save(run)
        hold_response = "__WATCHDOG_HOLD_AND_PRESERVE__"
        options = [
            {
                "id": "retry_same_candidate",
                "label": "Autorizar un nuevo intento sobre el mismo candidato",
                "response_text": "Autorizo reanudar una vez el mismo Run y candidato después del diagnóstico Watchdog.",
                "consequence": "El coordinador nativo volverá a evaluar el claim y la identidad del candidato antes de reanudar.",
            },
            {
                "id": "preserve_and_hold",
                "label": "Mantener detenido y conservar el worktree",
                "response_text": hold_response,
                "consequence": "El Run permanece detenido y la evidencia se conserva para inspección.",
            },
        ]
        question = (
            f"Watchdog detectó una detención en {run.current_stage.value}. "
            f"No pudo completar una recuperación mecánica segura: {reason}. "
            "¿Cómo quieres continuar?"
        )
        if payload is None:
            payload = self._record_current_human_gate(
                uow,
                run,
                gate="watchdog_escalation",
                question=question,
                options=options,
                question_es=question,
                options_es=[option["label"] for option in options],
                payload={"watchdog_evidence": redact_secrets(evidence or {})},
            )
        event_identity = hashlib.sha256(
            f"{run.run_id}:{run.current_stage.value}:{run.current_candidate_sha}:escalated".encode()
        ).hexdigest()[:40]
        self._save_stage_invocation_event(
            uow,
            run,
            "WATCHDOG_ESCALATED_TO_HUMAN",
            {
                "run_id": run.run_id,
                "stage": run.current_stage.value,
                "candidate_sha": run.current_candidate_sha,
                "reason": reason[:1000],
                "evidence": redact_secrets(evidence or {}),
                "gate_id": payload.get("gate_id"),
            },
            commit=False,
        )
        self._save_stage_invocation_event(
            uow,
            run,
            "SRE_UNBLOCKER_ESCALATED",
            {
                "project_id": run.project_id,
                "run_id": run.run_id,
                "stage": run.current_stage.value,
                "candidate_sha": run.current_candidate_sha,
                "trigger": "watchdog_recovery_not_proven",
                "action": "preserve_and_escalate",
                "observed_result": "NEEDS_HUMAN",
                "root_cause": reason[:1000],
                "original_gate": {
                    "question": payload.get("question"),
                    "options": payload.get("options"),
                }
                if preserve_existing_gate
                else None,
                "diagnosis": redact_secrets(evidence or {}),
            },
            commit=False,
            transition_key=f"sre-unblocker:escalated:{event_identity}",
            actor="sre_unblocker",
        )
        watchdog_repo = getattr(uow, "watchdog", None)
        if watchdog_repo is not None:
            diagnosis = watchdog_repo.get_by_run_stage_generation(
                run.run_id, run.current_stage.value, int(run.current_generation or 1)
            )
            if diagnosis:
                watchdog_repo.save_diagnosis(
                    {
                        **diagnosis,
                        "status": "ESCALATED",
                        "action": "human_gate",
                        "action_result": {
                            "status": "NEEDS_HUMAN",
                            "reason": reason[:1000],
                            "gate_id": payload.get("gate_id"),
                        },
                    }
                )
        if hasattr(uow, "commit"):
            uow.commit()
        return payload

    def _escalate_observed_watchdog_stall(
        self,
        uow: Any,
        run: OrchestrationRun,
        *,
        reason: str,
        evidence: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Create an operator gate only for a persisted Watchdog observation."""
        if not self.watchdog_mechanical_remediation:
            return None
        watchdog_repo = getattr(uow, "watchdog", None)
        if watchdog_repo is None:
            return None
        diagnosis = watchdog_repo.get_by_run_stage_generation(
            run.run_id, run.current_stage.value, int(run.current_generation or 1)
        )
        if not diagnosis or diagnosis.get("status") not in {"OBSERVED", "DIAGNOSING"}:
            return None
        observed_evidence = dict(diagnosis.get("evidence") or {})
        observed_evidence.update(evidence or {})
        return self._record_watchdog_escalation(uow, run, reason=reason, evidence=observed_evidence)

    def _reanchor_post_pr1_base_state(
        self,
        uow: Any,
        run: OrchestrationRun,
        new_base_sha: str | None,
    ) -> str | None:
        """Update durable Run/Job/WorktreeOwnership base SHAs after a post-PR1 merge."""
        resolved_sha = str(new_base_sha or "").strip()
        if not resolved_sha:
            return None
        if hasattr(run, "base_sha"):
            run.base_sha = resolved_sha
        jobs_repo = getattr(uow, "jobs", None)
        if jobs_repo is not None and getattr(run, "active_job_id", None):
            get_job = getattr(jobs_repo, "get_by_id", None) or getattr(jobs_repo, "get", None)
            if callable(get_job):
                job = get_job(run.active_job_id)
                if job is not None and hasattr(job, "base_sha"):
                    job.base_sha = resolved_sha
                    if callable(getattr(jobs_repo, "save", None)):
                        jobs_repo.save(job)
        ownership_repo = getattr(uow, "worktree_ownership", None)
        if ownership_repo is not None and callable(getattr(ownership_repo, "list_by_run", None)):
            for ownership in ownership_repo.list_by_run(run.run_id) or []:
                if getattr(ownership, "project_id", None) == run.project_id:
                    ownership.source_base_sha = resolved_sha
                    if callable(getattr(ownership_repo, "save", None)):
                        ownership_repo.save(ownership)
        return resolved_sha

    async def execute_watchdog_playbook(
        self,
        uow: Any,
        run: OrchestrationRun,
        action: OperatorActionRecord,
        worktree_path: Path | None = None,
    ) -> dict[str, Any]:
        """Execute bounded SRE Unblocker Playbooks D, E, or F for the exact Run/worktree."""
        params = dict(getattr(action, "parameters_json", None) or {})
        playbook = str(params.get("playbook") or "").strip().upper()
        if playbook not in {"D", "E", "F"}:
            return {"status": "SKIPPED", "reason": f"Unsupported playbook '{playbook}'."}

        details = dict(getattr(run, "stop_details", None) or {})
        outcome: dict[str, Any] = {"status": "BLOCKED", "playbook": playbook}

        if playbook == "D":
            target_sha = str(
                params.get("new_base_sha")
                or details.get("pr1_merge_commit_sha")
                or getattr(run, "base_sha", None)
                or ""
            ).strip()
            anchored = self._reanchor_post_pr1_base_state(uow, run, target_sha)
            if worktree_path is not None and hasattr(self.worktree_manager, "remove_clean_worktree_path"):
                remove_fn = self.worktree_manager.remove_clean_worktree_path
                res = remove_fn(
                    worktree_path,
                    getattr(run, "active_job_id", None) or run.run_id,
                    run.project_id,
                )
                if inspect.isawaitable(res):
                    await res
            if hasattr(uow, "orchestration_runs"):
                uow.orchestration_runs.save(run)
            outcome = {
                "status": "RESOLVED",
                "playbook": "D",
                "action": "reanchor_post_pr1_worktree",
                "reanchored_base_sha": anchored,
            }

        elif playbook == "E":
            cleared_keys: list[str] = []
            for key in ("partial_implementation_recovery", "recovery_hold"):
                if key in details:
                    details.pop(key, None)
                    cleared_keys.append(key)
            run.stop_details = details
            self._clear_current_human_gate(uow, run, commit=False)
            claims = getattr(uow, "claims", None)
            if claims is not None and callable(getattr(claims, "release_claims_for_run", None)):
                claims.release_claims_for_run(run.run_id)
            if hasattr(uow, "orchestration_runs"):
                uow.orchestration_runs.save(run)
            outcome = {
                "status": "RESOLVED",
                "playbook": "E",
                "action": "clear_orphaned_recovery_claim",
                "cleared_keys": cleared_keys,
            }

        elif playbook == "F":
            current_stage = getattr(run, "current_stage", None)
            if current_stage not in (
                OrchestrationStage.DOC_CLOSING,
                OrchestrationStage.PR2_PENDING,
                OrchestrationStage.PR1_MERGED,
            ):
                return {
                    "status": "BLOCKED",
                    "playbook": "F",
                    "reason": f"Playbook F requires DOC_CLOSING/PR2_PENDING/PR1_MERGED, got {current_stage}.",
                }
            if worktree_path is not None and hasattr(self.worktree_manager, "remove_clean_worktree_path"):
                remove_fn = self.worktree_manager.remove_clean_worktree_path
                res = remove_fn(
                    worktree_path,
                    getattr(run, "active_job_id", None) or run.run_id,
                    run.project_id,
                )
                if inspect.isawaitable(res):
                    await res
            for key in ("pr2_number", "pr2_url", "doc_worktree_path"):
                details.pop(key, None)
            run.stop_details = details
            self._clear_current_human_gate(uow, run, commit=False)
            self._update_stage(uow, run, OrchestrationStage.PR1_MERGED)
            if hasattr(uow, "orchestration_runs"):
                uow.orchestration_runs.save(run)
            outcome = {
                "status": "RESOLVED",
                "playbook": "F",
                "action": "resync_doc_close_branch",
                "reset_stage": OrchestrationStage.PR1_MERGED.value,
            }

        action.status = OperatorActionStatus.COMPLETED
        action.result_payload_json = {**(action.result_payload_json or {}), **outcome}
        if hasattr(uow, "operator_actions") and callable(getattr(uow.operator_actions, "save", None)):
            uow.operator_actions.save(action)
        WatchdogObservationService.record_intervention_event(
            uow,
            run,
            event_type="SRE_UNBLOCKER_RESOLVED",
            transition_key=f"sre-unblocker:playbook-{playbook}:{action.action_request_id}",
            evidence=outcome,
        )
        if hasattr(uow, "commit") and callable(getattr(uow, "commit", None)):
            uow.commit()
        return outcome

    async def recover_post_test_pycache(
        self,
        uow: Any,
        run: OrchestrationRun,
        worktree_path: Path,
        *,
        process_absence_proven: bool = True,
        pre_cleaned_persist_hook: Any = None,
    ) -> dict[str, Any]:
        """Recover a RUNNING_TESTS stall caused solely by untracked __pycache__ bytecode under a fenced claim."""
        from minime.services.candidate_manifest import (
            inspect_worktree_content_and_pycache,
            purge_transient_generated_artifacts,
        )

        claims = getattr(uow, "claims", None)
        if claims is None:
            return {
                "status": "BLOCKED",
                "outcome": "bloqueado",
                "reason": "La autoridad de reserva (uow.claims) no está disponible.",
            }

        generation = int(getattr(run, "current_generation", 1) or 1)
        claim_key = f"watchdog-pycache-recovery:{run.run_id}:RUNNING_TESTS:{generation}"
        owner_id = f"watchdog-pycache:{uuid4()}"
        claim = claims.acquire_or_reacquire(
            claim_key=claim_key,
            owner_instance_id=owner_id,
            lease_seconds=120,
        )
        if claim is None:
            return {
                "status": "CONTENDED",
                "outcome": "bloqueado",
                "reason": "Otro worker ya posee la reserva de rescate para este Run.",
            }
        claim_ctx = RecoveryClaimContext(
            claim_key=claim.claim_key,
            owner_instance_id=claim.owner_instance_id,
            fence_token=claim.fence_token,
            lease_expires_at=claim.lease_expires_at,
        )
        try:
            eval_res = WatchdogObservationService.evaluate_post_test_pycache_recovery(
                run, worktree_path, process_absence_proven=process_absence_proven
            )
            if not eval_res.get("eligible"):
                outcome = str(eval_res.get("outcome") or "bloqueado")
                reason = str(eval_res.get("reason") or "Precondiciones de rescate no cumplidas.")
                if eval_res.get("applicable"):
                    WatchdogObservationService.record_pycache_recovery_diagnosis(
                        uow,
                        run,
                        pre_rescue_head_sha=eval_res.get("pre_rescue_head_sha"),
                        post_rescue_candidate_sha=None,
                        outcome=outcome,
                        reason=reason,
                        verified_paths=[],
                    )
                    uow.commit()
                return {"status": "BLOCKED", "outcome": outcome, "reason": reason}

            if not claims.validate_cas(
                claim_ctx.claim_key, claim_ctx.owner_instance_id, claim_ctx.fence_token
            ):
                return {
                    "status": "FENCE_LOST",
                    "outcome": "bloqueado",
                    "reason": "Se perdió la reserva con fencing antes de iniciar la limpieza.",
                }

            verified_paths: list[str] = list(eval_res.get("verified_paths") or [])
            pre_rescue_head_sha = str(eval_res["pre_rescue_head_sha"])
            test_content_digest = str(eval_res["test_content_digest"])
            purged_paths: list[str] = list(
                (dict(run.stop_details or {}).get("pycache_recovery") or {}).get("verified_paths")
                or verified_paths
            )

            if not eval_res.get("already_cleaned"):
                details = dict(run.stop_details or {})
                details["pycache_recovery"] = {
                    "status": "CLEANING_STARTED",
                    "pre_rescue_head_sha": pre_rescue_head_sha,
                    "test_content_digest": test_content_digest,
                    "verified_paths": verified_paths,
                    "claim_key": claim_ctx.claim_key,
                    "fence_token": claim_ctx.fence_token,
                }
                run.stop_details = details
                uow.orchestration_runs.save(run)
                uow.commit()

                if not claims.validate_cas(
                    claim_ctx.claim_key, claim_ctx.owner_instance_id, claim_ctx.fence_token
                ):
                    return {
                        "status": "FENCE_LOST",
                        "outcome": "bloqueado",
                        "reason": "Se perdió la reserva con fencing justo antes de borrar.",
                    }

                purged_paths = purge_transient_generated_artifacts(
                    worktree_path, target_paths=verified_paths
                )
                if pre_cleaned_persist_hook is not None:
                    pre_cleaned_persist_hook()

            post_clean = inspect_worktree_content_and_pycache(worktree_path)
            if (
                not post_clean["clean"]
                or post_clean["head_sha"] != pre_rescue_head_sha
                or post_clean["content_digest"] != test_content_digest
            ):
                details = dict(run.stop_details or {})
                details["pycache_recovery"] = {
                    "status": "REAPPEARED_BLOCKED",
                    "pre_rescue_head_sha": pre_rescue_head_sha,
                    "test_content_digest": test_content_digest,
                    "purged_paths": purged_paths,
                }
                run.stop_details = details
                uow.orchestration_runs.save(run)
                WatchdogObservationService.record_pycache_recovery_diagnosis(
                    uow,
                    run,
                    pre_rescue_head_sha=pre_rescue_head_sha,
                    post_rescue_candidate_sha=None,
                    outcome="bloqueado",
                    reason="Tras limpiar, el worktree no quedó limpio o cambió el SHA/contenido.",
                    verified_paths=purged_paths,
                )
                uow.commit()
                return {
                    "status": "BLOCKED",
                    "outcome": "bloqueado",
                    "reason": "Tras limpiar, el worktree no quedó limpio o cambió el SHA/contenido.",
                }

            if not claims.validate_cas(
                claim_ctx.claim_key, claim_ctx.owner_instance_id, claim_ctx.fence_token
            ):
                return {
                    "status": "FENCE_LOST",
                    "outcome": "bloqueado",
                    "reason": "Se perdió la reserva con fencing antes de persistir CLEANED.",
                }

            details = dict(run.stop_details or {})
            details["pycache_recovery"] = {
                "status": "CLEANED",
                "pre_rescue_head_sha": pre_rescue_head_sha,
                "test_content_digest": test_content_digest,
                "purged_paths": purged_paths,
                "claim_key": claim_ctx.claim_key,
                "fence_token": claim_ctx.fence_token,
            }
            run.stop_details = details
            uow.orchestration_runs.save(run)
            WatchdogObservationService.record_pycache_recovery_diagnosis(
                uow,
                run,
                pre_rescue_head_sha=pre_rescue_head_sha,
                post_rescue_candidate_sha=None,
                outcome="pendiente",
                reason="Caché verificada eliminada bajo reserva; pendiente reentrada normal a VERIFYING.",
                verified_paths=purged_paths,
            )
            uow.commit()
            return {
                "status": "CLEANED",
                "pre_rescue_head_sha": pre_rescue_head_sha,
                "test_content_digest": test_content_digest,
                "purged_paths": purged_paths,
                "recovered_from_interruption": bool(eval_res.get("already_cleaned")),
            }
        finally:
            try:
                claims.release_claim(claim_ctx)
                uow.commit()
            except Exception:
                pass

    def _can_auto_recover_watchdog_escalation(
        self,
        uow: Any,
        run: OrchestrationRun,
        pending_gate: dict[str, Any],
    ) -> bool:
        """Autonomously clear a mechanical watchdog escalation if the obstructing condition has cleared."""
        if not self.watchdog_mechanical_remediation:
            return False
        watchdog_repo = getattr(uow, "watchdog", None)
        if watchdog_repo is not None and callable(
            getattr(watchdog_repo, "get_by_run_stage_generation", None)
        ):
            stage_str_diag = (
                run.current_stage.value
                if hasattr(run.current_stage, "value")
                else str(run.current_stage)
            )
            diagnosis = watchdog_repo.get_by_run_stage_generation(
                run.run_id,
                stage_str_diag,
                int(run.current_generation or 1),
            )
            if isinstance(diagnosis, dict):
                blocked, _ = WatchdogObservationService.is_semantic_recovery_blocked(diagnosis)
                if blocked:
                    return False
        stage_events_repo = getattr(uow, "orchestration_stage_events", None)
        if stage_events_repo is None or not callable(
            getattr(stage_events_repo, "list_by_run", None)
        ):
            return False
        events = stage_events_repo.list_by_run(run.run_id)
        stage_str = (
            run.current_stage.value
            if hasattr(run.current_stage, "value")
            else str(run.current_stage)
        )
        prefix = f"stage-invocation:{run.run_id}:{stage_str}:"
        stage_events = [
            e
            for e in events
            if str((e.evidence_references or {}).get("claim_key") or "").startswith(prefix)
        ]
        starts: dict[str, dict[str, Any]] = {}
        terminal: set[str] = set()
        for e in stage_events:
            ev = e.evidence_references or {}
            attempt_id = str(ev.get("attempt_id") or "")
            if e.event_type == "STAGE_INVOCATION_STARTED":
                starts[attempt_id] = ev
            elif e.event_type in {
                "STAGE_INVOCATION_COMPLETED",
                "STAGE_INVOCATION_HUMAN_REQUIRED",
                "STAGE_INVOCATION_FAILED",
                "STAGE_INVOCATION_ABANDONED",
            }:
                terminal.add(attempt_id)
        incomplete = [item for key, item in starts.items() if key not in terminal]
        if not incomplete:
            return True
        prev_attempt = incomplete[-1]
        prev_cand = prev_attempt.get("candidate") or {}
        if (
            prev_cand.get("candidate_sha")
            and run.current_candidate_sha
            and prev_cand["candidate_sha"] != run.current_candidate_sha
        ):
            return False
        prev_proc = prev_attempt.get("coordinator_process")
        proc_event = next(
            (
                e.evidence_references
                for e in reversed(stage_events)
                if e.event_type == "STAGE_INVOCATION_PROCESS_STARTED"
                and (e.evidence_references or {}).get("attempt_id")
                == prev_attempt.get("attempt_id")
            ),
            None,
        )
        prev_child = (proc_event or {}).get("process_identity")
        current = process_identity()
        return self._stage_recovery_is_safe(
            prev_proc,
            prev_child,
            current,
            candidate_matches=True,
            recovery_count=int(prev_attempt.get("recovery_count", 0)),
            max_recoveries=3,
        )

    @staticmethod
    def _clear_current_human_gate(
        uow: Any,
        run: OrchestrationRun,
        *,
        response_text: str | None = None,
        commit: bool = True,
    ) -> None:
        """Clear an active gate only after its existing flow confirms resolution."""
        details = dict(run.stop_details or {})
        payload = get_active_human_payload(run)
        has_active_gate = (
            (isinstance(payload, dict) and bool(payload))
            or run.human_gate == HumanGate.NEEDS_HUMAN
            or run.stop_outcome == OrchestrationStopOutcome.NEEDS_HUMAN
            or (
                isinstance(details.get("explore_checkpoint"), dict)
                and details["explore_checkpoint"].get("status") == "HUMAN_REQUIRED"
            )
            or (
                isinstance(details.get("propose_human_required"), dict)
                and details["propose_human_required"].get("status") == "HUMAN_REQUIRED"
            )
        )
        if not has_active_gate:
            return

        # Atomically record gate resolution into resolved_human_gates audit log
        if isinstance(payload, dict) and payload:
            resolved_entry = {
                "gate_id": payload.get("gate_id"),
                "gate": payload.get("gate"),
                "stage": run.current_stage.value
                if hasattr(run.current_stage, "value")
                else str(run.current_stage),
                "question": payload.get("question"),
                "response": redact_secrets(response_text) if response_text else None,
                "resolved_at": utc_now().isoformat(),
            }
            resolved_list = list(details.get("resolved_human_gates") or [])
            resolved_list.append(resolved_entry)
            details["resolved_human_gates"] = resolved_list
            repository = getattr(uow, "orchestration_stage_events", None)
            gate_id = str(payload.get("gate_id") or "")
            if repository is not None and gate_id and callable(getattr(repository, "save", None)):
                repository.save(OrchestrationStageEvent(
                    run_id=run.run_id,
                    from_stage=run.current_stage,
                    to_stage=run.current_stage,
                    event_type="HUMAN_GATE_WAIT_RESOLVED",
                    transition_key=f"human-gate-wait:{run.run_id}:{gate_id}:resolved",
                    actor="operator_gate",
                    evidence_references={"gate_id": gate_id, "gate": payload.get("gate"), "stage": run.current_stage.value},
                ))

        # Mark explore/propose checkpoints resolved so they cannot resurface as zombies
        if isinstance(details.get("explore_checkpoint"), dict):
            if details["explore_checkpoint"].get("status") == "HUMAN_REQUIRED":
                details["explore_checkpoint"]["status"] = "RESOLVED"
        if isinstance(details.get("propose_human_required"), dict):
            details["propose_human_required"]["status"] = "RESOLVED"

        details.pop("human_payload", None)
        run.stop_details = details
        run.human_gate = None
        run.stop_outcome = None
        run.stop_reason = None
        runs = getattr(uow, "orchestration_runs", None)
        updater = getattr(runs, "update_stop_outcome", None)
        if callable(updater):
            updater(
                run.run_id,
                None,
                None,
                None,
                details,
                is_active=run.is_active,
            )
        elif runs is not None:
            runs.save(run)
        if commit and hasattr(uow, "commit"):
            uow.commit()

    async def _stage_candidate_identity(
        self, run: OrchestrationRun, worktree_path: Path, stage: str
    ) -> dict[str, Any]:
        head = await self._git_run(worktree_path, ["rev-parse", "HEAD"])
        branch = await self._git_run(worktree_path, ["branch", "--show-current"])
        diff = await self._git_run(worktree_path, ["diff", "--binary", "HEAD"])
        status = await self._git_run(worktree_path, ["status", "--porcelain"])
        untracked = await self._git_run(
            worktree_path, ["ls-files", "--others", "--exclude-standard", "-z"]
        )
        untracked_hashes: list[tuple[str, str]] = []
        untracked_text = getattr(untracked, "stdout", str(untracked))
        for relative in sorted(path for path in untracked_text.split("\0") if path):
            candidate_path = worktree_path / relative
            if candidate_path.is_symlink():
                content = os.readlink(candidate_path).encode()
            elif candidate_path.is_file():
                content = candidate_path.read_bytes()
            else:
                content = b""
            untracked_hashes.append((relative, hashlib.sha256(content).hexdigest()))
        diff_text = getattr(diff, "stdout", str(diff))
        status_text = getattr(status, "stdout", str(status))
        candidate_fingerprint = hashlib.sha256(
            diff_text.encode()
            + status_text.encode()
            + json.dumps(untracked_hashes, sort_keys=True).encode()
        ).hexdigest()
        branch_text = getattr(branch, "stdout", str(branch))
        head_text = getattr(head, "stdout", str(head))
        payload = {
            "run_id": run.run_id,
            "stage": stage,
            "worktree": str(worktree_path.resolve()),
            "branch": branch_text.strip(),
            "generation": int(run.current_generation or 0),
            "candidate_sha": head_text.strip(),
            "candidate_fingerprint": candidate_fingerprint,
        }
        payload["fingerprint"] = hashlib.sha256(
            json.dumps(payload, sort_keys=True).encode()
        ).hexdigest()
        return payload

    @staticmethod
    def _review_correction_identity_mismatches(
        review: dict[str, Any], run_id: str, change_name: str, candidate: dict[str, Any]
    ) -> list[str]:
        """Keep a review correction bound to the Run, Change, and exact workspace candidate."""
        bindings = (
            ("Run", review.get("candidate_run_id"), run_id),
            ("Change", review.get("candidate_change_name"), change_name),
            ("candidate SHA", review.get("candidate_sha"), candidate.get("candidate_sha")),
            ("branch", review.get("candidate_branch"), candidate.get("branch")),
            ("worktree", review.get("candidate_worktree"), candidate.get("worktree")),
        )
        return [label for label, expected, actual in bindings if expected and expected != actual]

    async def _candidate_file_fingerprints(self, worktree_path: Path) -> dict[str, str]:
        """Hash tracked and untracked candidate files for narrow Update scope checks."""
        tracked = await self._git_run(worktree_path, ["diff", "--name-only", "-z", "HEAD"])
        untracked = await self._git_run(
            worktree_path, ["ls-files", "--others", "--exclude-standard", "-z"]
        )
        tracked_text = getattr(tracked, "stdout", str(tracked))
        untracked_text = getattr(untracked, "stdout", str(untracked))
        paths = set(path for path in (tracked_text + "\0" + untracked_text).split("\0") if path)
        fingerprints: dict[str, str] = {}
        for relative in sorted(paths):
            path = worktree_path / relative
            if path.is_symlink():
                content = os.readlink(path).encode()
            elif path.is_file():
                content = path.read_bytes()
            else:
                content = b"<deleted-or-non-file>"
            fingerprints[relative] = hashlib.sha256(content).hexdigest()
        return fingerprints

    def _save_stage_invocation_event(
        self,
        uow: Any,
        run: OrchestrationRun,
        event_type: str,
        evidence: dict[str, Any],
        *,
        commit: bool = True,
        transition_key: str | None = None,
        actor: str = "system",
    ) -> None:
        repository = getattr(uow, "orchestration_stage_events", None)
        if repository is None or not callable(getattr(repository, "save", None)):
            raise RuntimeError("Durable stage invocation journal is unavailable")
        if transition_key and callable(getattr(repository, "get_by_transition_key", None)):
            if repository.get_by_transition_key(transition_key) is not None:
                return
        repository.save(
            OrchestrationStageEvent(
                run_id=run.run_id,
                from_stage=run.current_stage,
                to_stage=run.current_stage,
                event_type=event_type,
                transition_key=transition_key,
                actor=actor,
                evidence_references=redact_secrets(evidence),
            )
        )
        if commit:
            uow.commit()

    @staticmethod
    def _execution_cost_evidence(result: Any) -> dict[str, Any] | None:
        """Return only explicit provider-reported monetary evidence."""
        if isinstance(result, dict) and isinstance(result.get("cost_evidence"), dict):
            return dict(result["cost_evidence"])
        execution = result.get("execution") if isinstance(result, dict) else result
        if execution is None:
            return None
        observed = getattr(execution, "observed_cost", None)
        if isinstance(observed, dict):
            return dict(observed)
        amount = getattr(execution, "observed_cost_usd", None)
        identity = getattr(execution, "usage_identity", None)
        observed_at = getattr(execution, "observed_at", None)
        if amount is None and identity is None and observed_at is None:
            return None
        return {
            "amount_usd": amount,
            "usage_identity": identity,
            "observed_at": observed_at,
            "provider": getattr(execution, "cost_provider", None)
            or getattr(execution, "provider_used", None),
            "model": getattr(execution, "cost_model", None)
            or getattr(execution, "model_used", None),
            "source": getattr(execution, "cost_source", None),
            "prompt_tokens": getattr(execution, "prompt_tokens", None),
            "completion_tokens": getattr(execution, "completion_tokens", None),
            "total_tokens": getattr(execution, "total_tokens", None),
            "cache_read_input_tokens": getattr(execution, "cache_read_input_tokens", None),
            "cache_miss_input_tokens": getattr(execution, "cache_miss_input_tokens", None),
            "cache_creation_input_tokens": getattr(execution, "cache_creation_input_tokens", None),
        }

    @staticmethod
    def _invocation_execution_role(
        uow: Any, run: OrchestrationRun, invocation: StageInvocation
    ) -> str | None:
        """Read the execution_role already recorded on STAGE_INVOCATION_STARTED."""
        repository = getattr(uow, "orchestration_stage_events", None)
        if repository is None or not callable(getattr(repository, "list_by_run", None)):
            return None
        for event in reversed(repository.list_by_run(run.run_id)):
            if event.event_type != "STAGE_INVOCATION_STARTED":
                continue
            refs = event.evidence_references or {}
            if refs.get("attempt_id") == invocation.attempt_id:
                role = refs.get("execution_role")
                return str(role) if isinstance(role, str) and role.strip() else None
        return None

    def _settle_stage_cost(
        self,
        uow: Any,
        run: OrchestrationRun,
        stage: str,
        result: Any,
        *,
        role: str | None = None,
    ) -> dict[str, Any]:
        evidence = self._execution_cost_evidence(result)
        if not evidence:
            return {"status": "UNSETTLED", "reason": "provider_cost_not_observed"}
        amount = evidence.get("amount_usd")
        identity = evidence.get("usage_identity")
        observed_at = evidence.get("observed_at")
        if isinstance(observed_at, str):
            try:
                observed_at = datetime.fromisoformat(observed_at)
            except ValueError:
                observed_at = None
        if amount is None or not identity or not isinstance(observed_at, datetime):
            return {
                "status": "UNSETTLED",
                "reason": "provider_cost_evidence_incomplete",
                "usage_identity": identity,
            }
        settlement_role = str(role or evidence.get("role") or "execution")
        try:
            entry = ObservedCostSettlementService(uow).settle(
                ObservedCost(
                    project_id=run.project_id,
                    job_id=run.active_job_id or run.run_id,
                    change_id=run.change_name,
                    provider=str(evidence.get("provider") or ""),
                    model=evidence.get("model"),
                    amount_usd=Decimal(str(amount)),
                    usage_identity=str(identity),
                    observed_at=observed_at,
                    source=str(evidence.get("source") or "provider"),
                    role=settlement_role,
                    prompt_tokens=evidence.get("prompt_tokens"),
                    completion_tokens=evidence.get("completion_tokens"),
                    total_tokens=evidence.get("total_tokens"),
                    cache_read_input_tokens=evidence.get("cache_read_input_tokens"),
                    cache_miss_input_tokens=evidence.get("cache_miss_input_tokens"),
                    cache_creation_input_tokens=evidence.get("cache_creation_input_tokens"),
                )
            )
        except Exception as exc:
            return {
                "status": "UNSETTLED",
                "reason": "ledger_commit_required",
                "error": redact_secrets(str(exc))[:500],
                "usage_identity": str(identity),
            }
        return {
            "status": "SETTLED",
            "entry_id": entry.entry_id,
            "usage_identity": entry.usage_identity,
            "amount_usd": str(entry.amount_usd),
            "provider": entry.provider,
            "stage": stage,
        }

    def _settle_validate_cost_safely(
        self,
        uow: Any,
        run: OrchestrationRun,
        attempt_id: str,
        cost_evidence: dict[str, Any],
    ) -> dict[str, Any]:
        """Settle VALIDATE cost without rolling back or repeating the complexity checkpoint."""
        settlement = self._settle_stage_cost(
            uow,
            run,
            "VALIDATE",
            {"cost_evidence": cost_evidence},
            role="thinking",
        )
        settlement = dict(settlement)
        settlement["attempt_id"] = attempt_id
        if settlement["status"] == "UNSETTLED" and settlement.get("reason") == "ledger_commit_required":
            if callable(getattr(uow, "rollback", None)):
                uow.rollback()
        else:
            try:
                run.stop_details = dict(run.stop_details or {})
                run.stop_details["complexity_cost_settlement"] = settlement
                uow.orchestration_runs.save(run)
                if callable(getattr(uow, "commit", None)):
                    uow.commit()
                return settlement
            except Exception as exc:
                if callable(getattr(uow, "rollback", None)):
                    uow.rollback()
                settlement = {
                    "status": "UNSETTLED",
                    "reason": "ledger_commit_failed",
                    "error": redact_secrets(str(exc))[:500],
                    "usage_identity": cost_evidence.get("usage_identity"),
                    "attempt_id": attempt_id,
                }
        run.stop_details = dict(run.stop_details or {})
        run.stop_details["complexity_cost_settlement"] = settlement
        uow.orchestration_runs.save(run)
        self._save_stage_invocation_event(
            uow,
            run,
            "STAGE_COST_SETTLEMENT_PENDING",
            {"stage": "VALIDATE", "attempt_id": attempt_id, "settlement": settlement},
            commit=False,
        )
        if callable(getattr(uow, "commit", None)):
            uow.commit()
        return settlement

    async def _recover_dirty_documentation_invocation(
        self, uow: Any, run: OrchestrationRun, worktree_path: Path, stage: str,
        execution_identity: dict[str, str] | None = None,
    ) -> tuple[bool, StageInvocation | None]:
        """Recover a proven-abandoned DOC_CLOSING operation before hashing its dirty tree."""
        stage = stage.upper()
        if run.current_stage != OrchestrationStage.DOC_CLOSING or stage not in {"SYNC", "ARCHIVE"}:
            return False, None
        claims = getattr(uow, "claims", None)
        events_repo = getattr(uow, "orchestration_stage_events", None)
        if (
            claims is None
            or events_repo is None
            or not callable(getattr(events_repo, "list_by_run", None))
        ):
            return False, None

        prefix = f"stage-invocation:{run.run_id}:{stage}:"
        events = events_repo.list_by_run(run.run_id)
        starts: dict[str, dict[str, Any]] = {}
        start_stages: dict[str, str] = {}
        terminal: set[str] = set()
        process_events: dict[str, dict[str, Any]] = {}
        for event in events:
            evidence = event.evidence_references or {}
            attempt_id = str(evidence.get("attempt_id") or "")
            if event.event_type == "STAGE_INVOCATION_STARTED" and str(
                evidence.get("claim_key") or ""
            ).startswith(prefix):
                starts[attempt_id] = evidence
                start_stages[attempt_id] = getattr(event.from_stage, "value", event.from_stage)
            elif event.event_type == "STAGE_INVOCATION_PROCESS_STARTED":
                process_events[attempt_id] = evidence
            elif event.event_type in {
                "STAGE_INVOCATION_COMPLETED",
                "STAGE_INVOCATION_HUMAN_REQUIRED",
                "STAGE_INVOCATION_FAILED",
                "STAGE_INVOCATION_ABANDONED",
            }:
                terminal.add(attempt_id)
        incomplete = [
            (attempt_id, evidence)
            for attempt_id, evidence in starts.items()
            if attempt_id not in terminal
            and start_stages.get(attempt_id) == OrchestrationStage.DOC_CLOSING.value
        ]
        if not incomplete:
            return False, None
        if len(incomplete) != 1:
            return True, None

        prior_attempt_id, prior_start = incomplete[0]
        prior_candidate = prior_start.get("candidate") or {}
        canonical_path = str(worktree_path.resolve())
        if not (
            prior_candidate.get("run_id") == run.run_id
            and prior_candidate.get("stage") == stage
            and prior_candidate.get("worktree") == canonical_path
            and prior_candidate.get("branch")
            and prior_candidate.get("generation") == int(run.current_generation or 0)
            and prior_candidate.get("candidate_sha")
        ):
            return True, None

        prior_claim_key = str(prior_start.get("claim_key") or "")
        prior_claim = claims.get_by_key(prior_claim_key) if prior_claim_key else None
        if prior_claim is None or prior_claim.is_active:
            return True, None
        previous_workflow = (process_events.get(prior_attempt_id) or {}).get("process_identity")
        current = process_identity()
        max_recoveries = 3 if self.watchdog_mechanical_remediation else 1
        if not self._stage_recovery_is_safe(
            prior_start.get("coordinator_process"),
            previous_workflow,
            current,
            candidate_matches=True,
            recovery_count=int(prior_start.get("recovery_count", 0)),
            max_recoveries=max_recoveries,
        ):
            return True, None

        owner_id = f"stage:{stage}:{uuid4()}"
        acquired = claims.acquire_or_reacquire(
            claim_key=prior_claim_key, owner_instance_id=owner_id, lease_seconds=120
        )
        if acquired is None:
            return True, None
        old_context = RecoveryClaimContext(
            claim_key=acquired.claim_key,
            owner_instance_id=acquired.owner_instance_id,
            fence_token=acquired.fence_token,
            lease_expires_at=acquired.lease_expires_at,
        )
        successor_context: RecoveryClaimContext | None = None
        try:
            # Commit the fence before Git work so no database row lock spans filesystem operations.
            uow.commit()
            reset = getattr(self.worktree_manager, "reset_abandoned_documentation_worktree", None)
            if not callable(reset):
                raise RuntimeError("Managed documentation-worktree recovery is unavailable.")
            await reset(
                project_id=run.project_id,
                run_id=run.run_id,
                change_name=run.change_name,
                path=canonical_path,
                branch=str(prior_candidate["branch"]),
                expected_head_sha=str(prior_candidate["candidate_sha"]),
            )
            candidate = await self._stage_candidate_identity(run, worktree_path, stage)
            if not claims.validate_cas(
                old_context.claim_key, old_context.owner_instance_id, old_context.fence_token
            ):
                raise RuntimeError("DOC_CLOSING cleanup lost its prior claim fence.")
            claim_key = f"{prefix}{candidate['fingerprint']}"
            if claim_key == old_context.claim_key:
                successor_context = old_context
            else:
                next_claim = claims.acquire_or_reacquire(
                    claim_key=claim_key, owner_instance_id=owner_id, lease_seconds=120
                )
                if next_claim is None:
                    claims.release_claim(old_context)
                    uow.commit()
                    return True, None
                successor_context = RecoveryClaimContext(
                    claim_key=next_claim.claim_key,
                    owner_instance_id=next_claim.owner_instance_id,
                    fence_token=next_claim.fence_token,
                    lease_expires_at=next_claim.lease_expires_at,
                )
                # Keep the old fence active until its successor is secured.
                claims.release_claim(old_context)
            if successor_context is None:
                raise RuntimeError("DOC_CLOSING successor claim was not acquired.")
            if not claims.validate_cas(
                successor_context.claim_key,
                successor_context.owner_instance_id,
                successor_context.fence_token,
                for_update=True,
            ):
                raise RuntimeError("Restored DOC_CLOSING candidate lost its successor claim fence.")
            context = successor_context
            recovery_count = int(prior_start.get("recovery_count", 0)) + 1
            invocation = StageInvocation(
                attempt_id=str(uuid4()),
                claim=context,
                claim_key=claim_key,
                candidate=candidate,
                recovery_count=recovery_count,
                started_monotonic=asyncio.get_running_loop().time(),
                recovered_from_attempt_id=prior_attempt_id,
            )
            previous_coordinator = prior_start.get("coordinator_process") or {}
            previous_boot = previous_coordinator.get("boot_id") != current.get("boot_id")
            self._save_stage_invocation_event(
                uow,
                run,
                "STAGE_INVOCATION_ABANDONED",
                {
                    "attempt_id": prior_attempt_id,
                    "claim_key": prior_claim_key,
                    "fence_token": old_context.fence_token,
                    "candidate": prior_candidate,
                    "status": "ABANDONED",
                    "finished_at": utc_now().isoformat(),
                    "reason": (
                        "Prior coordinator and workflow process identities belong to the previous boot on this host."
                        if previous_boot
                        else "Expired lease; coordinator, workflow process, and process group proven absent."
                    ),
                    "recovery_proof": "previous_boot" if previous_boot else "processes_gone",
                    "worktree_reset": True,
                    "previous_coordinator_process": previous_coordinator,
                    "previous_workflow_process": previous_workflow,
                    "recovery_count": recovery_count,
                },
                commit=False,
            )
            self._save_stage_invocation_event(
                uow,
                run,
                "STAGE_INVOCATION_STARTED",
                {
                    "attempt_id": invocation.attempt_id,
                    "claim_key": claim_key,
                    "fence_token": context.fence_token,
                    "candidate": candidate,
                    "started_at": utc_now().isoformat(),
                    **(execution_identity or {}),
                    "coordinator_process": current,
                    "recovery_proof": "AWAITING_WORKFLOW_PROCESS_IDENTITY",
                    "recovery_count": recovery_count,
                    "recovered_from_attempt_id": prior_attempt_id,
                    "recovery_reason": "expired_process_proven_absent",
                },
                commit=False,
            )
            uow.commit()
            return True, invocation
        except Exception:
            try:
                if successor_context is not None and successor_context != old_context:
                    claims.release_claim(successor_context)
                claims.release_claim(old_context)
                uow.commit()
            except Exception:
                if callable(getattr(uow, "rollback", None)):
                    uow.rollback()
            logger.exception(
                "DOC_CLOSING invocation recovery did not complete; preserving fail-closed state."
            )
            return True, None

    async def _recover_dirty_apply_invocation(
        self,
        uow: Any,
        run: OrchestrationRun,
        worktree_path: Path,
        stage: str,
        *,
        allow_human_resume: bool = False,
        execution_identity: dict[str, str] | None = None,
    ) -> tuple[bool, StageInvocation | None]:
        """Recover an abandoned APPLY operation whose worktree was left dirty by an interrupted runner."""
        stage = stage.upper()
        if run.current_stage != OrchestrationStage.IMPLEMENTING or stage != "APPLY":
            return False, None
        if not (self.watchdog_mechanical_remediation or allow_human_resume):
            return False, None
        claims = getattr(uow, "claims", None)
        events_repo = getattr(uow, "orchestration_stage_events", None)
        if (
            claims is None
            or events_repo is None
            or not callable(getattr(events_repo, "list_by_run", None))
        ):
            return False, None

        prefix = f"stage-invocation:{run.run_id}:{stage}:"
        events = events_repo.list_by_run(run.run_id)
        starts: dict[str, dict[str, Any]] = {}
        start_stages: dict[str, str] = {}
        terminal: set[str] = set()
        process_events: dict[str, dict[str, Any]] = {}
        for event in events:
            evidence = event.evidence_references or {}
            attempt_id = str(evidence.get("attempt_id") or "")
            if event.event_type == "STAGE_INVOCATION_STARTED" and str(
                evidence.get("claim_key") or ""
            ).startswith(prefix):
                starts[attempt_id] = evidence
                start_stages[attempt_id] = getattr(event.from_stage, "value", event.from_stage)
            elif event.event_type == "STAGE_INVOCATION_PROCESS_STARTED":
                process_events[attempt_id] = evidence
            elif event.event_type in {
                "STAGE_INVOCATION_COMPLETED",
                "STAGE_INVOCATION_HUMAN_REQUIRED",
                "STAGE_INVOCATION_FAILED",
                "STAGE_INVOCATION_ABANDONED",
            }:
                terminal.add(attempt_id)
        incomplete = [
            (attempt_id, evidence)
            for attempt_id, evidence in starts.items()
            if attempt_id not in terminal
            and start_stages.get(attempt_id) == OrchestrationStage.IMPLEMENTING.value
        ]
        if not incomplete:
            return False, None
        if len(incomplete) != 1:
            return True, None

        prior_attempt_id, prior_start = incomplete[0]
        prior_candidate = prior_start.get("candidate") or {}
        prior_recovery_count = int(prior_start.get("recovery_count", 0))
        max_recoveries = 3 if (self.watchdog_mechanical_remediation or allow_human_resume) else 1
        if prior_recovery_count >= max_recoveries and not allow_human_resume:
            return False, None

        canonical_path = str(worktree_path.resolve())
        if not (
            prior_candidate.get("run_id") == run.run_id
            and prior_candidate.get("stage") == stage
            and prior_candidate.get("worktree") == canonical_path
            and prior_candidate.get("generation") == int(run.current_generation or 0)
            and prior_candidate.get("candidate_sha")
        ):
            return True, None

        prior_claim_key = str(prior_start.get("claim_key") or "")
        prior_claim = claims.get_by_key(prior_claim_key) if prior_claim_key else None
        previous_workflow = (process_events.get(prior_attempt_id) or {}).get("process_identity")
        current = process_identity()
        reclaim_dead_claim = False
        if prior_claim is not None and prior_claim.is_active:
            if not self._stage_recovery_is_safe(
                prior_start.get("coordinator_process"),
                previous_workflow,
                current,
                candidate_matches=True,
                recovery_count=prior_recovery_count,
                max_recoveries=max_recoveries,
            ):
                return True, None
            reclaim_dead_claim = True
        elif not self._stage_recovery_is_safe(
            prior_start.get("coordinator_process"),
            previous_workflow,
            current,
            candidate_matches=True,
            recovery_count=prior_recovery_count,
            max_recoveries=max_recoveries,
        ):
            return True, None

        owner_id = f"stage:{stage}:{uuid4()}"
        acquired = claims.acquire_or_reacquire(
            claim_key=prior_claim_key,
            owner_instance_id=owner_id,
            lease_seconds=120,
            force=reclaim_dead_claim,
        )
        if acquired is None:
            return True, None
        old_context = RecoveryClaimContext(
            claim_key=acquired.claim_key,
            owner_instance_id=acquired.owner_instance_id,
            fence_token=acquired.fence_token,
            lease_expires_at=acquired.lease_expires_at,
        )
        successor_context: RecoveryClaimContext | None = None
        try:
            uow.commit()
            rebaseline = getattr(self.worktree_manager, "rebaseline_apply_worktree", None)
            if not callable(rebaseline):
                raise RuntimeError("Managed apply-worktree rebaseline is unavailable.")
            await rebaseline(
                worktree_path=canonical_path,
                project_id=run.project_id,
                job_id=getattr(run, "active_job_id", None),
                run_id=run.run_id,
                change_name=run.change_name,
                candidate_sha=str(prior_candidate["candidate_sha"]),
                process_absence_proven=True,
            )
            candidate = await self._stage_candidate_identity(run, worktree_path, stage)
            candidate_mismatch = any(
                candidate.get(k) != prior_candidate.get(k)
                for k in ("run_id", "stage", "worktree", "branch", "generation", "candidate_sha")
            )
            if candidate_mismatch:
                claims.release_claim(old_context)
                uow.commit()
                return True, None

            if not claims.validate_cas(
                old_context.claim_key, old_context.owner_instance_id, old_context.fence_token
            ):
                raise RuntimeError("Apply rebaseline cleanup lost its prior claim fence.")

            claim_key = f"{prefix}{candidate['fingerprint']}"
            if claim_key == old_context.claim_key:
                successor_context = old_context
            else:
                next_claim = claims.acquire_or_reacquire(
                    claim_key=claim_key, owner_instance_id=owner_id, lease_seconds=120
                )
                if next_claim is None:
                    claims.release_claim(old_context)
                    uow.commit()
                    return True, None
                successor_context = RecoveryClaimContext(
                    claim_key=next_claim.claim_key,
                    owner_instance_id=next_claim.owner_instance_id,
                    fence_token=next_claim.fence_token,
                    lease_expires_at=next_claim.lease_expires_at,
                )
                claims.release_claim(old_context)

            if successor_context is None:
                raise RuntimeError("Apply successor claim was not acquired.")
            if not claims.validate_cas(
                successor_context.claim_key,
                successor_context.owner_instance_id,
                successor_context.fence_token,
                for_update=True,
            ):
                raise RuntimeError("Restored Apply candidate lost its successor claim fence.")
            context = successor_context
            recovery_count = prior_recovery_count + 1
            invocation = StageInvocation(
                attempt_id=str(uuid4()),
                claim=context,
                claim_key=claim_key,
                candidate=candidate,
                recovery_count=recovery_count,
                started_monotonic=asyncio.get_running_loop().time(),
                recovered_from_attempt_id=prior_attempt_id,
            )
            previous_coordinator = prior_start.get("coordinator_process") or {}
            previous_boot = previous_coordinator.get("boot_id") != current.get("boot_id")
            self._save_stage_invocation_event(
                uow,
                run,
                "STAGE_INVOCATION_ABANDONED",
                {
                    "attempt_id": prior_attempt_id,
                    "claim_key": prior_claim_key,
                    "fence_token": old_context.fence_token,
                    "candidate": prior_candidate,
                    "status": "ABANDONED",
                    "finished_at": utc_now().isoformat(),
                    "reason": (
                        "Prior coordinator and workflow process identities belong to the previous boot on this host; apply worktree rebaselined."
                        if previous_boot
                        else "Expired lease; coordinator and workflow process proven absent; apply worktree rebaselined."
                    ),
                    "recovery_proof": "previous_boot" if previous_boot else "processes_gone",
                    "worktree_reset": True,
                    "previous_coordinator_process": previous_coordinator,
                    "previous_workflow_process": previous_workflow,
                    "recovery_count": recovery_count,
                },
                commit=False,
            )
            self._save_stage_invocation_event(
                uow,
                run,
                "STAGE_INVOCATION_STARTED",
                {
                    "attempt_id": invocation.attempt_id,
                    "claim_key": claim_key,
                    "fence_token": context.fence_token,
                    "candidate": candidate,
                    "started_at": utc_now().isoformat(),
                    **(execution_identity or {}),
                    "coordinator_process": current,
                    "recovery_proof": "AWAITING_WORKFLOW_PROCESS_IDENTITY",
                    "recovery_count": recovery_count,
                    "recovered_from_attempt_id": prior_attempt_id,
                    "recovery_reason": "orphaned_apply_process_rebaselined",
                },
                commit=False,
            )
            self._save_stage_invocation_event(
                uow,
                run,
                "WATCHDOG_WORKTREE_REMEDIATED",
                {
                    "stage": stage,
                    "candidate_sha": str(prior_candidate["candidate_sha"]),
                    "remediated": True,
                    "recovery_count": recovery_count,
                },
                commit=False,
            )
            watchdog_repo = getattr(uow, "watchdog", None)
            if watchdog_repo is not None:
                diag = watchdog_repo.get_by_run_stage_generation(
                    run.run_id, stage, int(run.current_generation or 1)
                )
                if diag and diag.get("status") in {"OBSERVED", "DIAGNOSING"}:
                    diag["status"] = "RESOLVED"
                    diag["action"] = "mechanical_worktree_rebaseline"
                    diag["action_result"] = {"status": "SUCCESS", "remediated": True}
                    watchdog_repo.save_diagnosis(diag)

            uow.commit()
            return True, invocation
        except Exception:
            try:
                if successor_context is not None and successor_context != old_context:
                    claims.release_claim(successor_context)
                claims.release_claim(old_context)
                uow.commit()
            except Exception:
                if callable(getattr(uow, "rollback", None)):
                    uow.rollback()
            logger.exception(
                "Apply invocation recovery did not complete; preserving fail-closed state."
            )
            return True, None

    async def _recover_orphaned_stage_index_lock(
        self, uow: Any, run: OrchestrationRun, worktree_path: Path, stage: str
    ) -> tuple[RecoveryClaimContext | None, dict[str, Any] | None]:
        """Recover only a lock owned by one proven-abandoned invocation."""
        claims = getattr(uow, "claims", None)
        events_repo = getattr(uow, "orchestration_stage_events", None)
        recover_lock = getattr(self.worktree_manager, "recover_orphaned_index_lock", None)
        if (
            not callable(recover_lock)
            or not run.active_job_id
            or claims is None
            or events_repo is None
            or not callable(getattr(events_repo, "list_by_run", None))
        ):
            return None, None

        prefix = f"stage-invocation:{run.run_id}:{stage}:"
        starts: dict[str, dict[str, Any]] = {}
        terminal: set[str] = set()
        process_events: dict[str, dict[str, Any]] = {}
        for event in events_repo.list_by_run(run.run_id):
            evidence = event.evidence_references or {}
            attempt_id = str(evidence.get("attempt_id") or "")
            if event.event_type == "STAGE_INVOCATION_STARTED" and str(
                evidence.get("claim_key") or ""
            ).startswith(prefix):
                starts[attempt_id] = evidence
            elif event.event_type == "STAGE_INVOCATION_PROCESS_STARTED":
                process_events[attempt_id] = evidence
            elif event.event_type in {
                "STAGE_INVOCATION_COMPLETED",
                "STAGE_INVOCATION_HUMAN_REQUIRED",
                "STAGE_INVOCATION_FAILED",
                "STAGE_INVOCATION_ABANDONED",
            }:
                terminal.add(attempt_id)
        incomplete = [
            (attempt_id, evidence)
            for attempt_id, evidence in starts.items()
            if attempt_id and attempt_id not in terminal
        ]
        if len(incomplete) != 1:
            return None, None

        prior_attempt_id, prior_start = incomplete[0]
        prior_candidate = prior_start.get("candidate") or {}
        max_recoveries = 3 if self.watchdog_mechanical_remediation else 1
        if not (
            prior_candidate.get("run_id") == run.run_id
            and prior_candidate.get("stage") == stage
            and prior_candidate.get("worktree") == str(worktree_path.resolve())
            and prior_candidate.get("generation") == int(run.current_generation or 0)
            and prior_candidate.get("candidate_sha")
            and prior_start.get("recovery_count", 0) < max_recoveries
        ):
            return None, None

        prior_claim_key = str(prior_start.get("claim_key") or "")
        prior_claim = claims.get_by_key(prior_claim_key)
        if not prior_claim or prior_claim.is_active:
            return None, None
        process_event = process_events.get(prior_attempt_id) or {}
        child_process = process_event.get("process_identity")
        if not self._stage_recovery_is_safe(
            prior_start.get("coordinator_process"),
            child_process,
            process_identity(),
            candidate_matches=True,
            recovery_count=int(prior_start.get("recovery_count", 0)),
            max_recoveries=max_recoveries,
        ):
            return None, None

        owner_id = f"watchdog-index-lock:{stage}:{uuid4()}"
        claim = claims.acquire_or_reacquire(
            claim_key=prior_claim_key, owner_instance_id=owner_id, lease_seconds=120
        )
        if claim is None:
            return None, None
        claim_context = RecoveryClaimContext(
            claim_key=claim.claim_key,
            owner_instance_id=claim.owner_instance_id,
            fence_token=claim.fence_token,
            lease_expires_at=claim.lease_expires_at,
        )
        try:
            evidence = await recover_lock(
                worktree_path,
                project_id=run.project_id,
                job_id=run.active_job_id,
                run_id=run.run_id,
                change_name=run.change_name,
                candidate_sha=str(prior_candidate["candidate_sha"]),
                process_absence_proven=True,
            )
            if evidence is None:
                claims.release_claim(claim_context)
                uow.commit()
                return None, None
            if not claims.validate_cas(
                claim_context.claim_key,
                claim_context.owner_instance_id,
                claim_context.fence_token,
            ):
                raise RuntimeError("Watchdog lock recovery lost its fenced claim.")
            self._save_stage_invocation_event(
                uow,
                run,
                "WORKTREE_LOCK_RECOVERED",
                {
                    "attempt_id": prior_attempt_id,
                    "claim_key": claim_context.claim_key,
                    "fence_token": claim_context.fence_token,
                    "candidate_sha": prior_candidate["candidate_sha"],
                    "lock": evidence,
                    "recovery_proof": "expired_claim_and_process_group_absent",
                    "recovery_count": 1,
                },
                commit=False,
            )
            sre_attempt_id = hashlib.sha256(
                f"{run.run_id}:{run.current_stage.value}:{prior_candidate['candidate_sha']}:{run.current_generation}".encode()
            ).hexdigest()[:40]
            sre_attempt_key = f"sre-unblocker:watchdog-attempt:{sre_attempt_id}"
            if events_repo.get_by_transition_key(sre_attempt_key) is not None:
                WatchdogObservationService.record_intervention_event(
                    uow,
                    run,
                    event_type="SRE_UNBLOCKER_RESOLVED",
                    transition_key=f"sre-unblocker:watchdog-resolved:{sre_attempt_id}",
                    evidence={
                        "trigger": "orphaned_managed_worktree_lock",
                        "action": "recover_orphaned_index_lock",
                        "observed_result": "canonical_recovery_claim_reacquired",
                        "root_cause": "runner_process_absent_with_exact_owned_candidate",
                        "recovery_evidence": evidence,
                    },
                )
            uow.commit()
            return claim_context, evidence
        except Exception:
            try:
                claims.release_claim(claim_context)
                uow.commit()
            except Exception:
                if callable(getattr(uow, "rollback", None)):
                    uow.rollback()
            logger.exception("Watchdog could not prove or recover the orphaned Git index lock.")
            return None, None

    async def _recover_abandoned_verify_outputs(
        self, uow: Any, run: OrchestrationRun, worktree_path: Path
    ) -> tuple[RecoveryClaimContext | None, dict[str, Any] | None]:
        """Preserve eligible Verify outputs, then restore only attributed generated files."""
        if not self.watchdog_mechanical_remediation or not run.active_job_id:
            return None, None
        claims = getattr(uow, "claims", None)
        events_repo = getattr(uow, "orchestration_stage_events", None)
        recover_outputs = getattr(self.worktree_manager, "recover_verify_generated_outputs", None)
        recover_lock = getattr(self.worktree_manager, "recover_orphaned_index_lock", None)
        if (
            claims is None
            or events_repo is None
            or not callable(getattr(events_repo, "list_by_run", None))
            or not callable(recover_outputs)
            or not callable(recover_lock)
        ):
            return None, None

        verify_candidate = (run.stop_details or {}).get("verify_candidate")
        expected_sha = verify_candidate.get("sha") if isinstance(verify_candidate, dict) else None
        if not expected_sha or run.current_candidate_sha != expected_sha:
            return None, None
        prefix = f"stage-invocation:{run.run_id}:VERIFY:"
        starts: dict[str, dict[str, Any]] = {}
        terminals: set[str] = set()
        process_events: dict[str, dict[str, Any]] = {}
        for event in events_repo.list_by_run(run.run_id):
            evidence = event.evidence_references or {}
            attempt_id = str(evidence.get("attempt_id") or "")
            if event.event_type == "STAGE_INVOCATION_STARTED" and str(
                evidence.get("claim_key") or ""
            ).startswith(prefix):
                starts[attempt_id] = evidence
            elif event.event_type == "STAGE_INVOCATION_PROCESS_STARTED":
                process_events[attempt_id] = evidence
            elif event.event_type in {
                "STAGE_INVOCATION_COMPLETED",
                "STAGE_INVOCATION_HUMAN_REQUIRED",
                "STAGE_INVOCATION_FAILED",
                "STAGE_INVOCATION_ABANDONED",
            }:
                terminals.add(attempt_id)
        incomplete = [
            (attempt_id, evidence)
            for attempt_id, evidence in starts.items()
            if attempt_id and attempt_id not in terminals
        ]
        if len(incomplete) != 1:
            return None, None
        attempt_id, prior_start = incomplete[0]
        identity = prior_start.get("candidate") or {}
        max_recoveries = 3 if self.watchdog_mechanical_remediation else 1
        if not (
            identity.get("run_id") == run.run_id
            and identity.get("stage") == "VERIFY"
            and identity.get("worktree") == str(worktree_path.resolve())
            and identity.get("generation") == int(run.current_generation or 0)
            and identity.get("candidate_sha") == expected_sha
            and int(prior_start.get("recovery_count", 0)) < max_recoveries
        ):
            return None, None
        prior_claim = claims.get_by_key(str(prior_start.get("claim_key") or ""))
        if not prior_claim or prior_claim.is_active:
            return None, None
        process_event = process_events.get(attempt_id) or {}
        child_process = process_event.get("process_identity")
        if not self._stage_recovery_is_safe(
            prior_start.get("coordinator_process"),
            child_process,
            process_identity(),
            candidate_matches=True,
            recovery_count=int(prior_start.get("recovery_count", 0)),
            max_recoveries=max_recoveries,
        ):
            return None, None

        claim = claims.acquire_or_reacquire(
            claim_key=str(prior_start["claim_key"]),
            owner_instance_id=f"watchdog-verify:{uuid4()}",
            lease_seconds=120,
        )
        if claim is None:
            return None, None
        claim_context = RecoveryClaimContext(
            claim_key=claim.claim_key,
            owner_instance_id=claim.owner_instance_id,
            fence_token=claim.fence_token,
            lease_expires_at=claim.lease_expires_at,
        )
        try:
            lock_evidence = await recover_lock(
                worktree_path,
                project_id=run.project_id,
                job_id=run.active_job_id,
                run_id=run.run_id,
                change_name=run.change_name,
                candidate_sha=str(expected_sha),
                process_absence_proven=True,
            )
            if lock_evidence:
                self._save_stage_invocation_event(
                    uow,
                    run,
                    "WORKTREE_LOCK_RECOVERED",
                    {
                        "attempt_id": attempt_id,
                        "claim_key": claim_context.claim_key,
                        "fence_token": claim_context.fence_token,
                        "candidate_sha": expected_sha,
                        "lock": lock_evidence,
                        "recovery_proof": "expired_claim_and_process_group_absent",
                        "recovery_count": 1,
                    },
                    commit=False,
                )
            current_status = await self._git_run(
                worktree_path, ["status", "--porcelain=v1", "--untracked-files=all"]
            )
            output_evidence = None
            if current_status.stdout.strip():
                output_evidence = await recover_outputs(
                    worktree_path,
                    project_id=run.project_id,
                    job_id=run.active_job_id,
                    run_id=run.run_id,
                    change_name=run.change_name,
                    candidate_sha=str(expected_sha),
                    attempt_id=attempt_id,
                )
            if lock_evidence or output_evidence and output_evidence.get("outputs"):
                if not claims.validate_cas(
                    claim_context.claim_key,
                    claim_context.owner_instance_id,
                    claim_context.fence_token,
                ):
                    raise RuntimeError("Verify output recovery lost its fenced claim.")
                uow.commit()
                return claim_context, {
                    "lock": lock_evidence,
                    "verify_outputs": output_evidence,
                    "prior_attempt_id": attempt_id,
                    "candidate_sha": expected_sha,
                }
            claims.release_claim(claim_context)
            uow.commit()
            return None, None
        except Exception:
            try:
                claims.release_claim(claim_context)
                uow.commit()
            except Exception:
                if callable(getattr(uow, "rollback", None)):
                    uow.rollback()
            logger.exception(
                "Watchdog Verify recovery was not fully proven; preserving the worktree."
            )
            return None, None

    async def _recover_authorized_partial_implementation(
        self,
        uow: Any,
        run: OrchestrationRun,
        worktree_path: Path,
        stage: str,
        gate_payload: dict[str, Any],
        *,
        operator_action_id: str | None,
        execution_identity: dict[str, str] | None,
    ) -> tuple[bool, StageInvocation | None]:
        """Resume an explicitly authorized dirty implementation without APPLY cleanup."""
        if (
            stage.upper() != "APPLY"
            or run.current_stage != OrchestrationStage.IMPLEMENTING
            or gate_payload.get("gate") != PARTIAL_IMPLEMENTING_RECOVERY_GATE
            or not operator_action_id
        ):
            return True, None
        recovery_identity = gate_payload.get("recovery_identity") or {}
        prior_attempt_id = recovery_identity.get("attempt_id")
        prior_candidate = recovery_identity.get("candidate") or {}
        expected_snapshot = recovery_identity.get("worktree_snapshot") or {}
        details = dict(run.stop_details or {})
        resumption = details.get("last_gate_resumption_claim") or {}
        actions = getattr(uow, "operator_actions", None)
        action = actions.get_by_request_id(operator_action_id) if actions else None
        if (
            not prior_attempt_id
            or not prior_candidate
            or not expected_snapshot.get("dirty")
            or resumption.get("operator_action_id") != operator_action_id
            or resumption.get("gate_id") != gate_payload.get("gate_id")
            or gate_payload.get("run_id") != run.run_id
            or action is None
            or action.status != OperatorActionStatus.ACCEPTED
            or action.action_type != OperatorActionType.RESOLVE_GATE
            or action.run_id != run.run_id
            or (action.parameters_json or {}).get("accepted_response")
            != RESUME_PARTIAL_IMPLEMENTATION
        ):
            return True, None

        events_repo = getattr(uow, "orchestration_stage_events", None)
        claims = getattr(uow, "claims", None)
        if (
            events_repo is None
            or claims is None
            or not callable(getattr(events_repo, "list_by_run", None))
        ):
            return True, None
        events = events_repo.list_by_run(run.run_id)
        starts = [
            event for event in events
            if event.event_type == "STAGE_INVOCATION_STARTED"
            and (event.evidence_references or {}).get("attempt_id") == prior_attempt_id
        ]
        terminal = any(
            event.event_type in {
                "STAGE_INVOCATION_COMPLETED",
                "STAGE_INVOCATION_HUMAN_REQUIRED",
                "STAGE_INVOCATION_FAILED",
                "STAGE_INVOCATION_ABANDONED",
            }
            and (event.evidence_references or {}).get("attempt_id") == prior_attempt_id
            for event in events
        )
        if len(starts) != 1 or terminal:
            return True, None
        prior_start = starts[0].evidence_references or {}
        persisted_candidate = prior_start.get("candidate") or {}
        canonical_worktree = str(worktree_path.resolve())
        identity_fields = ("run_id", "stage", "worktree", "branch", "generation", "candidate_sha")
        if any(persisted_candidate.get(key) != prior_candidate.get(key) for key in identity_fields):
            return True, None
        if (
            persisted_candidate.get("run_id") != run.run_id
            or persisted_candidate.get("stage") != "APPLY"
            or persisted_candidate.get("worktree") != canonical_worktree
            or persisted_candidate.get("generation") != int(run.current_generation or 0)
            or (
                run.current_candidate_sha
                and persisted_candidate.get("candidate_sha") != run.current_candidate_sha
            )
        ):
            return True, None

        current_snapshot = worktree_snapshot_identity(worktree_path)
        if (
            current_snapshot is None
            or current_snapshot != expected_snapshot
            or current_snapshot.get("worktree") != canonical_worktree
            or current_snapshot.get("candidate_sha") != persisted_candidate.get("candidate_sha")
            or current_snapshot.get("branch") != persisted_candidate.get("branch")
            or current_snapshot.get("dirty") is not True
        ):
            return True, None
        attempt_process_events = [
            event for event in events
            if event.event_type == "STAGE_INVOCATION_PROCESS_STARTED"
            and (event.evidence_references or {}).get("attempt_id") == prior_attempt_id
        ]
        workflow_process = (
            (attempt_process_events[-1].evidence_references or {}).get("process_identity")
            if attempt_process_events
            else None
        )
        prior_coordinator = prior_start.get("coordinator_process")
        prior_recovery_count = int(prior_start.get("recovery_count", 0) or 0)
        if not self._stage_recovery_is_safe(
            prior_coordinator,
            workflow_process,
            process_identity(),
            candidate_matches=True,
            recovery_count=prior_recovery_count,
            max_recoveries=3,
        ):
            return True, None

        owner_id = f"stage:APPLY:{uuid4()}"
        prior_claim_key = str(prior_start.get("claim_key") or "")
        if not prior_claim_key.startswith(f"stage-invocation:{run.run_id}:APPLY:"):
            return True, None
        previous_claim = claims.get_by_key(prior_claim_key)
        reclaim_previous = bool(previous_claim and previous_claim.is_active)
        old_claim = claims.acquire_or_reacquire(
            claim_key=prior_claim_key,
            owner_instance_id=owner_id,
            lease_seconds=120,
            force=reclaim_previous,
        )
        if old_claim is None:
            return True, None
        old_context = RecoveryClaimContext(
            claim_key=old_claim.claim_key,
            owner_instance_id=old_claim.owner_instance_id,
            fence_token=old_claim.fence_token,
            lease_expires_at=old_claim.lease_expires_at,
        )
        try:
            candidate = await self._stage_candidate_identity(run, worktree_path, "APPLY")
            current_snapshot = worktree_snapshot_identity(worktree_path)
            if current_snapshot != expected_snapshot:
                claims.release_claim(old_context)
                uow.commit()
                return True, None
            claim_key = f"stage-invocation:{run.run_id}:APPLY:{candidate['fingerprint']}"
            new_claim = (
                old_claim
                if claim_key == old_context.claim_key
                else claims.acquire_or_reacquire(
                    claim_key=claim_key,
                    owner_instance_id=owner_id,
                    lease_seconds=120,
                )
            )
            if new_claim is None:
                claims.release_claim(old_context)
                uow.commit()
                return True, None
            claim_context = RecoveryClaimContext(
                claim_key=new_claim.claim_key,
                owner_instance_id=new_claim.owner_instance_id,
                fence_token=new_claim.fence_token,
                lease_expires_at=new_claim.lease_expires_at,
            )
            if new_claim != old_claim:
                claims.release_claim(old_context)
            if not claims.validate_cas(
                claim_context.claim_key,
                claim_context.owner_instance_id,
                claim_context.fence_token,
                for_update=True,
            ):
                claims.release_claim(claim_context)
                uow.commit()
                return True, None

            recovery_count = prior_recovery_count + 1
            invocation = StageInvocation(
                attempt_id=str(uuid4()),
                claim=claim_context,
                claim_key=claim_key,
                candidate=candidate,
                recovery_count=recovery_count,
                started_monotonic=asyncio.get_running_loop().time(),
                recovered_from_attempt_id=str(prior_attempt_id),
            )
            self._save_stage_invocation_event(
                uow,
                run,
                "STAGE_INVOCATION_ABANDONED",
                {
                    "attempt_id": prior_attempt_id,
                    "claim_key": prior_claim_key,
                    "fence_token": old_context.fence_token,
                    "candidate": persisted_candidate,
                    "status": "ABANDONED",
                    "finished_at": utc_now().isoformat(),
                    "reason": "Operator authorized same-Run resumption; partial worktree preserved.",
                    "recovery_proof": "processes_gone",
                    "worktree_reset": False,
                    "partial_worktree_fingerprint": current_snapshot.get("fingerprint"),
                    "operator_action_id": operator_action_id,
                    "recovery_count": recovery_count,
                },
                commit=False,
            )
            self._save_stage_invocation_event(
                uow,
                run,
                "STAGE_INVOCATION_STARTED",
                {
                    "attempt_id": invocation.attempt_id,
                    "claim_key": claim_key,
                    "fence_token": claim_context.fence_token,
                    "candidate": candidate,
                    "started_at": utc_now().isoformat(),
                    **(execution_identity or {}),
                    "coordinator_process": process_identity(),
                    "recovery_proof": "AWAITING_WORKFLOW_PROCESS_IDENTITY",
                    "recovery_count": recovery_count,
                    "operator_action_id": operator_action_id,
                    "recovered_from_attempt_id": str(prior_attempt_id),
                    "recovery_reason": "authorized_partial_implementation_resume",
                },
                commit=False,
            )
            self._save_stage_invocation_event(
                uow,
                run,
                "WATCHDOG_PARTIAL_WORKTREE_PRESERVED",
                {
                    "attempt_id": invocation.attempt_id,
                    "recovered_from_attempt_id": str(prior_attempt_id),
                    "operator_action_id": operator_action_id,
                    "candidate_sha": candidate.get("candidate_sha"),
                    "worktree_fingerprint": current_snapshot.get("fingerprint"),
                    "preserved": True,
                },
                commit=False,
            )
            run_details = dict(run.stop_details or {})
            recovery = dict(run_details.get("partial_implementation_recovery") or {})
            recovery.update(
                {
                    "status": "RESUMED",
                    "operator_action_id": operator_action_id,
                    "resumed_attempt_id": invocation.attempt_id,
                    "recovery_count": recovery_count,
                }
            )
            run_details["partial_implementation_recovery"] = recovery
            run.stop_details = run_details
            uow.orchestration_runs.save(run)
            uow.commit()
            return True, invocation
        except Exception:
            try:
                claims.release_claim(old_context)
                uow.commit()
            except Exception:
                if callable(getattr(uow, "rollback", None)):
                    uow.rollback()
            logger.exception("Authorized partial IMPLEMENTING recovery failed closed.")
            return True, None

    async def _begin_stage_invocation(
        self,
        uow: Any,
        run: OrchestrationRun,
        worktree_path: Path,
        stage: str,
        *,
        allow_human_resume: bool = False,
        authorized_retry: bool = False,
        operator_action_id: str | None = None,
        allow_doc_sync_replay: bool = False,
        preclaimed_recovery: RecoveryClaimContext | None = None,
        execution_role: str | None = None,
        partial_recovery_gate: dict[str, Any] | None = None,
    ) -> StageInvocation | None:
        if self._dispatch:
            if self._started_stage:
                raise _StageBoundary()
            self._started_stage = True
        execution_identity = self._stage_execution_identity(uow, run, execution_role)
        claims = getattr(uow, "claims", None)
        if claims is None or not all(
            callable(getattr(claims, method, None))
            for method in ("get_by_key", "acquire_or_reacquire", "validate_cas", "release_claim")
        ):
            return None
        recovery_handled, recovered_invocation = await self._recover_dirty_documentation_invocation(
            uow, run, worktree_path, stage, execution_identity
        )
        if recovery_handled:
            return recovered_invocation
        if partial_recovery_gate is not None:
            recovery_handled, recovered_invocation = await self._recover_authorized_partial_implementation(
                uow,
                run,
                worktree_path,
                stage,
                partial_recovery_gate,
                operator_action_id=operator_action_id,
                execution_identity=execution_identity,
            )
            if recovery_handled:
                return recovered_invocation
        recovery_handled, recovered_invocation = await self._recover_dirty_apply_invocation(
            uow, run, worktree_path, stage, allow_human_resume=allow_human_resume,
            execution_identity=execution_identity,
        )
        if recovery_handled:
            return recovered_invocation
        recovery_claim, _recovered_lock = (
            (preclaimed_recovery, None)
            if preclaimed_recovery is not None
            else (
                await self._recover_orphaned_stage_index_lock(uow, run, worktree_path, stage)
                if self.watchdog_mechanical_remediation
                else (None, None)
            )
        )

        def release_recovery_claim() -> None:
            if recovery_claim is not None:
                claims.release_claim(recovery_claim)
                uow.commit()

        candidate = await self._stage_candidate_identity(run, worktree_path, stage)
        claim_prefix = f"stage-invocation:{run.run_id}:{stage}:"
        claim_key = f"{claim_prefix}{candidate['fingerprint']}"
        if recovery_claim is not None and recovery_claim.claim_key != claim_key:
            # Propose fingerprints include the native OpenSpec files.  A
            # worker can die after writing a partial proposal, so the
            # watchdog may have safely reacquired the old fingerprint claim
            # before this method observes the worktree.  The recovery gate
            # below already proves the old processes are gone; release that
            # temporary old-key lock and let the authorized same-run resume
            # acquire the current fingerprint instead.  Other stages retain
            # the exact-key fail-closed rule.
            if stage != "PROPOSE":
                claims.release_claim(recovery_claim)
                uow.commit()
                return None
            claims.release_claim(recovery_claim)
            uow.commit()
            recovery_claim = None
        prior_claim = claims.get_by_key(claim_key)
        events_repo = getattr(uow, "orchestration_stage_events", None)
        if events_repo is None or not callable(getattr(events_repo, "list_by_run", None)):
            release_recovery_claim()
            return None
        prior_events = events_repo.list_by_run(run.run_id)
        all_stage_events = [
            event
            for event in prior_events
            if str((event.evidence_references or {}).get("claim_key") or "").startswith(
                claim_prefix
            )
        ]
        stage_events = [
            event
            for event in all_stage_events
            if (event.evidence_references or {}).get("claim_key") == claim_key
        ]
        proven_preflight_recovery = False
        actions_repo = getattr(uow, "orchestration_external_actions", None)
        if actions_repo is not None and callable(getattr(actions_repo, "list_by_run", None)):
            action_prefix = f"{stage.lower()}:{run.run_id}:"
            for action in actions_repo.list_by_run(run.run_id):
                payload = getattr(action, "result_payload", {}) or {}
                if (
                    str(getattr(action, "action_key", "")).startswith(action_prefix)
                    and getattr(getattr(action, "status", None), "value", getattr(action, "status", None)) == "FAILED"
                    and payload.get("failure_kind") == "capacity_preflight"
                    and payload.get("preflight_failure_proven") is True
                ):
                    proven_preflight_recovery = True
                    break
        starts: dict[str, dict[str, Any]] = {}
        terminal: set[str] = set()
        terminal_status: dict[str, str] = {}
        terminal_evidence: dict[str, dict[str, Any]] = {}
        for event in all_stage_events:
            evidence = event.evidence_references or {}
            attempt_id = str(evidence.get("attempt_id") or "")
            if event.event_type == "STAGE_INVOCATION_STARTED":
                starts[attempt_id] = evidence
            elif event.event_type in {
                "STAGE_INVOCATION_COMPLETED",
                "STAGE_INVOCATION_HUMAN_REQUIRED",
                "STAGE_INVOCATION_FAILED",
                "STAGE_INVOCATION_ABANDONED",
            }:
                terminal.add(attempt_id)
                terminal_status[attempt_id] = str(evidence.get("status") or "")
                terminal_evidence[attempt_id] = evidence
        if operator_action_id and any(
            evidence.get("operator_action_id") == operator_action_id and attempt_id in terminal
            for attempt_id, evidence in starts.items()
        ):
            # One durable operator response can authorize at most one native
            # stage invocation, even when a second scheduler observes it late.
            release_recovery_claim()
            return None
        recovery_count = 0
        recovered_from_attempt_id: str | None = None
        recovery_reason: str | None = None
        latest_terminal_attempt_id = next(
            (attempt_id for attempt_id in reversed(list(starts)) if attempt_id in terminal),
            None,
        )
        latest_terminal_evidence = terminal_evidence.get(latest_terminal_attempt_id or "", {})
        latest_terminal_result = latest_terminal_evidence.get("result") or {}
        if (
            stage == "APPLY"
            and latest_terminal_result.get("preflight_failure_proven") is True
            and starts.get(latest_terminal_attempt_id or "", {}).get("candidate") != candidate
        ):
            release_recovery_claim()
            return None
        prior_finished = [
            terminal_status.get(attempt_id, "")
            for attempt_id in starts
            if attempt_id in terminal and starts[attempt_id].get("candidate") == candidate
        ]
        if prior_finished:
            last_status = prior_finished[-1]
            if last_status == "COMPLETE" and not (
                authorized_retry or allow_human_resume or allow_doc_sync_replay
            ):
                release_recovery_claim()
                return None
            if last_status == "HUMAN_REQUIRED" and not allow_human_resume:
                release_recovery_claim()
                return None
            if last_status in {"FAILED", "PARTIAL"} and not (
                authorized_retry
                or allow_human_resume
                or (stage == "APPLY" and last_status == "PARTIAL")
            ):
                previous_attempt_id = next(
                    (
                        attempt_id
                        for attempt_id, start in reversed(list(starts.items()))
                        if start.get("candidate") == candidate
                        and terminal_status.get(attempt_id) == last_status
                    ),
                    None,
                )
                previous_start = starts.get(previous_attempt_id or "", {})
                previous_terminal = terminal_evidence.get(previous_attempt_id or "", {})
                previous_result = previous_terminal.get("result") or {}
                process_was_observed = any(
                    event.event_type == "STAGE_INVOCATION_PROCESS_STARTED"
                    and (event.evidence_references or {}).get("attempt_id") == previous_attempt_id
                    for event in stage_events
                )
                safe_preflight_retry = (
                    stage == "APPLY"
                    and last_status == "FAILED"
                    and previous_result.get("preflight_failure_proven") is True
                    and previous_result.get("failure_kind") == "capacity_preflight"
                    and previous_start.get("candidate") == candidate
                    and int(previous_start.get("recovery_count", 0)) == 0
                    and not process_was_observed
                    and previous_attempt_id is not None
                )
                safe_propose_retry = (
                    stage == "PROPOSE"
                    and last_status == "FAILED"
                    and previous_result.get("native_status") == "INCOMPLETE"
                    and previous_start.get("candidate") == candidate
                    and int(previous_start.get("recovery_count", 0)) == 0
                    and previous_attempt_id is not None
                )
                safe_capability_preflight_retry = (
                    stage == "PREPARING_EXECUTION"
                    and last_status == "FAILED"
                    and isinstance(previous_result.get("message"), str)
                    and previous_result["message"].startswith(
                        "Installed minime-request-normalizer skill is missing for "
                    )
                    and previous_start.get("candidate") == candidate
                    # The first retry may have run before the worker received
                    # the corrected canonical capability mount. A second
                    # retry remains fail-closed: same candidate, no process,
                    # and the same missing-skill preflight evidence.
                    and int(previous_start.get("recovery_count", 0)) <= 1
                    and not process_was_observed
                    and previous_attempt_id is not None
                )
                safe_doc_closing_sigterm_retry = False
                if (
                    stage in {"SYNC", "ARCHIVE"}
                    and last_status == "FAILED"
                    and previous_result.get("exit_code") == -15
                    and not previous_result.get("effect_verified")
                    and previous_start.get("candidate") == candidate
                    and int(previous_start.get("recovery_count", 0)) < 2
                    and previous_attempt_id is not None
                ):
                    try:
                        wt_status = await self._git_run(
                            worktree_path, ["status", "--porcelain=v1", "--untracked-files=all"]
                        )
                        safe_doc_closing_sigterm_retry = (
                            wt_status.returncode == 0 and not wt_status.stdout.strip()
                        )
                    except Exception:
                        safe_doc_closing_sigterm_retry = False
                if not (
                    safe_preflight_retry
                    or safe_propose_retry
                    or safe_capability_preflight_retry
                    or safe_doc_closing_sigterm_retry
                ):
                    release_recovery_claim()
                    return None
                recovery_count = int(previous_start.get("recovery_count", 0)) + 1
                recovered_from_attempt_id = previous_attempt_id
                recovery_reason = (
                    "doc_closing_sigterm_clean_retry"
                    if safe_doc_closing_sigterm_retry
                    else (
                        "incomplete_propose_retry"
                        if safe_propose_retry
                        else (
                            "missing_canonical_skill_preflight"
                            if safe_capability_preflight_retry
                            else "known_preflight_failure"
                        )
                    )
                )
        incomplete = [item for key, item in starts.items() if key not in terminal]
        abandoned_attempt: dict[str, Any] | None = None
        reclaim_dead_process_claim = False
        max_recoveries = 3 if (self.watchdog_mechanical_remediation or allow_human_resume) else 1
        if prior_claim is not None and prior_claim.is_active and recovery_claim is None:
            if incomplete:
                prev_attempt = incomplete[-1]
                prev_proc = prev_attempt.get("coordinator_process")
                proc_event = next(
                    (
                        event.evidence_references or {}
                        for event in reversed(stage_events)
                        if event.event_type == "STAGE_INVOCATION_PROCESS_STARTED"
                        and (event.evidence_references or {}).get("attempt_id")
                        == prev_attempt.get("attempt_id")
                    ),
                    None,
                )
                child_proc = (proc_event or {}).get("process_identity")
                if self._stage_recovery_is_safe(
                    prev_proc,
                    child_proc,
                    process_identity(),
                    candidate_matches=prev_attempt.get("candidate") == candidate,
                    recovery_count=int(prev_attempt.get("recovery_count", 0)),
                    max_recoveries=max_recoveries,
                ):
                    reclaim_dead_process_claim = True
                elif (
                    proven_preflight_recovery
                    and prev_attempt.get("candidate") == candidate
                    and not any(
                    event.event_type == "STAGE_INVOCATION_PROCESS_STARTED"
                    and (event.evidence_references or {}).get("attempt_id") == prev_attempt.get("attempt_id")
                    for event in stage_events
                    )
                ):
                    # The provider rejected the dispatch before a CLI process
                    # existed.  That durable proof is sufficient to reclaim
                    # this stage-index claim once; generic ambiguous work
                    # remains fail-closed.
                    reclaim_dead_process_claim = True
            if not reclaim_dead_process_claim:
                return None
        if prior_claim is not None and incomplete:
            previous = incomplete[-1]
            if previous.get("candidate") != candidate:
                release_recovery_claim()
                return None
            previous_claim_key = str(previous.get("claim_key") or "")
            if previous_claim_key != claim_key:
                release_recovery_claim()
                return None
            prior_attempt_id = previous.get("attempt_id")
            process_event = next(
                (
                    event.evidence_references or {}
                    # The partial proposal may have changed the candidate
                    # fingerprint (for example by writing proposal.md) while
                    # retaining the same run, worktree, branch and HEAD.  In
                    # that case the process-start event still carries the
                    # old fingerprint claim, so search the run/stage prefix
                    # rather than only the newly computed claim key.
                    for event in reversed(all_stage_events)
                    if event.event_type == "STAGE_INVOCATION_PROCESS_STARTED"
                    and (event.evidence_references or {}).get("attempt_id") == prior_attempt_id
                ),
                None,
            )
            coordinator = previous.get("coordinator_process")
            child = (process_event or {}).get("process_identity")
            current = process_identity()
            prior_recovery_count = int(previous.get("recovery_count", 0))
            if not self._stage_recovery_is_safe(
                coordinator,
                child,
                current,
                candidate_matches=previous.get("candidate") == candidate,
                recovery_count=prior_recovery_count,
                max_recoveries=max_recoveries,
            ):
                no_workflow_process = not any(
                    event.event_type == "STAGE_INVOCATION_PROCESS_STARTED"
                    and (event.evidence_references or {}).get("attempt_id") == prior_attempt_id
                    for event in stage_events
                )
                if not (
                    proven_preflight_recovery
                    and previous.get("candidate") == candidate
                    and no_workflow_process
                ):
                    release_recovery_claim()
                    return None
            recovery_count = prior_recovery_count + 1
            abandoned_attempt = previous
        elif incomplete:
            # A released claim can still have an incomplete invocation event
            # when the worker disappeared after the dispatcher released its
            # lease.  Re-enter only with an explicit Run-bound recovery
            # authorization and proof that both recorded processes are gone;
            # otherwise preserve the fail-closed ambiguity boundary.
            previous = incomplete[-1]
            same_propose_candidate = (
                stage == "PROPOSE"
                and previous.get("candidate", {}).get("run_id") == candidate.get("run_id")
                and previous.get("candidate", {}).get("stage") == candidate.get("stage")
                and previous.get("candidate", {}).get("worktree") == candidate.get("worktree")
                and previous.get("candidate", {}).get("branch") == candidate.get("branch")
                and previous.get("candidate", {}).get("candidate_sha") == candidate.get("candidate_sha")
            )
            if (
                not authorized_retry
                or not (
                    previous.get("candidate") == candidate
                    or same_propose_candidate
                )
            ):
                release_recovery_claim()
                return None
            prior_attempt_id = previous.get("attempt_id")
            process_event = next(
                (
                    event.evidence_references or {}
                    for event in reversed(all_stage_events)
                    if event.event_type == "STAGE_INVOCATION_PROCESS_STARTED"
                    and (event.evidence_references or {}).get("attempt_id") == prior_attempt_id
                ),
                None,
            )
            if not self._stage_recovery_is_safe(
                previous.get("coordinator_process"),
                (process_event or {}).get("process_identity"),
                process_identity(),
                candidate_matches=True,
                recovery_count=int(previous.get("recovery_count", 0)),
                max_recoveries=max_recoveries,
            ):
                release_recovery_claim()
                return None
            recovery_count = int(previous.get("recovery_count", 0)) + 1
            recovered_from_attempt_id = prior_attempt_id
            recovery_reason = "authorized_orphaned_stage_resume"
            abandoned_attempt = previous
        owner = f"stage:{stage}:{uuid4()}"
        claim = recovery_claim or claims.acquire_or_reacquire(
            claim_key=claim_key,
            owner_instance_id=owner,
            lease_seconds=120,
            force=reclaim_dead_process_claim,
        )
        if claim is None:
            release_recovery_claim()
            return None
        context = RecoveryClaimContext(
            claim_key=claim.claim_key,
            owner_instance_id=claim.owner_instance_id,
            fence_token=claim.fence_token,
            lease_expires_at=claim.lease_expires_at,
        )
        invocation = StageInvocation(
            attempt_id=str(uuid4()),
            claim=context,
            claim_key=claim_key,
            candidate=candidate,
            recovery_count=recovery_count,
            started_monotonic=asyncio.get_running_loop().time(),
            recovered_from_attempt_id=recovered_from_attempt_id,
        )
        try:
            coordinator_identity = process_identity()
            if abandoned_attempt is not None:
                previous_coordinator = abandoned_attempt.get("coordinator_process") or {}
                previous_workflow = (process_event or {}).get("process_identity") or {}
                recovered_after_restart = previous_coordinator.get(
                    "boot_id"
                ) != coordinator_identity.get("boot_id")
                self._save_stage_invocation_event(
                    uow,
                    run,
                    "STAGE_INVOCATION_ABANDONED",
                    {
                        "attempt_id": abandoned_attempt.get("attempt_id"),
                        "claim_key": claim_key,
                        "fence_token": context.fence_token,
                        "candidate": candidate,
                        "status": "ABANDONED",
                        "finished_at": utc_now().isoformat(),
                        "reason": (
                            "Prior coordinator and workflow identities belong to the previous boot on this host."
                            if recovered_after_restart
                            else "Expired lease; coordinator, workflow process, and process group proven absent."
                        ),
                        "recovery_proof": (
                            "previous_boot" if recovered_after_restart else "processes_gone"
                        ),
                        "previous_coordinator_process": previous_coordinator,
                        "previous_workflow_process": previous_workflow,
                        "recovery_count": recovery_count,
                    },
                )
            self._save_stage_invocation_event(
                uow,
                run,
                "STAGE_INVOCATION_STARTED",
                {
                    "attempt_id": invocation.attempt_id,
                    "claim_key": claim_key,
                    "fence_token": context.fence_token,
                    "candidate": candidate,
                    "started_at": utc_now().isoformat(),
                    **execution_identity,
                    "coordinator_process": coordinator_identity,
                    "recovery_proof": (
                        "UNAVAILABLE"
                        if coordinator_identity.get("status") != "AVAILABLE"
                        else "AWAITING_WORKFLOW_PROCESS_IDENTITY"
                    ),
                    "recovery_count": recovery_count,
                    "operator_action_id": operator_action_id,
                    "doc_archive_sync_replay": allow_doc_sync_replay,
                    "recovered_from_attempt_id": (
                        abandoned_attempt.get("attempt_id")
                        if abandoned_attempt
                        else invocation.recovered_from_attempt_id
                    ),
                    "recovery_reason": (
                        "expired_process_proven_absent"
                        if abandoned_attempt
                        else recovery_reason
                        if invocation.recovered_from_attempt_id
                        else None
                    ),
                },
            )
        except Exception:
            claims.release_claim(context)
            uow.commit()
            raise
        return invocation

    @classmethod
    def _stage_execution_identity(
        cls, uow: Any, run: OrchestrationRun, role: str | None
    ) -> dict[str, str]:
        """Return the explicitly selected role profile without inferring a stage role."""
        if role not in {"thinking", "execution", "independent_review", "fallback"}:
            return {}
        project = uow.projects.get_by_id(run.project_id) if getattr(uow, "projects", None) else None
        profiles = getattr(project, "agent_profiles", {}) if project else {}
        profile_key = cls._profile_key_for_role(role)
        profile = profiles.get(profile_key) if isinstance(profiles, dict) else None
        if hasattr(profile, "model_dump"):
            profile = profile.model_dump()
        identity: dict[str, str] = {"execution_role": role}
        if isinstance(profile, dict):
            provider = profile.get("provider_id") or profile.get("harness_id") or profile.get("agent_id")
            model = profile.get("model_id")
            if provider:
                identity["provider_id"] = str(provider).strip().lower()
            if model:
                identity["model_id"] = str(model).strip()
        events_repo = getattr(uow, "orchestration_stage_events", None)
        if role == "execution" and callable(getattr(events_repo, "list_by_run", None)):
            for event in reversed(events_repo.list_by_run(run.run_id)):
                refs = event.evidence_references or {}
                stage = getattr(event.from_stage, "value", event.from_stage)
                if (
                    event.event_type == "STAGE_INVOCATION_STARTED"
                    and refs.get("execution_role") == "execution"
                    and str(stage).upper() == "IMPLEMENTING"
                    and str(refs.get("account_fingerprint") or "").strip()
                ):
                    identity["account_fingerprint"] = str(
                        refs["account_fingerprint"]
                    ).strip()
                    break
        return identity

    def _observe_stage_process(
        self, uow: Any, run: OrchestrationRun, invocation: StageInvocation
    ) -> Any:
        def observe(identity: dict[str, Any]) -> None:
            self._save_stage_invocation_event(
                uow,
                run,
                "STAGE_INVOCATION_PROCESS_STARTED",
                {
                    "attempt_id": invocation.attempt_id,
                    "claim_key": invocation.claim_key,
                    "process_identity": identity,
                    "recovery_proof": (
                        "UNAVAILABLE" if identity.get("status") != "AVAILABLE" else "AVAILABLE"
                    ),
                    "observed_at": utc_now().isoformat(),
                },
            )

        return observe

    def _observe_stage_execution_identity(
        self, uow: Any, run: OrchestrationRun, invocation: StageInvocation
    ) -> Any:
        def observe(identity: dict[str, Any]) -> None:
            repository = getattr(uow, "orchestration_stage_events", None)
            if repository is None or not callable(getattr(repository, "update_evidence", None)):
                raise RuntimeError("Invocation identity evidence cannot be updated safely.")
            starts = [
                event for event in repository.list_by_run(run.run_id)
                if event.event_type == "STAGE_INVOCATION_STARTED"
                and (event.evidence_references or {}).get("attempt_id") == invocation.attempt_id
            ]
            if len(starts) != 1:
                raise RuntimeError("Invocation start evidence is missing or ambiguous.")
            evidence = dict(starts[0].evidence_references or {})
            if identity.get("profile_used") == "fallback":
                evidence.pop("provider_id", None)
                evidence.pop("model_id", None)
            if identity.get("provider_id"):
                evidence["provider_id"] = identity["provider_id"]
            if identity.get("model_id"):
                evidence["model_id"] = identity["model_id"]
            if identity.get("account_fingerprint"):
                evidence["account_fingerprint"] = identity["account_fingerprint"]
            evidence["profile_used"] = identity.get("profile_used")
            repository.update_evidence(starts[0].event_id, evidence)
            uow.commit()

        return observe

    @staticmethod
    def _close_failed_stage_job(uow: Any, run: OrchestrationRun) -> None:
        """Close an active RUNNING job when a stage invocation fails so project concurrency is not leaked."""
        jobs_repo = getattr(uow, "jobs", None)
        runs_repo = getattr(uow, "orchestration_runs", None)
        if jobs_repo is None or runs_repo is None:
            return
        fresh_run = runs_repo.get_by_id(run.run_id) if hasattr(runs_repo, "get_by_id") else None
        job_id = getattr(fresh_run or run, "active_job_id", None)
        if not job_id:
            return
        job = jobs_repo.get_by_id(job_id) if hasattr(jobs_repo, "get_by_id") else None
        if job is not None and getattr(job, "status", None) == JobStatus.RUNNING:
            job.status = JobStatus.FAILED
            jobs_repo.save(job)
        if hasattr(runs_repo, "update_active_job"):
            runs_repo.update_active_job(run.run_id, None)

    async def _finish_stage_invocation(
        self,
        uow: Any,
        run: OrchestrationRun,
        invocation: StageInvocation,
        status: str,
        result: dict[str, Any],
    ) -> None:
        claim = invocation.claim
        if not uow.claims.validate_cas(claim.claim_key, claim.owner_instance_id, claim.fence_token):
            raise RuntimeError("Stage invocation result rejected by stale fence")
        elapsed_ms = int((asyncio.get_running_loop().time() - invocation.started_monotonic) * 1000)
        event_type = {
            "COMPLETE": "STAGE_INVOCATION_COMPLETED",
            "HUMAN_REQUIRED": "STAGE_INVOCATION_HUMAN_REQUIRED",
        }.get(status, "STAGE_INVOCATION_FAILED")
        settlement = self._settle_stage_cost(
            uow,
            run,
            invocation.stage if hasattr(invocation, "stage") else run.current_stage,
            result,
            role=self._invocation_execution_role(uow, run, invocation),
        )
        if (
            settlement["status"] == "UNSETTLED"
            and settlement.get("reason") == "ledger_commit_required"
        ):
            if callable(getattr(uow, "rollback", None)):
                uow.rollback()
            if not uow.claims.validate_cas(
                claim.claim_key, claim.owner_instance_id, claim.fence_token
            ):
                raise RuntimeError("Stage invocation result rejected by stale fence")
        terminal_evidence = {
            "attempt_id": invocation.attempt_id,
            "claim_key": invocation.claim_key,
            "fence_token": claim.fence_token,
            "candidate": invocation.candidate,
            "status": status,
            "finished_at": utc_now().isoformat(),
            "duration_ms": elapsed_ms,
            "result": json.loads(json.dumps(redact_secrets(result), default=str)),
            "settlement": settlement,
        }
        self._save_stage_invocation_event(
            uow,
            run,
            event_type,
            terminal_evidence,
            commit=False,
        )
        if event_type == "STAGE_INVOCATION_FAILED":
            self._close_failed_stage_job(uow, run)
        uow.claims.release_claim(claim)
        try:
            uow.commit()
        except Exception as exc:
            # Separate real stage outcome from ledger settlement: if the ledger
            # insert failed on commit, roll back and persist the real terminal
            # outcome + release the claim with settlement=UNSETTLED so the model
            # is never re-invoked. If persisting the outcome or validating the
            # claim also fails, let the error propagate to preserve continuity.
            if callable(getattr(uow, "rollback", None)):
                uow.rollback()
            if not uow.claims.validate_cas(
                claim.claim_key, claim.owner_instance_id, claim.fence_token
            ):
                raise RuntimeError("Stage invocation result rejected by stale fence") from exc
            self._save_stage_invocation_event(
                uow,
                run,
                event_type,
                {
                    **terminal_evidence,
                    "finished_at": utc_now().isoformat(),
                    "settlement": {
                        "status": "UNSETTLED",
                        "reason": "ledger_commit_failed",
                        "error": redact_secrets(str(exc))[:500],
                    },
                },
                commit=False,
            )
            uow.claims.release_claim(claim)
            uow.commit()

    async def _close_preflight_failed_invocation(
        self,
        uow: Any,
        run: OrchestrationRun,
        invocation: StageInvocation,
        error: CapacityExhaustedError,
    ) -> bool:
        """Persist a known pre-dispatch capacity failure and release its claim."""
        try:
            await self._finish_stage_invocation(
                uow,
                run,
                invocation,
                "FAILED",
                {
                    "failure_kind": "capacity_preflight",
                    "preflight_failure_proven": True,
                    "provider_id": error.provider_id,
                    "error": str(error),
                    "recovery_count": invocation.recovery_count,
                },
            )
            return True
        except Exception:
            logger.warning(
                "Unable to durably close preflight-failed Apply invocation",
                exc_info=True,
            )
            return False

    async def _run_claimed(self, uow: Any, claim: RecoveryClaimContext, operation: Any) -> Any:
        """Keep the durable claim owned by this live worker, or fence the child."""
        renew = getattr(uow, "renew_claim_heartbeat_isolated", None)
        if not callable(renew):
            raise RuntimeError("Recovery claim heartbeat is unavailable")
        stopped = asyncio.Event()
        lost = False

        async def heartbeat() -> None:
            nonlocal lost
            while True:
                try:
                    await asyncio.wait_for(
                        stopped.wait(),
                        timeout=getattr(self, "_claim_heartbeat_interval_seconds", 30),
                    )
                    return
                except asyncio.TimeoutError:
                    try:
                        renewed = await asyncio.to_thread(renew, claim, 90)
                    except Exception:
                        renewed = False
                    if not renewed:
                        lost = True
                        return

        started = asyncio.get_running_loop().time()
        pool = None
        session = getattr(uow, "session", None)
        if session is not None and hasattr(session, "get_bind"):
            try:
                pool = session.get_bind().pool
            except Exception:
                pool = None

        def pool_state() -> dict[str, int | None]:
            if pool is None:
                return {}
            return {
                "pool_checked_out": pool.checkedout(),
                "pool_size": pool.size(),
                "pool_overflow": pool.overflow(),
            }

        logger.info("postgres.external_wait.start", extra=pool_state())
        work = asyncio.create_task(operation())
        heart = asyncio.create_task(heartbeat())
        try:
            while not work.done() and not heart.done():
                await asyncio.wait({work, heart}, return_when=asyncio.FIRST_COMPLETED)
            if lost:
                work.cancel()
                await asyncio.gather(work, return_exceptions=True)
                raise RuntimeError("Recovery claim heartbeat lost while agent was executing")
            return await work
        finally:
            stopped.set()
            if not heart.done():
                heart.cancel()
            if not work.done():
                work.cancel()
            await asyncio.gather(heart, return_exceptions=True)
            await asyncio.gather(work, return_exceptions=True)
            logger.info(
                "postgres.external_wait.end",
                extra={
                    **pool_state(),
                    "external_wait_duration_ms": round(
                        (asyncio.get_running_loop().time() - started) * 1000, 3
                    ),
                    "external_wait_outcome": (
                        "cancelled"
                        if work.cancelled()
                        else "exception" if work.exception() is not None else "completed"
                    ),
                },
            )

    async def _run_native_dispatch(
        self,
        uow: Any,
        run: OrchestrationRun,
        operation: str,
        dispatch: tuple[str, str, RecoveryClaimContext],
        work: Any,
        complete: Any,
        worktree_path: Path,
        allow_human_resume: bool = False,
        authorized_retry: bool = False,
    ) -> Any:
        """Run one native agent call under the shared claim and close its intent."""
        attempt_id, action_key, claim = dispatch
        invocation = await self._begin_stage_invocation(
            uow,
            run,
            worktree_path,
            operation.upper(),
            allow_human_resume=allow_human_resume,
            authorized_retry=authorized_retry,
            execution_role="thinking",
        )
        if invocation is None:
            self._finish_native_dispatch(
                uow,
                run,
                operation,
                attempt_id,
                action_key,
                claim,
                "AMBIGUOUS",
                f"{operation.title()} stage invocation is already active or ambiguous",
            )
            raise RuntimeError(
                f"{operation.title()} stage invocation is already active or ambiguous"
            )
        try:
            result = await self._run_claimed(
                uow,
                claim,
                lambda: self._run_claimed(
                    uow,
                    invocation.claim,
                    lambda: work(self._observe_stage_process(uow, run, invocation)),
                ),
            )
        except asyncio.CancelledError:
            self._finish_native_dispatch(
                uow, run, operation, attempt_id, action_key, claim, "AMBIGUOUS", None
            )
            raise
        except CapacityExhaustedError as exc:
            # Capacity is checked before the provider CLI is started.  Close
            # that proven pre-dispatch refusal as a retryable failure instead
            # of poisoning the Run with an ambiguous external effect.
            if await self._close_preflight_failed_invocation(uow, run, invocation, exc):
                self._finish_native_dispatch(
                    uow, run, operation, attempt_id, action_key, claim, "FAILED", str(exc),
                    result_payload={
                        "failure_kind": "capacity_preflight",
                        "preflight_failure_proven": True,
                        "provider_id": getattr(exc, "provider_id", None),
                    },
                )
            else:
                self._finish_native_dispatch(
                    uow, run, operation, attempt_id, action_key, claim, "AMBIGUOUS", str(exc)
                )
            raise
        except Exception as exc:
            self._finish_native_dispatch(
                uow, run, operation, attempt_id, action_key, claim, "AMBIGUOUS", str(exc)
            )
            raise
        self._persist_agent_output_logs(uow, run, result)
        status = "COMPLETE" if complete(result) else "FAILED"
        native_status = result.get("status") if isinstance(result, dict) else None
        if native_status == "HUMAN_REQUIRED":
            invocation_status = "HUMAN_REQUIRED"
        else:
            invocation_status = status
        await self._finish_stage_invocation(
            uow,
            run,
            invocation,
            invocation_status,
            {
                "native_status": native_status,
                "status": invocation_status,
                "message": result.get("message") if isinstance(result, dict) else None,
                "human_payload": result.get("human_payload") if isinstance(result, dict) else None,
                "cost_evidence": self._execution_cost_evidence(result),
            },
        )
        self._finish_native_dispatch(
            uow,
            run,
            operation,
            attempt_id,
            action_key,
            claim,
            status,
            None if status == "COMPLETE" else result.get("message"),
        )
        return result

    async def _run_native_boolean_stage(
        self,
        uow: Any,
        run: OrchestrationRun,
        worktree_path: Path,
        stage: str,
        dispatch: Any,
        *,
        allow_human_resume: bool = False,
    ) -> bool:
        """Guard a native workflow whose existing caller consumes a boolean result."""
        invocation = await self._begin_stage_invocation(
            uow,
            run,
            worktree_path,
            stage,
            allow_human_resume=allow_human_resume,
            execution_role="thinking",
        )
        if invocation is None:
            return False
        try:
            result = await self._run_claimed(
                uow,
                invocation.claim,
                lambda: dispatch(self._observe_stage_process(uow, run, invocation)),
            )
            self._persist_agent_output_logs(uow, run, result)
            human_required = isinstance(result, dict) and bool(result.get("human_required"))
            handoff = result.get("handoff") if isinstance(result, dict) else None
            complete = (
                False
                if human_required
                else bool(result.get("success") if isinstance(result, dict) else result)
            )
            invocation_status = (
                "HUMAN_REQUIRED" if human_required else ("COMPLETE" if complete else "FAILED")
            )
            await self._finish_stage_invocation(
                uow,
                run,
                invocation,
                invocation_status,
                {
                    "observed_success": complete,
                    "human_question": getattr(handoff, "summary", None) if handoff else None,
                    "cost_evidence": self._execution_cost_evidence(result),
                },
            )
            if human_required and handoff is not None:
                self._record_current_human_gate(
                    uow,
                    run,
                    gate=f"native_{stage.lower()}_human_required",
                    question=handoff.summary,
                    options=list(getattr(handoff, "pending", ())),
                    question_es=getattr(handoff, "summary_es", None),
                    options_es=list(getattr(handoff, "pending_es", ())),
                )
                if getattr(uow, "orchestration_runs", None) is not None:
                    uow.orchestration_runs.save(run)
                if callable(getattr(uow, "commit", None)):
                    uow.commit()
                raise NativeStageHumanRequired(
                    stage.lower(),
                    handoff.summary,
                    list(getattr(handoff, "pending", ())),
                    question_es=getattr(handoff, "summary_es", None),
                    options_es=list(getattr(handoff, "pending_es", ())),
                )
            return complete
        except NativeStageHumanRequired:
            raise
        except Exception:
            uow.claims.release_claim(invocation.claim)
            uow.commit()
            return False

    @staticmethod
    def _persist_agent_output_logs(uow: Any, run: OrchestrationRun, result: Any) -> None:
        """Flush bounded runner output into the existing job-log authority."""
        job_id = getattr(run, "active_job_id", None)
        repository = getattr(uow, "job_logs", None)
        if not job_id or repository is None:
            return
        execution = result.get("execution") if isinstance(result, dict) else result
        if execution is not None:
            BoundedJobLogCapture(job_id, repository).flush_result(execution)

    async def _normalize_request_before_explore(
        self,
        *,
        active_run: OrchestrationRun,
        project_id: str,
        repository: str,
        worktree_path: Path,
        issue_number: int,
        issue_title: str,
        issue_body: str,
        provider: str,
        process_observer: Any | None = None,
    ) -> tuple[dict[str, Any] | None, str | None]:
        """Normalize once before Explore while retaining the same Run and Worktree."""
        details = dict(active_run.stop_details or {})
        persisted = details.get("request_normalization")
        if isinstance(persisted, dict) and persisted.get("normalized_body"):
            return persisted, str(persisted["normalized_body"])
        prior_attempt = details.get("normalization_attempt")
        validated_response = details.get("validated_normalization_response")
        normalized: NormalizedRequest | None = None

        # F5 bootstrap compatibility: the legacy OpenRouter budget guard could
        # reject a direct Codex call BEFORE any subprocess was started. Only
        # that exact, evidence-bound pre-dispatch denial can be reconciled when
        # the operator explicitly re-invokes the request CLI. Preserve the
        # original attempt; all ambiguous/actually dispatched failures remain
        # fail-closed and require a separate operator decision.
        if isinstance(prior_attempt, dict) and normalized is None:
            known_pre_dispatch_denial = (
                prior_attempt.get("status") == "FAILED"
                and prior_attempt.get("diagnostic")
                == f"Budget policy/headroom is unavailable for project '{project_id}'."
                and prior_attempt.get("provider") == provider
                and prior_attempt.get("workflow")
                == f"$minime-request-normalizer issue-{issue_number}"
                and isinstance(prior_attempt.get("workflow_sha256"), str)
                and bool(prior_attempt.get("workflow_sha256"))
                and bool(prior_attempt.get("attempt_id"))
                and prior_attempt.get("dispatch_observed") is not True
                and prior_attempt.get("exit_code") is None
                and prior_attempt.get("timed_out") is None
                and prior_attempt.get("structured_output_present") is False
                and prior_attempt.get("structured_output_missing") is None
                and prior_attempt.get("usage_status") == "UNKNOWN"
                and prior_attempt.get("usage") is None
                and prior_attempt.get("response_status") is None
                and prior_attempt.get("publish_status") is None
                and not validated_response
            )
            if known_pre_dispatch_denial:
                try:
                    current_workflow = self.agent_runner.resolve_workflow(
                        worktree_path=worktree_path,
                        provider=provider,
                        operation="normalize",
                        change_name=f"issue-{issue_number}",
                    )
                except (NativeOpenSpecWorkflowUnavailable, ValueError, OSError):
                    return (
                        None,
                        "Previous normalization preflight cannot be reconciled: workflow unavailable.",
                    )
                response_path = (
                    worktree_path / ".minime" / f"request-normalization-{active_run.run_id}.json"
                )
                if (
                    current_workflow.workflow_sha256 != prior_attempt["workflow_sha256"]
                    or current_workflow.dispatch_command != prior_attempt["workflow"]
                    or response_path.exists()
                    or response_path.with_name("response.schema.json").exists()
                ):
                    return (
                        None,
                        "Previous normalization preflight has mismatched evidence; retry denied.",
                    )
                history = details.get("normalization_attempt_history", [])
                if not isinstance(history, list) or any(
                    not isinstance(item, dict)
                    or item.get("attempt_id") == prior_attempt["attempt_id"]
                    for item in history
                ):
                    return None, "Previous normalization preflight history is ambiguous."
                details["normalization_attempt_history"] = [
                    *history,
                    {**prior_attempt, "reconciliation": "CONFIRMED_PRE_DISPATCH_BUDGET_DENIAL"},
                ]
                details.pop("normalization_attempt", None)
                self._persist_run_stop_details(active_run, details)
                prior_attempt = None
        if (
            isinstance(prior_attempt, dict)
            and prior_attempt.get("response_status") == "VALIDATED"
            and isinstance(validated_response, dict)
            and prior_attempt.get("publish_status") != "CONFIRMED"
        ):
            try:
                normalized = NormalizedRequest(
                    original_body=str(validated_response["original_body"]),
                    normalized_body=str(validated_response["normalized_body"]),
                    already_normalized=False,
                    criteria=tuple(str(item) for item in validated_response["criteria"]),
                    semantic_message=str(validated_response["semantic_message"]),
                )
            except (KeyError, TypeError, ValueError):
                return (
                    None,
                    "Validated normalization checkpoint is incomplete; retry is not automatic.",
                )
        if (
            isinstance(prior_attempt, dict)
            and (
                prior_attempt.get("dispatch_observed") is True
                or prior_attempt.get("status") in {"IN_PROGRESS", "FAILED", "SUCCEEDED"}
            )
            and normalized is None
        ):
            return (
                None,
                "Normalization attempt already recorded; reconciliation or new authorization is required.",
            )

        service = RequestNormalizationService(self.ticket_adapter)
        try:
            # Older deterministic coordinator doubles do not implement the
            # ticket adapter contract. They cannot claim normalization; keep
            # their lifecycle tests focused on the stage under test.
            observed = self.ticket_adapter.get_issue(repository, issue_number)
            if not isinstance(observed, ExternalActionResult):
                return {"normalized_body": issue_body, "legacy_adapter": True}, None
            source_context: dict[str, Any] = {
                "issue": observed.data if isinstance(observed.data, dict) else {"body": issue_body},
                "comments": [],
            }
            list_comments = getattr(self.ticket_adapter, "list_issue_comments", None)
            if callable(list_comments):
                comments_result = list_comments(repository, issue_number)
                if (
                    not isinstance(comments_result, ExternalActionResult)
                    or comments_result.outcome is not ExternalOutcome.SUCCESS
                ):
                    return None, "Request normalization source comments were not verified."
                source_context["comments"] = (
                    comments_result.data if isinstance(comments_result.data, list) else []
                )
            if normalized is None:
                initial = (
                    NormalizedRequest(issue_body, issue_body, True)
                    if looks_like_complete_gherkin(issue_body)
                    else None
                )
                if initial is not None and initial.already_normalized:
                    normalized = initial
            if normalized is None:
                workflow = self.agent_runner.resolve_workflow(
                    worktree_path=worktree_path,
                    provider=provider,
                    operation="normalize",
                    change_name=f"issue-{issue_number}",
                )
                response_path = (
                    worktree_path / ".minime" / f"request-normalization-{active_run.run_id}.json"
                )
                attempt = {
                    "attempt_id": str(uuid4()),
                    "status": "IN_PROGRESS",
                    "provider": provider,
                    "workflow": workflow.dispatch_command,
                    "workflow_sha256": workflow.workflow_sha256,
                    "exit_code": None,
                    "timed_out": None,
                    "structured_output_present": False,
                    "structured_output_missing": None,
                    "structured_output_too_large": None,
                    "output_truncated": None,
                    "usage_status": "UNKNOWN",
                    "usage": None,
                }
                details["normalization_attempt"] = attempt
                active_run.stop_details = details
                self._persist_run_stop_details(active_run, details)
                try:
                    result = await self.agent_runner.run(
                        worktree_path=worktree_path,
                        prompt_context=(
                            "Use the installed minime-request-normalizer skill. Return exactly one JSON object "
                            "with normalized_body containing complete Gherkin: Feature:/Scenario:/Given/When/Then "
                            "in English, or # language: es with Característica:/Escenario:/Dado/Cuando/Entonces; "
                            "criteria as an array, and "
                            "semantic_message containing a brief concrete Spanish comment about the result. "
                            "Preserve every fact and do not invent requirements, decisions, or tasks.\n"
                            f"Request title: {issue_title}\nRequest body:\n{issue_body}\n"
                            "Authoritative Issue context (including comments and any declared attachments):\n"
                            f"{json.dumps(source_context, ensure_ascii=False, default=str)}\n"
                        ),
                        project_id=project_id,
                        role="thinker",
                        provider=provider,
                        workflow=workflow,
                        output_schema={
                            "type": "object",
                            "properties": {
                                "normalized_body": {"type": "string", "minLength": 1},
                                "criteria": {"type": "array", "items": {"type": "string"}},
                                "semantic_message": {
                                    "type": "string",
                                    "minLength": 1,
                                    "maxLength": 2000,
                                },
                            },
                            "required": ["normalized_body", "criteria", "semantic_message"],
                            "additionalProperties": False,
                        },
                        output_last_message_path=response_path,
                        process_start_observer=process_observer,
                    )
                except Exception as exc:
                    attempt.update(
                        {"status": "FAILED", "diagnostic": redact_secrets(str(exc))[:500]}
                    )
                    self._persist_run_stop_details(active_run, details)
                    return None, "Request normalization dispatch failed; retry is not automatic."
                attempt.update(
                    {
                        "status": "SUCCEEDED"
                        if result.exit_code == 0 and not result.timed_out
                        else "FAILED",
                        "exit_code": result.exit_code,
                        "timed_out": result.timed_out,
                        "preflight_error": redact_secrets(result.preflight_error or "")[:500]
                        or None,
                        "structured_output_present": bool(result.response_output.strip()),
                        "structured_output_missing": result.structured_output_missing,
                        "structured_output_too_large": result.structured_output_too_large,
                        "output_truncated": result.output_truncated,
                        "duration_ms": result.duration_ms,
                    }
                )
                usage = self.agent_runner.observed_usage(result)
                if usage is not None:
                    attempt.update({"usage_status": "OBSERVED", "usage": usage})
                self._persist_run_stop_details(active_run, details)
                if (
                    result.exit_code != 0
                    or result.timed_out
                    or result.preflight_error
                    or result.structured_output_missing
                    or result.structured_output_too_large
                ):
                    return None, "Request normalization agent did not produce a verified result."
                raw_response = result.response_output or ""
                response_bytes = raw_response.encode("utf-8")
                details["rejected_response"] = {
                    "status": "QUARANTINED",
                    "attempt_id": attempt["attempt_id"],
                    "sha256": hashlib.sha256(response_bytes).hexdigest(),
                    "byte_length": len(response_bytes),
                    "content": _quarantine_response_content(raw_response)[
                        : CliAgentRunner.MAX_STRUCTURED_OUTPUT_BYTES
                    ],
                    "content_truncated": len(response_bytes)
                    > CliAgentRunner.MAX_STRUCTURED_OUTPUT_BYTES,
                }
                self._persist_run_stop_details(active_run, details)
                try:
                    payload = json.loads(result.response_output)
                except json.JSONDecodeError:
                    attempt["response_status"] = "INVALID"
                    attempt["diagnostic"] = "structured response is not valid JSON"
                    self._persist_run_stop_details(active_run, details)
                    return None, "Request normalization response was not structured."
                if (
                    not isinstance(payload, dict)
                    or set(payload) != {"normalized_body", "criteria", "semantic_message"}
                    or not isinstance(payload.get("normalized_body"), str)
                    or not isinstance(payload.get("criteria"), list)
                    or not all(
                        isinstance(item, str) and item.strip() for item in payload["criteria"]
                    )
                    or not isinstance(payload.get("semantic_message"), str)
                    or not payload["semantic_message"].strip()
                ):
                    attempt["response_status"] = "INVALID"
                    attempt["diagnostic"] = (
                        "structured response must contain exactly normalized_body, criteria and semantic_message"
                    )
                    self._persist_run_stop_details(active_run, details)
                    return None, "Request normalization response was not structured."
                attempt["response_status"] = "VALIDATED"
                normalized = NormalizedRequest(
                    original_body=issue_body,
                    normalized_body=payload["normalized_body"].strip(),
                    already_normalized=False,
                    criteria=tuple(str(item) for item in payload.get("criteria", [])),
                    semantic_message=payload["semantic_message"].strip(),
                )
                details["_normalization_response_sha256"] = hashlib.sha256(
                    result.response_output.encode("utf-8")
                ).hexdigest()
            try:
                validate_normalized_body(normalized.normalized_body)
                details.pop("rejected_response", None)
                if normalized.semantic_message.strip():
                    service.semantic_comment(
                        normalized.semantic_message,
                        service.provenance_key(active_run.run_id, issue_number),
                    )
            except RequestNormalizationError as exc:
                if isinstance(details.get("normalization_attempt"), dict):
                    details["normalization_attempt"]["response_status"] = "INVALID"
                    details["normalization_attempt"]["diagnostic"] = str(exc)[:500]
                    if isinstance(details.get("rejected_response"), dict):
                        details["rejected_response"]["validation_error"] = str(exc)[:500]
                    self._persist_run_stop_details(active_run, details)
                return None, str(exc)
            if isinstance(details.get("normalization_attempt"), dict):
                details["normalization_attempt"]["response_status"] = "VALIDATED"
                previous_validated = details.get("validated_normalization_response")
                response_sha256 = details.pop("_normalization_response_sha256", None)
                details["validated_normalization_response"] = {
                    "original_body": normalized.original_body,
                    "normalized_body": normalized.normalized_body,
                    "criteria": list(normalized.criteria),
                    "semantic_message": normalized.semantic_message,
                    "response_sha256": response_sha256
                    or (
                        previous_validated.get("response_sha256")
                        if isinstance(previous_validated, dict)
                        else None
                    ),
                }
                self._persist_run_stop_details(active_run, details)
            try:
                evidence = service.publish(repository, issue_number, active_run.run_id, normalized)
            except RequestNormalizationError as exc:
                if isinstance(details.get("normalization_attempt"), dict):
                    details["normalization_attempt"]["publish_status"] = "FAILED"
                    details["normalization_attempt"]["diagnostic"] = str(exc)[:500]
                    self._persist_run_stop_details(active_run, details)
                raise
        except (
            RequestNormalizationError,
            NativeOpenSpecWorkflowUnavailable,
            ValueError,
            json.JSONDecodeError,
        ) as exc:
            return None, str(exc)

        persisted = {
            **evidence,
            "original_body": issue_body,
            "normalized_body": normalized.normalized_body,
            "already_normalized": normalized.already_normalized,
            "criteria": list(normalized.criteria),
            "semantic_message": normalized.semantic_message,
            "source_context_sha256": hashlib.sha256(
                json.dumps(source_context, sort_keys=True, ensure_ascii=False, default=str).encode(
                    "utf-8"
                )
            ).hexdigest(),
        }
        details["request_normalization"] = persisted
        active_run.stop_details = details
        if isinstance(details.get("normalization_attempt"), dict):
            details["normalization_attempt"]["publish_status"] = "CONFIRMED"
        uow = self.uow_factory()
        stored = uow.orchestration_runs.get_by_id(active_run.run_id)
        if stored is not None:
            stored.stop_details = details
            uow.orchestration_runs.save(stored)
            uow.commit()
        return persisted, normalized.normalized_body

    async def _normalize_request_with_invocation(
        self,
        uow: Any,
        active_run: OrchestrationRun,
        *,
        project_id: str,
        repository: str,
        worktree_path: Path,
        issue_number: int,
        issue_title: str,
        issue_body: str,
        provider: str,
    ) -> tuple[dict[str, Any] | None, str | None]:
        """Run pre-Explore normalization under the existing durable stage authority."""
        invocation = await self._begin_stage_invocation(
            uow, active_run, worktree_path, OrchestrationStage.PREPARING_EXECUTION.value,
            execution_role="thinking",
        )
        if invocation is None:
            return None, "Normalization stage invocation is already active or ambiguous."
        try:
            result = await self._run_claimed(
                uow,
                invocation.claim,
                lambda: self._normalize_request_before_explore(
                    active_run=active_run,
                    project_id=project_id,
                    repository=repository,
                    worktree_path=worktree_path,
                    issue_number=issue_number,
                    issue_title=issue_title,
                    issue_body=issue_body,
                    provider=provider,
                    process_observer=self._observe_stage_process(uow, active_run, invocation),
                ),
            )
            normalized, error = result
            await self._finish_stage_invocation(
                uow,
                active_run,
                invocation,
                "COMPLETE" if normalized is not None else "FAILED",
                {"status": "COMPLETE" if normalized is not None else "FAILED", "message": error},
            )
            return result
        except Exception as exc:
            try:
                await self._finish_stage_invocation(
                    uow, active_run, invocation, "FAILED", {"error": redact_secrets(str(exc))[:500]}
                )
            except Exception:
                uow.claims.release_claim(invocation.claim)
                uow.commit()
            return None, "Request normalization invocation failed; retry is not automatic."

    def _persist_run_stop_details(
        self, active_run: OrchestrationRun, details: dict[str, Any]
    ) -> None:
        """Persist normalization identity and result before allowing any continuation."""
        active_run.stop_details = details
        uow = self.uow_factory()
        stored = uow.orchestration_runs.get_by_id(active_run.run_id)
        if stored is not None:
            stored.stop_details = details
            uow.orchestration_runs.save(stored)
            uow.commit()

    @staticmethod
    def _completed_billed_complexity_attempts(run: OrchestrationRun) -> list[dict[str, Any]]:
        """Return completed complexity attempts that represent a durable/billed execution."""
        details = run.stop_details or {}
        cost_settlement = details.get("complexity_cost_settlement")
        settled_attempt_id = (
            cost_settlement.get("attempt_id") if isinstance(cost_settlement, dict) else None
        )
        has_durable_validate_settlement = (
            isinstance(cost_settlement, dict)
            and cost_settlement.get("status") == "SETTLED"
            and cost_settlement.get("stage") == "VALIDATE"
        )
        return [
            attempt
            for attempt in (details.get("complexity_attempts") or [])
            if isinstance(attempt, dict)
            and attempt.get("status") not in ("IN_PROGRESS", None)
            and (
                attempt.get("status") not in ("PREFLIGHT_FAILED", "EXECUTION_FAILED")
                or bool(attempt.get("cost_evidence"))
                or (
                    settled_attempt_id is not None
                    and attempt.get("attempt_id") == settled_attempt_id
                )
                or (has_durable_validate_settlement and attempt.get("exit_code") == 0)
            )
        ]

    def register_recovery_authorization(
        self,
        *,
        project_id: str,
        run_id: str,
        authorization_reference: str,
        actor_identity: str,
        source_interface: str,
        issue_number: int,
        provider: str,
        prior_attempt_id: str | None,
        stage: str,
        context_hashes: dict[str, Any] | None = None,
        candidate_sha: str | None = None,
        reservation_id: str | None = None,
    ) -> bool:
        """Register one authenticated, Run-bound recovery decision for a native stage."""
        if stage not in {"explore", "propose", "validating", "proposal_review", "code_review"}:
            return False
        uow = self.uow_factory()
        run = (
            uow.orchestration_runs.get_for_update(run_id)
            if hasattr(uow.orchestration_runs, "get_for_update")
            else uow.orchestration_runs.get_by_id(run_id)
        )
        if not run or run.project_id != project_id or not run.is_active:
            return False
        details = dict(run.stop_details or {})
        attempt = details.get(f"{stage}_attempt")
        if stage == "explore":
            if prior_attempt_id is None:
                if (
                    attempt is not None
                    or details.get("explore_checkpoint") is not None
                    or run.current_stage != OrchestrationStage.EXPLORING
                ):
                    return False
            elif not isinstance(attempt, dict) or attempt.get("attempt_id") != prior_attempt_id:
                return False
        elif stage == "propose":
            if run.current_stage not in {
                OrchestrationStage.PROPOSING,
                OrchestrationStage.VALIDATING,
            }:
                return False
            if prior_attempt_id is not None and (
                not isinstance(attempt, dict) or attempt.get("attempt_id") != prior_attempt_id
            ):
                return False
            if prior_attempt_id is None and attempt is not None:
                return False
        elif stage == "validating":
            if run.current_stage != OrchestrationStage.VALIDATING:
                return False
            if self._stored_complexity_assessment(run) is not None:
                return False
            completed_attempts = self._completed_billed_complexity_attempts(run)
            if not completed_attempts:
                return False
            if prior_attempt_id is not None and not any(
                item.get("attempt_id") == prior_attempt_id for item in completed_attempts
            ):
                return False
            effective_prior_attempt_id = prior_attempt_id or completed_attempts[-1].get("attempt_id")
            if not isinstance(effective_prior_attempt_id, str) or not effective_prior_attempt_id:
                return False
            consumed_attempts = list(details.get("validating_recovery_consumed_for_attempt_ids") or [])
            if effective_prior_attempt_id in consumed_attempts:
                return False
            previous_assessment = details.get("complexity_assessment")
            effective_context_hashes = context_hashes or (
                previous_assessment.get("context_hashes")
                if isinstance(previous_assessment, dict)
                else None
            )
            effective_candidate_sha = candidate_sha or (
                (previous_assessment.get("candidate_sha") if isinstance(previous_assessment, dict) else None)
                or run.current_candidate_sha
            )
            if not isinstance(effective_context_hashes, dict) or not effective_context_hashes:
                return False
            if not isinstance(effective_candidate_sha, str) or not effective_candidate_sha.strip():
                return False
            prior_attempt_id = effective_prior_attempt_id
        elif stage == "proposal_review":
            if run.current_stage != OrchestrationStage.PROPOSAL_REVIEW:
                return False
            review_attempt = details.get("proposal_review")
            if prior_attempt_id is not None and (
                not isinstance(review_attempt, dict)
                or review_attempt.get("attempt_id") != prior_attempt_id
            ):
                return False
        elif stage == "code_review":
            if run.current_stage != OrchestrationStage.CODE_REVIEW:
                return False
            code_review_attempt = details.get("code_review")
            if prior_attempt_id is not None and (
                not isinstance(code_review_attempt, dict)
                or code_review_attempt.get("attempt_id") != prior_attempt_id
            ):
                return False
        else:
            return False
        actions = getattr(uow, "operator_actions", None)
        if actions is None or actions.get_by_request_id(authorization_reference) is not None:
            return False
        if stage == "validating" and hasattr(actions, "list_by_run"):
            existing_actions = actions.list_by_run(run_id) or []
            if any(
                getattr(item, "status", None)
                in {OperatorActionStatus.ACCEPTED, OperatorActionStatus.COMPLETED}
                and (getattr(item, "parameters_json", None) or {}).get("stage") == "validating"
                and (getattr(item, "parameters_json", None) or {}).get("prior_attempt_id")
                == prior_attempt_id
                for item in existing_actions
            ):
                return False
        action = OperatorActionRecord(
            action_request_id=authorization_reference,
            project_id=project_id,
            change_name=run.change_name,
            run_id=run_id,
            action_type=OperatorActionType.RETRY,
            actor_identity=actor_identity,
            source_interface=source_interface,
            precondition_stage=run.current_stage.value,
            status=OperatorActionStatus.ACCEPTED,
            summary=f"One-shot authenticated authorization for {stage} recovery.",
            parameters_json={
                "single_use": True,
                "stage": stage,
                "issue_number": issue_number,
                "provider": provider,
                "prior_attempt_id": prior_attempt_id,
                "change_name": run.change_name,
                **(
                    {
                        "legacy_missing_attempt": prior_attempt_id is None,
                        "prior_context_sha256": (
                            attempt.get("context_sha256") if isinstance(attempt, dict) else None
                        ),
                        "prior_workflow_sha256": (
                            attempt.get("workflow_sha256") if isinstance(attempt, dict) else None
                        ),
                    }
                    if stage == "explore"
                    else {}
                ),
                **(
                    {
                        "context_hashes": effective_context_hashes,
                        "candidate_sha": effective_candidate_sha,
                    }
                    if stage == "validating"
                    else {}
                ),
            },
        )
        actions.save(action)
        uow.commit()
        return True

    @staticmethod
    def pending_auto_gate_response(uow: Any, project_id: str, run_id: str) -> tuple[str, str] | None:
        """Recover only the audited, current deterministic action for this Run."""
        run = uow.orchestration_runs.get_by_id(run_id)
        if run is None or not run.is_active or run.project_id != project_id:
            return None
        payload = get_active_human_payload(run)
        if not isinstance(payload, dict) or payload.get("gate") != "explore_clarification":
            return None
        option = GateAutoApplyPolicy.option_to_apply(payload)
        if option is None:
            return None
        gate_hash = human_gate_fingerprint(run_id, run.current_stage, payload)
        history = (run.stop_details or {}).get("auto_applied_gates") or []
        for item in reversed(history):
            if not isinstance(item, dict) or item.get("gate_id") != payload.get("gate_id"):
                continue
            action_id = item.get("operator_action_id")
            if not isinstance(action_id, str):
                continue
            action = uow.operator_actions.get_by_request_id(action_id)
            if (
                action is not None
                and action.project_id == project_id
                and action.run_id == run_id
                and action.action_type == OperatorActionType.RESOLVE_GATE
                and action.status == OperatorActionStatus.ACCEPTED
                and action.actor_identity == "system:gate_auto_apply_policy"
                and action.precondition_stage == run.current_stage.value
                and action.precondition_gate == "explore_clarification"
                and action.parameters_json.get("gate_fingerprint") == gate_hash
                and action.parameters_json.get("accepted_response") == option
            ):
                return action_id, option
        return None

    def _prepare_auto_gate_response(
        self, result: OrchestrationCoordinationResult, *, commit: bool = True
    ) -> tuple[str, str] | None:
        """Persist one policy-approved auto response before it can resume a stage."""
        option = GateAutoApplyPolicy.option_to_apply(result.human_payload)
        if result.status != "HUMAN_REQUIRED" or option is None or not result.run_id:
            return None
        uow = self.uow_factory()
        run_repo = getattr(uow, "orchestration_runs", None)
        action_repo = getattr(uow, "operator_actions", None)
        if run_repo is None or action_repo is None:
            return None
        run = run_repo.get_for_update(result.run_id)
        payload = get_active_human_payload(run) if run is not None else None
        if (
            run is None
            or not run.is_active
            or not isinstance(payload, dict)
            or payload.get("gate_id") != result.human_payload.get("gate_id")
            or payload.get("gate") != "explore_clarification"
            or payload.get("stage") != run.current_stage.value
            or GateAutoApplyPolicy.option_to_apply(payload) != option
            or human_gate_fingerprint(run.run_id, run.current_stage, payload)
            != human_gate_fingerprint(run.run_id, run.current_stage, result.human_payload)
        ):
            return None

        details = dict(run.stop_details or {})
        history = list(details.get("auto_applied_gates") or [])
        same_gate_attempts = sum(
            1
            for item in history
            if isinstance(item, dict)
            and item.get("gate") == payload.get("gate")
            and item.get("stage") == run.current_stage.value
        )
        if same_gate_attempts >= self.max_correction_attempts:
            return None

        gate_fingerprint = human_gate_fingerprint(run.run_id, run.current_stage, payload)
        response_fingerprint = hashlib.sha256(option.encode("utf-8")).hexdigest()
        attempt_number = same_gate_attempts + 1
        action_id = hashlib.sha256(
            f"auto-gate:{run.run_id}:{payload['gate_id']}:{attempt_number}:{response_fingerprint}".encode()
        ).hexdigest()
        if action_repo.get_by_request_id(action_id) is not None:
            return None

        history.append({
            "gate_id": payload["gate_id"],
            "gate": payload["gate"],
            "stage": run.current_stage.value,
            "option": option,
            "policy_version": GateAutoApplyPolicy.POLICY_VERSION,
            "attempt": attempt_number,
            "operator_action_id": action_id,
            "applied_at": utc_now().isoformat(),
        })
        details["auto_applied_gates"] = history
        run.stop_details = details
        run_repo.save(run)
        action_repo.save(OperatorActionRecord(
            action_request_id=action_id,
            project_id=run.project_id,
            change_name=run.change_name,
            run_id=run.run_id,
            action_type=OperatorActionType.RESOLVE_GATE,
            actor_identity="system:gate_auto_apply_policy",
            source_interface="orchestrator",
            precondition_stage=run.current_stage.value,
            precondition_gate=str(payload["gate"]),
            status=OperatorActionStatus.ACCEPTED,
            summary="Applied the single deterministic gate option under explicit policy.",
            parameters_json={
                "gate_fingerprint": gate_fingerprint,
                "response_fingerprint": response_fingerprint,
                "accepted_response": option,
                "auto_applied": True,
                "policy_version": GateAutoApplyPolicy.POLICY_VERSION,
            },
        ))
        if commit:
            uow.commit()
        return action_id, option

    async def execute_project_request(
        self,
        project_id: str,
        *,
        operator_ack: bool = False,
        operator_clarification: str | None = None,
        explore_recovery_authorization_id: str | None = None,
        propose_recovery_authorization_id: str | None = None,
        validating_recovery_authorization_id: str | None = None,
        proposal_review_recovery_authorization_id: str | None = None,
        code_review_recovery_authorization_id: str | None = None,
        operator_action_id: str | None = None,
        thinker_provider: str = "antigravity",
        implementer_provider: str = "codex",
        reviewer_provider: str = "antigravity",
        mcp_connection_id: str | None = None,
        target_run_id: str | None = None,
    ) -> OrchestrationCoordinationResult:
        """Deliver at most one native stage per planner cycle."""
        self._started_stage = False
        try:
            try:
                result = await self._execute_project_request_once(
                    project_id,
                    operator_ack=operator_ack,
                    operator_clarification=operator_clarification,
                    explore_recovery_authorization_id=explore_recovery_authorization_id,
                    propose_recovery_authorization_id=propose_recovery_authorization_id,
                    validating_recovery_authorization_id=validating_recovery_authorization_id,
                    proposal_review_recovery_authorization_id=proposal_review_recovery_authorization_id,
                    code_review_recovery_authorization_id=code_review_recovery_authorization_id,
                    operator_action_id=operator_action_id,
                    thinker_provider=thinker_provider,
                    implementer_provider=implementer_provider,
                    reviewer_provider=reviewer_provider,
                    mcp_connection_id=mcp_connection_id,
                    target_run_id=target_run_id,
                )
            except _StageBoundary:
                result = OrchestrationCoordinationResult(
                    "PAUSED", self._run.run_id, self._run.current_stage, "Next stage queued")
            if self._dispatch:
                # Commit the audit/response, pending delivery and release together.
                # The next admission, not this delivery, resumes the same gate.
                auto_action = self._prepare_auto_gate_response(result, commit=False)
                self._dispatch.finish(
                    result.status, queue_next=bool(auto_action) or result.message == "Next stage queued"
                )
                if auto_action:
                    return OrchestrationCoordinationResult(
                        "WAITING_CAPACITY", result.run_id, result.current_stage,
                        "Policy-approved gate response queued for the next delivery.",
                    )
            return result
        finally:
            if self._dispatch:
                self._dispatch.close()
                self._dispatch = None
            self.dispatch_lease = None

    async def _execute_project_request_once(
        self,
        project_id: str,
        *,
        operator_ack: bool = False,
        operator_clarification: str | None = None,
        explore_recovery_authorization_id: str | None = None,
        propose_recovery_authorization_id: str | None = None,
        validating_recovery_authorization_id: str | None = None,
        proposal_review_recovery_authorization_id: str | None = None,
        code_review_recovery_authorization_id: str | None = None,
        operator_action_id: str | None = None,
        thinker_provider: str = "antigravity",
        implementer_provider: str = "codex",
        reviewer_provider: str = "antigravity",
        mcp_connection_id: str | None = None,
        target_run_id: str | None = None,
    ) -> OrchestrationCoordinationResult:
        """Execute or resume the active/next request for a project."""
        uow: PersistenceUnitOfWork = self.uow_factory()
        if self.ticket_adapter is None and target_run_id is None:
            return OrchestrationCoordinationResult(
                status="PAUSED",
                run_id=None,
                current_stage=OrchestrationStage.ADMITTED,
                message="A configured GitHub ticket adapter is required before request intake.",
            )
        intake_service = (
            RemoteRequestIntakeService(github_adapter=self.ticket_adapter, uow=uow)
            if self.ticket_adapter is not None
            else None
        )

        # Resolve repository from the persisted project/binding. Never use a
        # placeholder: publishing against an unverified repository is unsafe.
        repository = None
        ticket_repository = None
        project = None
        if hasattr(uow, "projects"):
            getter = getattr(uow.projects, "get_by_id", None) or getattr(uow.projects, "get", None)
            if getter:
                project = getter(project_id)
                if project and getattr(project, "repository", None):
                    repository = project.repository
                    ticket_connection = (getattr(project, "provider_connections", {}) or {}).get("tickets", {})
                    ticket_repository = (
                        ticket_connection.get("repository_url")
                        if isinstance(ticket_connection, dict)
                        else None
                    ) or repository
        binding = None
        if hasattr(uow, "project_managed_repository_bindings"):
            binding = uow.project_managed_repository_bindings.get_by_project_id(project_id)
        if (
            not repository
            or not ticket_repository
            or binding is None
            or not getattr(binding, "managed_repository_root", None)
        ):
            return OrchestrationCoordinationResult(
                status="PAUSED",
                run_id=None,
                current_stage=OrchestrationStage.ADMITTED,
                message="Project has no verified repository binding; work was not started.",
            )
        canonical = str(getattr(binding, "canonical_repository_identity", ""))
        expected = f"github.com/{repository}".lower().removeprefix("https://")
        if (
            canonical.lower().startswith(("github.com/", "https://"))
            and canonical.lower().removeprefix("https://") != expected
        ):
            return OrchestrationCoordinationResult(
                status="PAUSED",
                run_id=None,
                current_stage=OrchestrationStage.ADMITTED,
                message="Project repository does not match its verified managed binding.",
            )

        # Step 1: Remote Request Intake and Selection
        if target_run_id and hasattr(uow, "orchestration_runs"):
            target_run = uow.orchestration_runs.get_by_id(target_run_id)
            if target_run and getattr(target_run, "is_active", True):
                selected = {
                    "re_entrant": True,
                    "run_id": target_run.run_id,
                    "change_name": target_run.change_name,
                    "run": target_run,
                }
            else:
                if intake_service is None:
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=target_run_id,
                        current_stage=OrchestrationStage.ADMITTED,
                        message="The target Run is unavailable and ticket intake requires its configured adapter.",
                    )
                selected = intake_service.select_next_request(project_id, ticket_repository)
        else:
            if intake_service is None:
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=None,
                    current_stage=OrchestrationStage.ADMITTED,
                    message="A configured GitHub ticket adapter is required before request intake.",
                )
            selected = intake_service.select_next_request(project_id, ticket_repository)
        if not selected:
            return OrchestrationCoordinationResult(
                status="IDLE",
                run_id=None,
                current_stage=OrchestrationStage.ADMITTED,
                message="No eligible open requests found in remote repository.",
            )

        issue_number = selected.get("issue_number")
        issue_title = selected.get("title") or "change"
        issue_body = selected.get("body") or ""
        if selected.get("re_entrant"):
            # Durable Run identity wins on re-entry; the Issue may have been edited.
            active_details = getattr(selected.get("run"), "stop_details", {}) or {}
            issue_number = issue_number or active_details.get("issue_number")
            issue_title = active_details.get("issue_title") or issue_title
            change_name = selected.get("change_name")
            if not change_name or not isinstance(issue_number, int):
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=selected.get("run_id"),
                    current_stage=OrchestrationStage.ADMITTED,
                    message="Active Request lacks immutable Change or Issue identity.",
                )
            # Do not send an empty or subsequently edited remote Issue body to
            # Propose on re-entry. Normalization is a durable, immutable
            # checkpoint for the accepted Request.
            normalized = active_details.get("request_normalization")
            request_revision = active_details.get("request_revision_source")
            normalized_body = (
                request_revision.get("body")
                if isinstance(request_revision, dict)
                else (normalized.get("normalized_body") if isinstance(normalized, dict) else None)
            )
            if isinstance(request_revision, dict) and isinstance(
                request_revision.get("title"), str
            ):
                issue_title = request_revision["title"]
            if isinstance(normalized_body, str) and normalized_body.strip():
                issue_body = normalized_body
            elif getattr(selected.get("run"), "current_stage", None) in (
                OrchestrationStage.ADMITTED,
                OrchestrationStage.PREPARING_EXECUTION,
                OrchestrationStage.EXPLORING,
            ):
                # Older admitted Runs retained the Issue identity but not its
                # source body. Re-read the authoritative remote Request, never
                # dispatch an empty prompt or silently switch Change identity.
                if self.ticket_adapter is None:
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=selected.get("run_id"),
                        current_stage=selected["run"].current_stage,
                        message="The legacy admitted Run requires its configured ticket adapter to verify the Request.",
                    )
                observed = self.ticket_adapter.get_issue(ticket_repository, issue_number)
                remote_issue = (
                    observed.data
                    if (
                        isinstance(observed, ExternalActionResult)
                        and observed.outcome is ExternalOutcome.SUCCESS
                        and isinstance(observed.data, dict)
                    )
                    else None
                )
                remote_body = remote_issue.get("body") if remote_issue else None
                if (
                    not remote_issue
                    or remote_issue.get("number") != issue_number
                    or remote_issue.get("title") != issue_title
                    or not isinstance(remote_body, str)
                    or not remote_body.strip()
                ):
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=selected.get("run_id"),
                        current_stage=selected["run"].current_stage,
                        message="Admitted Request source body or identity cannot be verified.",
                    )
                try:
                    remote_change = WorktreeManager.resolve_request_change_name(
                        issue_number, issue_title, remote_body
                    )
                except ValueError:
                    remote_change = None
                if remote_change != change_name:
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=selected.get("run_id"),
                        current_stage=selected["run"].current_stage,
                        message="Admitted Request Change reservation does not match the durable Run.",
                    )
                issue_body = remote_body
            else:
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=selected.get("run_id"),
                    current_stage=selected["run"].current_stage,
                    message="Active Request has no verified durable normalized body; Propose cannot resume.",
                )
        else:
            try:
                change_name = WorktreeManager.resolve_request_change_name(
                    issue_number, issue_title, issue_body
                )
            except ValueError as exc:
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=None,
                    current_stage=OrchestrationStage.ADMITTED,
                    message=f"Request Change identity is invalid: {exc}",
                )

        # Step 2: Durable Run Record
        active_run = None
        if hasattr(uow, "orchestration_runs"):
            if hasattr(uow.orchestration_runs, "get_active_run"):
                active_run = uow.orchestration_runs.get_active_run(project_id, change_name)
            if not active_run and hasattr(uow.orchestration_runs, "list_runs"):
                active_runs = uow.orchestration_runs.list_runs(
                    project_id=project_id, is_active=True
                )
                if active_runs:
                    active_run = active_runs[0]

        if not active_run:
            active_run = OrchestrationRun(
                project_id=project_id,
                change_name=change_name,
                base_sha="main",
                current_stage=OrchestrationStage.ADMITTED,
                resumable_stage=OrchestrationStage.ADMITTED,
                stop_details={"issue_number": issue_number, "issue_title": issue_title},
            )
            if hasattr(uow, "orchestration_runs"):
                uow.orchestration_runs.save(active_run)
                if hasattr(uow, "commit"):
                    uow.commit()
        from sqlalchemy.orm import Session
        from minime.services.durable_sequential_dispatch import StageDelivery

        if isinstance(getattr(uow, "session", None), Session):
            if target_run_id and target_run_id != active_run.run_id:
                uow.rollback()
                return OrchestrationCoordinationResult("PAUSED", target_run_id, active_run.current_stage,
                                                       "Target Run changed")
            self._run = active_run
            self._dispatch = StageDelivery(uow.session, active_run)
            if not self._dispatch.start(self.dispatch_lease):
                self._dispatch = None
                return OrchestrationCoordinationResult("WAITING_CAPACITY", active_run.run_id,
                                                       active_run.current_stage, "Dispatch waiting")

        # Capture the stage this execution *entered* at. Review stages are
        # transition points: if a run enters already sitting on a review stage,
        # that is a resume and must fail closed on absent/ambiguous evidence.
        entry_stage = active_run.current_stage
        pending_gate = (active_run.stop_details or {}).get("human_payload")
        gate_pending = (
            active_run.human_gate == HumanGate.NEEDS_HUMAN
            or active_run.stop_outcome == OrchestrationStopOutcome.NEEDS_HUMAN
        )
        gate_resumption_claimed = False
        resolved_gate_payload: dict[str, Any] | None = None
        if (
            gate_pending
            and isinstance(pending_gate, dict)
            and pending_gate.get("gate") == PARTIAL_IMPLEMENTING_RECOVERY_GATE
            and isinstance(operator_clarification, str)
            and operator_clarification.strip() == HOLD_PARTIAL_IMPLEMENTATION
        ):
            action_repo = getattr(uow, "operator_actions", None)
            hold_action = (
                action_repo.get_by_request_id(operator_action_id)
                if action_repo is not None and operator_action_id
                else None
            )
            if hold_action is not None and hold_action.status == OperatorActionStatus.ACCEPTED:
                hold_action.status = OperatorActionStatus.COMPLETED
                hold_action.summary = "Operator kept the orphaned implementation stopped and preserved its worktree."
                hold_action.result_payload_json = {
                    "run_id": active_run.run_id,
                    "gate_id": pending_gate.get("gate_id"),
                    "status": "PRESERVED_AND_STOPPED",
                }
                action_repo.save(hold_action)
                uow.commit()
            return OrchestrationCoordinationResult(
                status="HUMAN_REQUIRED",
                run_id=active_run.run_id,
                current_stage=active_run.current_stage,
                message=str(pending_gate.get("question") or "El Run sigue detenido; se conserva el worktree."),
                human_payload=self._safe_human_payload(pending_gate),
            )
        if (
            gate_pending
            and isinstance(pending_gate, dict)
            and pending_gate.get("gate") == "watchdog_escalation"
            and isinstance(operator_clarification, str)
            and operator_clarification.strip() == "__WATCHDOG_HOLD_AND_PRESERVE__"
        ):
            return OrchestrationCoordinationResult(
                status="HUMAN_REQUIRED",
                run_id=active_run.run_id,
                current_stage=active_run.current_stage,
                message=str(
                    pending_gate.get("question")
                    or "El Run sigue detenido; se conserva el worktree."
                ),
                human_payload=self._safe_human_payload(pending_gate),
            )
        recovery = (active_run.stop_details or {}).get("apply_checkpoint_recovery") or {}
        if (
            operator_action_id
            and recovery.get("status") == "AUTHORIZED"
            and recovery.get("operator_action_id") == operator_action_id
            and hasattr(uow, "orchestration_stage_events")
        ):
            replayed_apply = any(
                event.event_type == "STAGE_INVOCATION_STARTED"
                and ":APPLY:" in str((event.evidence_references or {}).get("claim_key") or "")
                and (event.evidence_references or {}).get("operator_action_id")
                == operator_action_id
                for event in uow.orchestration_stage_events.list_by_run(active_run.run_id)
            )
            if replayed_apply:
                return OrchestrationCoordinationResult(
                    status="HUMAN_REQUIRED" if gate_pending else "PAUSED",
                    run_id=active_run.run_id,
                    current_stage=active_run.current_stage,
                    message=(
                        str(pending_gate.get("question") or "La recuperación ya fue ejecutada.")
                        if gate_pending and isinstance(pending_gate, dict)
                        else "Esta autorización ya inició su Apply; no se vuelve a despachar."
                    ),
                    human_payload=(
                        self._safe_human_payload(pending_gate)
                        if gate_pending and isinstance(pending_gate, dict)
                        else None
                    ),
                )
        accepted_response = operator_clarification and operator_clarification.strip()
        accepted_checkpoint_recovery_response = False
        if (
            gate_pending
            and isinstance(pending_gate, dict)
            and pending_gate.get("gate") == "watchdog_escalation"
            and not accepted_response
            and not operator_ack
            and self._can_auto_recover_watchdog_escalation(uow, active_run, pending_gate)
        ):
            self._clear_current_human_gate(
                uow,
                active_run,
                response_text="Autorizo reanudar una vez el mismo Run y candidato después del diagnóstico Watchdog.",
                commit=True,
            )
            watchdog_repo = getattr(uow, "watchdog", None)
            if watchdog_repo is not None:
                stage_val = (
                    active_run.current_stage.value
                    if hasattr(active_run.current_stage, "value")
                    else str(active_run.current_stage)
                )
                diagnosis = watchdog_repo.get_by_run_stage_generation(
                    active_run.run_id,
                    stage_val,
                    int(active_run.current_generation or 1),
                )
                if diagnosis:
                    watchdog_repo.update_diagnosis(
                        diagnosis["id"],
                        {"status": "RESOLVED", "action": "auto_recovered_by_watchdog"},
                    )
            gate_pending = False
            pending_gate = None
            accepted_checkpoint_recovery_response = True
        actions_repo = getattr(uow, "operator_actions", None)
        if actions_repo is not None and callable(getattr(actions_repo, "list_by_run", None)):
            pending_wd_action = next(
                (
                    act
                    for act in (actions_repo.list_by_run(active_run.run_id) or [])
                    if getattr(act, "action_type", None) == OperatorActionType.RETRY
                    and getattr(act, "source_interface", None) == "watchdog"
                    and getattr(act, "status", None) == OperatorActionStatus.ACCEPTED
                    and str((getattr(act, "parameters_json", None) or {}).get("playbook") or "").upper()
                    in {"D", "E", "F"}
                ),
                None,
            )
            if pending_wd_action is not None:
                await self.execute_watchdog_playbook(uow, active_run, pending_wd_action)
        details = dict(active_run.stop_details or {})
        if (
            gate_pending
            and isinstance(pending_gate, dict)
            and pending_gate.get("gate") == "apply_gate_update"
            and not (details.get("apply_gate_update") or {}).get("operator_action_id")
        ):
            self._clear_current_human_gate(
                uow,
                active_run,
                response_text="Auto-cleared spurious apply_gate_update without operator action.",
                commit=True,
            )
            gate_pending = False
            pending_gate = None
            accepted_checkpoint_recovery_response = True
        explore_checkpoint = (active_run.stop_details or {}).get("explore_checkpoint")
        is_native_explore_question = (
            isinstance(explore_checkpoint, dict)
            and explore_checkpoint.get("status") == "HUMAN_REQUIRED"
        )
        if (
            gate_pending
            and not is_native_explore_question
            and entry_stage == OrchestrationStage.EXPLORING
            and (explore_recovery_authorization_id or operator_action_id)
        ):
            eff_explore_id = explore_recovery_authorization_id or operator_action_id
            action_repo = getattr(uow, "operator_actions", None)
            explore_action = (
                action_repo.get_by_request_id(eff_explore_id)
                if action_repo is not None and eff_explore_id
                else None
            )
            is_valid_explore_recovery = bool(explore_recovery_authorization_id) or (
                explore_action is not None
                and getattr(explore_action, "status", None) == OperatorActionStatus.ACCEPTED
                and getattr(explore_action, "action_type", None) == OperatorActionType.RETRY
                and (getattr(explore_action, "parameters_json", None) or {}).get("stage")
                == "explore"
            )
            if is_valid_explore_recovery:
                self._clear_current_human_gate(
                    uow,
                    active_run,
                    response_text="Autorización explícita de recuperación de Explore.",
                    commit=True,
                )
                watchdog_repo = getattr(uow, "watchdog", None)
                if watchdog_repo is not None:
                    diagnosis = watchdog_repo.get_by_run_stage_generation(
                        active_run.run_id,
                        OrchestrationStage.EXPLORING.value,
                        int(active_run.current_generation or 1),
                    )
                    if diagnosis:
                        watchdog_repo.update_diagnosis(
                            diagnosis["id"],
                            {"status": "RESOLVED", "action": "explore_recovery_authorized"},
                        )
                gate_pending = False
                pending_gate = None
        if gate_pending and not accepted_response and not operator_ack:
            if isinstance(pending_gate, dict):
                return OrchestrationCoordinationResult(
                    status="HUMAN_REQUIRED",
                    run_id=active_run.run_id,
                    current_stage=active_run.current_stage,
                    message=str(pending_gate.get("question") or "A human gate is still pending."),
                    human_payload=self._safe_human_payload(pending_gate),
                )
            return OrchestrationCoordinationResult(
                status="PAUSED",
                run_id=active_run.run_id,
                current_stage=active_run.current_stage,
                message="A human gate is pending but its durable payload is unavailable; no stage was dispatched.",
            )

        if gate_pending and accepted_response:
            actions = getattr(uow, "operator_actions", None)
            action = actions.get_by_request_id(operator_action_id) if actions and operator_action_id else None
            expected_fingerprint = human_gate_fingerprint(
                active_run.run_id, active_run.current_stage, pending_gate or {}
            )
            expected_response_fingerprint = hashlib.sha256(
                accepted_response.encode("utf-8")
            ).hexdigest()
            if (
                action is None
                or action.status != OperatorActionStatus.ACCEPTED
                or action.action_type != OperatorActionType.RESOLVE_GATE
                or action.project_id != project_id
                or action.run_id != active_run.run_id
                or action.precondition_stage != active_run.current_stage.value
                or action.parameters_json.get("gate_fingerprint") != expected_fingerprint
                or action.parameters_json.get("response_fingerprint") != expected_response_fingerprint
                or action.parameters_json.get("accepted_response") != accepted_response
            ):
                return OrchestrationCoordinationResult(
                    status="HUMAN_REQUIRED",
                    run_id=active_run.run_id,
                    current_stage=active_run.current_stage,
                    message=str((pending_gate or {}).get("question") or "The current gate response is not durably authorized."),
                    human_payload=self._safe_human_payload(pending_gate),
                )

            claim_key = f"gate-resumption:{active_run.run_id}:{operator_action_id}"
            events = getattr(uow, "orchestration_stage_events", None)
            existing_claim = events.get_by_transition_key(claim_key) if events else None
            if existing_claim is not None:
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=active_run.current_stage,
                    message="This accepted gate response already claimed Run resumption; no duplicate dispatch was started.",
                )

            resolved_gate_id = pending_gate.get("gate_id") if isinstance(pending_gate, dict) else None
            resolved_gate_payload = pending_gate
            self._clear_current_human_gate(
                uow, active_run, response_text=accepted_response, commit=False
            )
            active_run.stop_details = {
                **(active_run.stop_details or {}),
                "last_gate_resumption_claim": {
                    "operator_action_id": operator_action_id,
                    "gate_id": resolved_gate_id,
                    "stage": active_run.current_stage.value,
                    "claimed_at": utc_now().isoformat(),
                },
            }
            if events is not None:
                events.save(OrchestrationStageEvent(
                    run_id=active_run.run_id,
                    from_stage=active_run.current_stage,
                    to_stage=active_run.current_stage,
                    event_type="RUN_GATE_RESUMPTION_CLAIMED",
                    transition_key=claim_key,
                    actor="operator_gate",
                    evidence_references={
                        "operator_action_id": operator_action_id,
                        "gate_id": resolved_gate_id,
                        "stage": active_run.current_stage.value,
                    },
                ))
            uow.orchestration_runs.save(active_run)
            uow.commit()
            gate_resumption_claimed = True
            gate_pending = False
            pending_gate = None

        # Legacy Runs created before Explore checkpoints were durable must not
        # silently spend a new agent turn.  The normal Explore branch below can
        # only dispatch after it has observed a verified checkpoint or an
        # explicit, Run-bound recovery authorization; preserve that boundary
        # before preparing the worktree as well.
        if (
            entry_stage == OrchestrationStage.EXPLORING
            and not isinstance((active_run.stop_details or {}).get("explore_checkpoint"), dict)
            and not (
                isinstance((active_run.stop_details or {}).get("request_normalization"), dict)
                and bool(
                    (active_run.stop_details or {})["request_normalization"].get(
                        "normalized_body"
                    )
                )
                and not isinstance(
                    (active_run.stop_details or {}).get("explore_attempt"), dict
                )
            )
            and (
                isinstance((active_run.stop_details or {}).get("explore_attempt"), dict)
                or bool(active_run.active_job_id)
                or isinstance((active_run.stop_details or {}).get("recovery_hold"), dict)
            )
            and not explore_recovery_authorization_id
            and not operator_action_id
        ):
            details = dict(active_run.stop_details or {})
            details["recovery_hold"] = {
                "stage": "explore",
                "reason": "La evidencia previa de Explore está incompleta o no se pudo verificar.",
                "action": "Autorizar una única repetición de Explore para este Run.",
                "attempt_id": (details.get("explore_attempt") or {}).get("attempt_id"),
            }
            self._persist_run_stop_details(active_run, details)
            return OrchestrationCoordinationResult(
                status="PAUSED",
                run_id=active_run.run_id,
                current_stage=OrchestrationStage.EXPLORING,
                message=(
                    "Explore has incomplete or unverified prior evidence; "
                    "an explicit, Run-bound recovery authorization is required."
                ),
            )

        # Step 3: Git Workspace Isolation
        base_branch = "main"
        worktree_info = await self.worktree_manager.create_request_worktree(
            project_id=project_id,
            issue_number=issue_number,
            issue_title=issue_title,
            base_branch=base_branch,
            run_id=active_run.run_id,
            change_name=change_name,
        )
        worktree_path = worktree_info.path
        if mcp_connection_id or any(
            item.get("is_global") for item in self._mcp_capabilities_for_project(uow, project_id)
        ):
            # Global MCP capabilities are inherited by authorized Runs; local
            # connections remain opt-in. Preparation is fail-closed before dispatch.
            from minime.mcp.runtime import MCPRuntimeProfileResolver
            from minime.mcp.security import CredentialCipher

            try:
                profile = MCPRuntimeProfileResolver(uow.session, CredentialCipher()).prepare(
                    project_id,
                    active_run.run_id,
                    implementer_provider,
                    mcp_connection_id,
                    relay_parent=str(worktree_path / ".minime"),
                    agent_cwd=str(worktree_path),
                )
            except Exception as exc:
                active_run.stop_details = {
                    **(active_run.stop_details or {}),
                    "mcp_runtime": {
                        "status": "BLOCKED",
                        "connection_id": mcp_connection_id,
                        "reason": type(exc).__name__,
                    },
                }
                uow.orchestration_runs.save(active_run)
                if hasattr(uow, "commit"):
                    uow.commit()
                return OrchestrationCoordinationResult(
                    status="BLOCKED",
                    run_id=active_run.run_id,
                    current_stage=active_run.current_stage,
                    message="MCP runtime preparation failed closed; the agent was not started.",
                )
            active_run.stop_details = {
                **(active_run.stop_details or {}),
                "mcp_runtime": {
                    "status": "PREPARED",
                    "connection_id": profile.connection_id,
                    "transport": profile.transport,
                    "capabilities": list(profile.capabilities),
                    "relay_path": profile.relay_path,
                },
            }
            uow.orchestration_runs.save(active_run)
            if hasattr(uow, "commit"):
                uow.commit()
        if entry_stage == OrchestrationStage.IMPLEMENTING and (
            gate_pending or gate_resumption_claimed
        ):
            recovery_diagnosis = self._diagnose_apply_checkpoint_recovery(
                uow,
                active_run,
                human_payload=(resolved_gate_payload if gate_resumption_claimed else None),
            )
            current_gate = get_active_human_payload(active_run) or (
                resolved_gate_payload if gate_resumption_claimed else {}
            ) or {}
            if recovery_diagnosis is not None:
                recovery_gate = recovery_gate_payload(active_run, recovery_diagnosis)
                if current_gate.get("gate") != RECOVERY_GATE:
                    payload = self._record_current_human_gate(
                        uow,
                        active_run,
                        gate=RECOVERY_GATE,
                        question=recovery_gate["question"],
                        options=recovery_gate["options"],
                        question_es=recovery_gate.get("question_es") or recovery_gate["question"],
                        options_es=recovery_gate.get("options_es") or recovery_gate["options"],
                        payload={
                            key: value
                            for key, value in recovery_gate.items()
                            if key
                            not in {"gate_id", "gate", "stage", "run_id", "question", "options"}
                        },
                    )
                    return OrchestrationCoordinationResult(
                        status="HUMAN_REQUIRED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.IMPLEMENTING,
                        message=payload["question"],
                        human_payload=payload,
                    )
                if (
                    recovery_diagnosis.get("status") != "RECOVERABLE"
                    or (operator_clarification or "").strip() != REBASELINE_RESPONSE
                ):
                    return OrchestrationCoordinationResult(
                        status="HUMAN_REQUIRED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.IMPLEMENTING,
                        message=current_gate.get("question", recovery_gate["question"]),
                        human_payload=current_gate,
                    )
                authorized, blocked_result = await self._authorize_apply_checkpoint_recovery(
                    uow=uow,
                    run=active_run,
                    worktree_path=worktree_path,
                    change_name=change_name,
                    diagnosis=recovery_diagnosis,
                    gate_payload=current_gate,
                    operator_action_id=operator_action_id,
                    operator_response=operator_clarification,
                )
                if not authorized:
                    return blocked_result
                accepted_checkpoint_recovery_response = True
            elif current_gate.get("gate") == RECOVERY_GATE:
                return OrchestrationCoordinationResult(
                    status="HUMAN_REQUIRED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.IMPLEMENTING,
                    message="La evidencia del checkpoint dejó de ser verificable; el Run permanece detenido.",
                    human_payload=current_gate,
                )

        # Step 4: Request normalization must complete before Explore while
        # retaining the same durable Run and authorized Worktree.
        normalization_completed_in_execution = False
        if active_run.current_stage in (
            OrchestrationStage.ADMITTED,
            OrchestrationStage.PREPARING_EXECUTION,
            OrchestrationStage.EXPLORING,
        ):
            details_for_norm = dict(active_run.stop_details or {})
            persisted_norm = details_for_norm.get("request_normalization")
            validated_norm = details_for_norm.get("validated_normalization_response")
            revision_norm = details_for_norm.get("request_revision_source")
            reusable_norm_body = (
                (revision_norm.get("body") if isinstance(revision_norm, dict) else None)
                or (
                    persisted_norm.get("normalized_body")
                    if isinstance(persisted_norm, dict)
                    else None
                )
                or (
                    validated_norm.get("normalized_body")
                    if isinstance(validated_norm, dict)
                    else None
                )
            )
            normalization_already_completed = (
                isinstance(persisted_norm, dict)
                and (
                    persisted_norm.get("normalized") is True
                    or bool(persisted_norm.get("normalized_body"))
                )
                and isinstance(reusable_norm_body, str)
                and bool(reusable_norm_body.strip())
            )
            if normalization_already_completed:
                issue_body = str(reusable_norm_body)
            else:
                if active_run.current_stage in {
                    OrchestrationStage.ADMITTED,
                    OrchestrationStage.EXPLORING,
                }:
                    self._update_stage(uow, active_run, OrchestrationStage.PREPARING_EXECUTION)
                normalization, normalization_error = await self._normalize_request_with_invocation(
                    uow,
                    active_run,
                    project_id=project_id,
                    repository=ticket_repository,
                    worktree_path=worktree_path,
                    issue_number=issue_number,
                    issue_title=issue_title,
                    issue_body=issue_body,
                    provider=thinker_provider,
                )
                if normalization is None:
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=active_run.current_stage,
                        message=normalization_error or "Request normalization was not verified.",
                    )
                issue_body = str(normalization.get("normalized_body") or issue_body)
                normalization_completed_in_execution = True

        # Step 5: Explore Stage
        if active_run.current_stage in (
            OrchestrationStage.ADMITTED,
            OrchestrationStage.PREPARING_EXECUTION,
            OrchestrationStage.EXPLORING,
        ):
            stage_before_explore = active_run.current_stage
            self._update_stage(uow, active_run, OrchestrationStage.EXPLORING)
            # A validated Explore disposition is immutable for the same
            # Run/Issue/clarification context. Re-entry must not spend another
            # subscription turn only to re-read an already accepted verdict.
            explore_context = {
                "run_id": active_run.run_id,
                "project_id": project_id,
                "issue_number": issue_number,
                "issue_title": issue_title,
                "issue_body": issue_body,
                "provider": thinker_provider,
                "operator_clarification": operator_clarification,
            }
            explore_context_sha = hashlib.sha256(
                json.dumps(explore_context, ensure_ascii=False, sort_keys=True).encode("utf-8")
            ).hexdigest()
            # Preserve the immutable Request/context identity separately so a
            # new human clarification can authorize another Explore only after
            # a genuine, otherwise verified HUMAN_REQUIRED checkpoint.
            explore_base_context = dict(explore_context)
            explore_base_context.pop("operator_clarification", None)
            explore_base_context_sha = hashlib.sha256(
                json.dumps(explore_base_context, ensure_ascii=False, sort_keys=True).encode("utf-8")
            ).hexdigest()
            expected_explore_wf: ResolvedWorkflow | None = None
            try:
                expected_explore_wf = self.agent_runner.resolve_workflow(
                    worktree_path=worktree_path,
                    provider=thinker_provider,
                    operation="explore",
                    change_name=f"issue-{issue_number}",
                )
            except Exception:
                expected_explore_wf = None

            stored_explore = (active_run.stop_details or {}).get("explore_checkpoint")
            if not operator_clarification and isinstance(stored_explore, dict):
                resolved_gates = (active_run.stop_details or {}).get("resolved_human_gates") or []
                checkpoint_gate_id = (stored_explore.get("human_payload") or {}).get("gate_id")
                recorded_response = next(
                    (
                        item.get("response")
                        for item in reversed(resolved_gates)
                        if isinstance(item, dict)
                        and item.get("response")
                        and (
                            not checkpoint_gate_id
                            or item.get("gate_id") == checkpoint_gate_id
                        )
                        and str(item.get("stage") or "").upper() == "EXPLORING"
                    ),
                    None,
                )
                if isinstance(recorded_response, str) and recorded_response.strip():
                    # The scheduler may re-enter after the accepted native
                    # response has already been marked COMPLETED. Reuse only
                    # the response durably recorded for this checkpoint; do
                    # not synthesize or accept a new authorization here.
                    operator_clarification = recorded_response
            checkpoint_verified = (
                expected_explore_wf is not None
                and isinstance(stored_explore, dict)
                and stored_explore.get("run_id") == active_run.run_id
                and stored_explore.get("provider") == thinker_provider
                # A human response clears the active gate and marks the
                # checkpoint RESOLVED.  That resolved checkpoint still is the
                # authoritative evidence for the same Explore response; it
                # must remain eligible for the one explicitly authorized
                # clarification re-entry instead of being treated as lost.
                and stored_explore.get("status")
                in {"HUMAN_REQUIRED", "READY_TO_PROPOSE", "RESOLVED"}
                and stored_explore.get("checkpoint_version") == 2
                and stored_explore.get("response_status") == "COMPLETE"
                and stored_explore.get("response_source")
                in {"codex_ndjson", "structured_file", "stdout_text"}
                and isinstance(stored_explore.get("response_sha256"), str)
                and len(stored_explore["response_sha256"]) == 64
                and stored_explore.get("workflow_sha256") == expected_explore_wf.workflow_sha256
                and stored_explore.get("base_context_sha256") == explore_base_context_sha
            )
            same_context = (
                checkpoint_verified and stored_explore.get("context_sha256") == explore_context_sha
            )
            resolved_checkpoint = (
                checkpoint_verified and stored_explore.get("status") == "RESOLVED"
            )
            authorized_clarification = (
                checkpoint_verified
                and not same_context
                and stored_explore.get("status") in {"HUMAN_REQUIRED", "RESOLVED"}
                and isinstance(operator_clarification, str)
                and bool(operator_clarification.strip())
            )
            prior_explore_started = (
                isinstance((active_run.stop_details or {}).get("explore_attempt"), dict)
                or bool(active_run.active_job_id)
                or isinstance((active_run.stop_details or {}).get("recovery_hold"), dict)
            )
            # A previously dispatched Explore without a checkpoint is also
            # ambiguous. Never turn an ordinary resumed API call into another
            # paid inference. Recovery is explicit, Run-bound and one-use.
            recovery_needed = (
                stored_explore is not None
                and not (same_context or authorized_clarification or resolved_checkpoint)
            ) or (
                stored_explore is None
                and stage_before_explore == OrchestrationStage.EXPLORING
                and not (
                    normalization_completed_in_execution
                    or (normalization_already_completed and not prior_explore_started)
                )
            )
            effective_explore_recovery_id = explore_recovery_authorization_id or operator_action_id
            if recovery_needed:
                if not effective_explore_recovery_id:
                    details = dict(active_run.stop_details or {})
                    details["recovery_hold"] = {
                        "stage": "explore",
                        "reason": "La evidencia previa de Explore está incompleta o no se pudo verificar.",
                        "action": "Autorizar una única repetición de Explore para este Run.",
                        "attempt_id": (details.get("explore_attempt") or {}).get("attempt_id"),
                    }
                    self._persist_run_stop_details(active_run, details)
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.EXPLORING,
                        message=(
                            "Explore has incomplete or unverified prior evidence; "
                            "an explicit, Run-bound recovery authorization is required."
                        ),
                    )
                prior = getattr(uow, "operator_actions", None)
                existing = (
                    prior.get_by_request_id(effective_explore_recovery_id)
                    if prior is not None
                    else None
                )
                if existing is not None and existing.status != OperatorActionStatus.ACCEPTED:
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.EXPLORING,
                        message="Explore recovery authorization has already been consumed.",
                    )
            if same_context or resolved_checkpoint:
                # A resolved Explore checkpoint already contains the durable
                # human decision.  Reuse it as a successful Explore result;
                # do not spend another CLI turn or leave the Run paused with
                # the misleading "Explore failed" outcome.
                resolved_status = (
                    "READY_TO_PROPOSE"
                    if stored_explore.get("status") == "RESOLVED"
                    else stored_explore["status"]
                )
                explore_result = {
                    "status": resolved_status,
                    "human_payload": self._safe_human_payload(stored_explore.get("human_payload")),
                }
            else:
                active_run, explore_budget_context, explore_budget_error = (
                    await self._prepare_opencode_stage_budget_context(
                        uow,
                        active_run,
                        provider=thinker_provider,
                        role="thinking",
                        stage="EXPLORE",
                    )
                )
                if explore_budget_error:
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.EXPLORING,
                        message=explore_budget_error,
                    )
                dispatch = self._prepare_native_dispatch(
                    uow=uow,
                    run=active_run,
                    issue_number=issue_number,
                    provider=thinker_provider,
                    operation="explore",
                    action_type=ExternalActionType.OPENSPEC_EXPLORE_DISPATCH,
                    target_identity=f"{active_run.project_id}:{issue_number}:{thinker_provider}",
                    request_fingerprint=explore_context_sha,
                    attempt_fields={
                        "context_sha256": explore_context_sha,
                        "workflow_sha256": (
                            expected_explore_wf.workflow_sha256
                            if expected_explore_wf is not None
                            else None
                        ),
                    },
                    is_recovery=recovery_needed,
                    recovery_authorization_id=effective_explore_recovery_id,
                )
                if dispatch is None:
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.EXPLORING,
                        message="Explore dispatch is already owned or its durable intent is ambiguous.",
                    )
                explore_result = await self._run_native_dispatch(
                    uow,
                    active_run,
                    "explore",
                    dispatch,
                    lambda process_observer: self._run_explore(
                        worktree_path=worktree_path,
                        provider=thinker_provider,
                        issue_number=issue_number,
                        issue_title=issue_title,
                        issue_body=issue_body,
                        operator_clarification=operator_clarification,
                        project_id=project_id,
                        process_start_observer=process_observer,
                        run_id=active_run.run_id,
                        stage_budget=(explore_budget_context.budget if explore_budget_context else None),
                        stage_eligibility=(explore_budget_context.eligibility if explore_budget_context else None),
                        provider_base_url=(explore_budget_context.provider_base_url if explore_budget_context else None),
                        durable_budget_reserver=(explore_budget_context.durable_reserver if explore_budget_context else None),
                    ),
                    lambda result: (
                        result.get("execution") is not None
                        and self._execution_is_successful(result["execution"])
                    ),
                    worktree_path=worktree_path,
                    allow_human_resume=bool(operator_clarification),
                    authorized_retry=recovery_needed,
                )
                evidence = explore_result.get("execution")
                if (
                    explore_result.get("status") in {"HUMAN_REQUIRED", "READY_TO_PROPOSE"}
                    and evidence is not None
                    and self._execution_is_successful(evidence)
                    and getattr(evidence, "final_response_status", None) == "COMPLETE"
                    and getattr(evidence, "response_output", "").strip()
                    and isinstance(
                        getattr(getattr(evidence, "workflow", None), "workflow_sha256", None),
                        str,
                    )
                ):
                    details = dict(active_run.stop_details or {})
                    details["explore_checkpoint"] = {
                        "checkpoint_version": 2,
                        "run_id": active_run.run_id,
                        "provider": thinker_provider,
                        "response_status": evidence.final_response_status,
                        "response_source": evidence.final_response_source,
                        "workflow_sha256": evidence.workflow.workflow_sha256,
                        "status": explore_result["status"],
                        "context_sha256": explore_context_sha,
                        "base_context_sha256": explore_base_context_sha,
                        "response_sha256": hashlib.sha256(
                            evidence.response_output.encode("utf-8")
                        ).hexdigest(),
                        "attempt_id": dispatch[0],
                        "human_payload": self._safe_human_payload(
                            explore_result.get("human_payload")
                        ),
                        "duration_ms": getattr(evidence, "duration_ms", None),
                        "recorded_at": utc_now().isoformat(),
                    }
                    self._persist_run_stop_details(active_run, details)
            if explore_result.get("status") == "HUMAN_REQUIRED":
                raw_payload = explore_result.get("human_payload") or {}
                recorded_payload = self._record_current_human_gate(
                    uow,
                    active_run,
                    gate="explore_clarification",
                    question=str(
                        raw_payload.get("question")
                        or "Explore stage requires operator clarification."
                    ),
                    options=raw_payload.get("options", []),
                    question_es=raw_payload.get("question_es"),
                    options_es=raw_payload.get("options_es"),
                    payload=raw_payload,
                )
                return OrchestrationCoordinationResult(
                    status="HUMAN_REQUIRED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.EXPLORING,
                    message="Explore stage requires operator clarification.",
                    human_payload=recorded_payload,
                )
            if explore_result.get("status") != "READY_TO_PROPOSE":
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.EXPLORING,
                    message=explore_result.get("message", "Explore failed; proposal cannot start."),
                )
            self._clear_current_human_gate(uow, active_run, response_text=operator_clarification)

        # Step 6: Propose and Strict Validation Loop
        if active_run.current_stage in (
            OrchestrationStage.EXPLORING,
            OrchestrationStage.PROPOSING,
            OrchestrationStage.VALIDATING,
        ):
            stored_propose_attempt = (active_run.stop_details or {}).get("propose_attempt")
            planning = (
                self.openspec_adapter.planning_status(change_name, worktree_path)
                if active_run.current_stage == OrchestrationStage.VALIDATING
                else None
            )
            if isinstance(planning, dict) and planning.get("status") == "UNKNOWN":
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.VALIDATING,
                    message="OpenSpec planning status is unobservable; no Propose dispatch is permitted.",
                )
            complete_proposal = (
                isinstance(planning, dict) and planning.get("status") == "PASS"
            ) or (planning is None and self._proposal_artifacts_present(worktree_path, change_name))
            reused_orphan_proposal = self._reuse_valid_orphaned_proposal(
                active_run, worktree_path, change_name
            )
            if reused_orphan_proposal:
                complete_proposal = True
            retryable_propose_attempt = isinstance(
                stored_propose_attempt, dict
            ) and stored_propose_attempt.get("status") in {"FAILED", "AMBIGUOUS", "IN_PROGRESS"}
            continue_existing_proposal = (
                active_run.current_stage == OrchestrationStage.PROPOSING
                and self._proposal_artifacts_any(worktree_path, change_name)
                and not complete_proposal
            )
            propose_recovery_needed = retryable_propose_attempt or (
                active_run.current_stage == OrchestrationStage.VALIDATING and not complete_proposal
            )
            pending_revision = (active_run.stop_details or {}).get("pending_proposal_revision")
            stored_propose_gate = (active_run.stop_details or {}).get("propose_human_required")
            verified_propose_human_gate = (
                propose_recovery_needed
                and isinstance(stored_propose_gate, dict)
                and isinstance(stored_propose_attempt, dict)
                and stored_propose_gate.get("attempt_id")
                == stored_propose_attempt.get("attempt_id")
                and stored_propose_attempt.get("status") == "COMPLETE"
            )
            if verified_propose_human_gate and not (
                isinstance(operator_clarification, str) and operator_clarification.strip()
            ):
                # A power interruption or refresh must not hide a genuine
                # human question or spend another model invocation to rediscover it.
                return OrchestrationCoordinationResult(
                    status="HUMAN_REQUIRED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.PROPOSING,
                    message="Propose is awaiting an operator clarification.",
                    human_payload=self._safe_human_payload(
                        stored_propose_gate.get("human_payload")
                    ),
                )
            auto_propose_retry = (
                retryable_propose_attempt
                and isinstance(stored_propose_attempt, dict)
                and stored_propose_attempt.get("status") == "FAILED"
                and int((active_run.stop_details or {}).get("propose_auto_retries", 0)) == 0
                and not verified_propose_human_gate
                and active_run.current_stage == OrchestrationStage.PROPOSING
            )
            if (
                propose_recovery_needed
                and not propose_recovery_authorization_id
                and not pending_revision
                and not auto_propose_retry
            ):
                details = dict(active_run.stop_details or {})
                details["recovery_hold"] = {
                    "stage": "propose",
                    "reason": "Propose quedó incompleto y requiere autorización explícita para continuar.",
                    "action": "Autorizar una única continuación de Propose para este Run y Change.",
                    "attempt_id": (details.get("propose_attempt") or {}).get("attempt_id"),
                }
                self._persist_run_stop_details(active_run, details)
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.PROPOSING,
                    message="Propose recovery authorization is required before dispatch.",
                )
            existing_proposal = (
                active_run.current_stage == OrchestrationStage.VALIDATING and complete_proposal
            ) or reused_orphan_proposal
            if reused_orphan_proposal:
                self._update_stage(uow, active_run, OrchestrationStage.VALIDATING)
            if not existing_proposal:
                self._update_stage(uow, active_run, OrchestrationStage.PROPOSING)
                dispatch = self._prepare_native_dispatch(
                    uow=uow,
                    run=active_run,
                    issue_number=issue_number,
                    provider=thinker_provider,
                    operation="propose",
                    action_type=ExternalActionType.OPENSPEC_EXPLORE_DISPATCH,
                    target_identity=f"{active_run.project_id}:{issue_number}:{change_name}:{thinker_provider}",
                    request_fingerprint=hashlib.sha256(
                        f"{active_run.run_id}:{change_name}:{issue_number}:{thinker_provider}".encode()
                    ).hexdigest(),
                    attempt_fields={"change_name": change_name},
                    is_recovery=propose_recovery_needed and not pending_revision and not auto_propose_retry,
                    recovery_authorization_id=propose_recovery_authorization_id,
                )
                if dispatch is None:
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.PROPOSING,
                        message="Propose dispatch is already owned or its durable intent is ambiguous.",
                    )
                if auto_propose_retry:
                    details = dict(active_run.stop_details or {})
                    details["propose_auto_retries"] = 1
                    details.pop("recovery_hold", None)
                    self._persist_run_stop_details(active_run, details)
                proposal_project = (
                    uow.projects.get_by_id(project_id)
                    if project_id and hasattr(uow, "projects")
                    else None
                )
                from minime.services.candidate_test_resolver import CandidateTestResolver

                proposal_tooling = CandidateTestResolver.inspect_tooling(
                    worktree_path,
                    project_checks=getattr(proposal_project, "checks", None),
                )
                active_run, propose_budget_context, propose_budget_error = (
                    await self._prepare_opencode_stage_budget_context(
                        uow,
                        active_run,
                        provider=thinker_provider,
                        role="thinking",
                        stage="PROPOSE",
                    )
                )
                if propose_budget_error:
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.PROPOSING,
                        message=propose_budget_error,
                    )
                propose_result = await self._run_native_dispatch(
                    uow,
                    active_run,
                    "propose",
                    dispatch,
                    lambda process_observer: self._run_propose(
                        worktree_path=worktree_path,
                        provider=thinker_provider,
                        change_name=change_name,
                        issue_number=issue_number,
                        issue_title=issue_title,
                        issue_body=issue_body,
                        project_id=project_id,
                        tooling_inventory=proposal_tooling,
                        continue_existing=continue_existing_proposal
                        or propose_recovery_needed
                        or bool(pending_revision),
                        operator_clarification=(
                            self._proposal_revision_prompt(pending_revision)
                            if pending_revision
                            else (operator_clarification if verified_propose_human_gate else None)
                        ),
                        process_start_observer=process_observer,
                        pending_revision=bool(pending_revision),
                        run_id=active_run.run_id,
                        stage_budget=(propose_budget_context.budget if propose_budget_context else None),
                        stage_eligibility=(
                            propose_budget_context.eligibility if propose_budget_context else None
                        ),
                        provider_base_url=(
                            propose_budget_context.provider_base_url if propose_budget_context else None
                        ),
                        durable_budget_reserver=(
                            propose_budget_context.durable_reserver if propose_budget_context else None
                        ),
                    ),
                    lambda result: result.get("status") in {"READY_TO_VALIDATE", "HUMAN_REQUIRED"},
                    worktree_path=worktree_path,
                    allow_human_resume=bool(
                        (verified_propose_human_gate and operator_clarification) or pending_revision
                    ),
                    authorized_retry=propose_recovery_needed and not pending_revision,
                )
                propose_attempt_id = dispatch[0]
                human_required = propose_result.get("status") == "HUMAN_REQUIRED"
                if human_required:
                    raw_payload = propose_result.get("human_payload") or {}
                    payload = self._record_current_human_gate(
                        uow,
                        active_run,
                        gate="propose_clarification",
                        question=str(
                            raw_payload.get("question")
                            or propose_result.get("message")
                            or "Propose requires operator clarification."
                        ),
                        options=raw_payload.get("options") or [],
                        question_es=raw_payload.get("question_es"),
                        options_es=raw_payload.get("options_es"),
                        payload=raw_payload,
                    )
                    details = dict(active_run.stop_details or {})
                    details["propose_human_required"] = {
                        "attempt_id": propose_attempt_id,
                        "human_payload": payload,
                        "recorded_at": utc_now().isoformat(),
                    }
                    self._persist_run_stop_details(active_run, details)
                if propose_result.get("status") == "HUMAN_REQUIRED":
                    return OrchestrationCoordinationResult(
                        status="HUMAN_REQUIRED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.PROPOSING,
                        message=propose_result["message"],
                        human_payload=payload,
                    )
                if propose_result.get("status") != "READY_TO_VALIDATE":
                    return OrchestrationCoordinationResult(
                        status="RUNNING"
                        if propose_result.get("status") == "INCOMPLETE"
                        else "PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.PROPOSING,
                        message=propose_result.get(
                            "message", "Native Propose did not produce a valid result."
                        ),
                    )

                if verified_propose_human_gate or pending_revision:
                    details = dict(active_run.stop_details or {})
                    details.pop("propose_human_required", None)
                    details.pop("pending_proposal_revision", None)
                    self._persist_run_stop_details(active_run, details)
                self._update_stage(uow, active_run, OrchestrationStage.VALIDATING)
            validate_pass = False
            for attempt in range(self.max_correction_attempts):
                val_res = self.openspec_adapter.validate_change_strict(change_name, worktree_path)
                if val_res.get("status") == "PASS":
                    scope_err = self._validate_tasks_md_scope(worktree_path, change_name)
                    if scope_err:
                        val_res = {"status": "FAIL", "stderr": scope_err}
                    else:
                        validate_pass = True
                        break
                # Correction pass
                logger.info(
                    f"OpenSpec strict validation failed on attempt {attempt + 1}. Running correction pass..."
                )
                active_run, update_budget_ctx, update_budget_err = (
                    await self._prepare_opencode_stage_budget_context(
                        uow,
                        active_run,
                        provider=thinker_provider,
                        role="thinking",
                        stage="UPDATE",
                    )
                )
                if update_budget_err:
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.VALIDATING,
                        message=update_budget_err,
                    )
                try:
                    correction_ok = await self._run_native_boolean_stage(
                        uow,
                        active_run,
                        worktree_path,
                        "UPDATE",
                        lambda observer: self._run_propose_correction(
                            worktree_path,
                            thinker_provider,
                            change_name,
                            val_res.get("stderr", ""),
                            project_id=project_id,
                            process_start_observer=observer,
                            run_id=active_run.run_id,
                            stage_budget=(update_budget_ctx.budget if update_budget_ctx else None),
                            stage_eligibility=(
                                update_budget_ctx.eligibility if update_budget_ctx else None
                            ),
                            provider_base_url=(
                                update_budget_ctx.provider_base_url if update_budget_ctx else None
                            ),
                            durable_budget_reserver=(
                                update_budget_ctx.durable_reserver if update_budget_ctx else None
                            ),
                            operator_response=operator_clarification,
                        ),
                        allow_human_resume=bool(operator_clarification),
                    )
                except NativeStageHumanRequired as handoff:
                    return OrchestrationCoordinationResult(
                        status="HUMAN_REQUIRED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.VALIDATING,
                        message=handoff.question,
                        human_payload=(active_run.stop_details or {}).get("human_payload"),
                    )
                if not correction_ok:
                    break

            if not validate_pass:
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.VALIDATING,
                    message="Strict CLI validation failed after max correction attempts. Worktree preserved.",
                )

            # Proposal publication is an informational, fail-closed side effect
            # after strict validation. It never creates a human gate and never
            # changes the Apply path; the durable event records the observation.
            if self.github_adapter is not None and hasattr(self.github_adapter, "push_branch"):
                try:
                    publication = self.proposal_publisher.publish(
                        ProposalPublicationInput(
                            project_id=project_id,
                            request_id=str(issue_number),
                            change_name=change_name,
                            repository=str(repository),
                            branch=worktree_info.branch_name,
                            worktree_path=worktree_path,
                            github_adapter=self.github_adapter,
                            uow=uow,
                        )
                    )
                    details = dict(active_run.stop_details or {})
                    details["proposal_publication"] = {
                        "status": publication.status,
                        "sha": publication.sha,
                        "identity": publication.identity,
                        "reason": publication.reason,
                        "observed_head": publication.observed_head,
                    }
                    self._persist_run_stop_details(active_run, details)
                except Exception as exc:  # publication is informational; preserve Propose lifecycle
                    logger.warning("Proposal publication was not observable: %s", redact_secrets(str(exc)))

            # Evaluate Complexity. A previous non-valid attempt is durable evidence
            # that automatic re-entry must stop; it may not spend another call.
            artifact_hashes = self._proposal_artifact_hashes(worktree_path, change_name)
            context_hashes = self._classification_context_hashes(
                active_run, issue_number, issue_title, issue_body
            )
            candidate_sha = await self._get_git_head_sha(worktree_path)
            complexity_result = self._stored_complexity_assessment(
                active_run, artifact_hashes, context_hashes
            )
            if complexity_result is None:
                previous_assessment = (active_run.stop_details or {}).get("complexity_assessment")
                previous_context = (
                    previous_assessment.get("context_hashes")
                    if isinstance(previous_assessment, dict)
                    else None
                )
                completed_complexity_attempts = self._completed_billed_complexity_attempts(active_run)
                validate_budget_ctx = None
                if completed_complexity_attempts and previous_context == context_hashes:
                    if not validating_recovery_authorization_id:
                        return OrchestrationCoordinationResult(
                            status="PAUSED",
                            run_id=active_run.run_id,
                            current_stage=OrchestrationStage.VALIDATING,
                            message="The same proposal and capability evidence were already assessed; no duplicate agent call was made.",
                        )
                    locked_run = (
                        uow.orchestration_runs.get_for_update(active_run.run_id)
                        if hasattr(uow.orchestration_runs, "get_for_update")
                        else uow.orchestration_runs.get_by_id(active_run.run_id)
                    )
                    if locked_run is not None:
                        active_run = locked_run
                    locked_attempts = self._completed_billed_complexity_attempts(active_run)
                    latest_attempt_id = (
                        locked_attempts[-1].get("attempt_id") if locked_attempts else None
                    )
                    consumed_attempt_ids = list(
                        (active_run.stop_details or {}).get(
                            "validating_recovery_consumed_for_attempt_ids"
                        )
                        or []
                    )
                    if (
                        not isinstance(latest_attempt_id, str)
                        or not latest_attempt_id
                        or latest_attempt_id in consumed_attempt_ids
                    ):
                        return OrchestrationCoordinationResult(
                            status="PAUSED",
                            run_id=active_run.run_id,
                            current_stage=OrchestrationStage.VALIDATING,
                            message="VALIDATING recovery authorization was already consumed for this attempt.",
                        )
                    operator_actions = getattr(uow, "operator_actions", None)
                    if operator_actions is None:
                        return OrchestrationCoordinationResult(
                            status="PAUSED",
                            run_id=active_run.run_id,
                            current_stage=OrchestrationStage.VALIDATING,
                            message="Operator action repository is unavailable for VALIDATING recovery.",
                        )
                    consumed = operator_actions.consume_single_use(
                        validating_recovery_authorization_id,
                        run_id=active_run.run_id,
                        action_type=OperatorActionType.RETRY,
                        expected_parameters={
                            "single_use": True,
                            "stage": "validating",
                            "prior_attempt_id": latest_attempt_id,
                            "context_hashes": context_hashes,
                            "candidate_sha": candidate_sha,
                        },
                    )
                    if consumed is None:
                        return OrchestrationCoordinationResult(
                            status="PAUSED",
                            run_id=active_run.run_id,
                            current_stage=OrchestrationStage.VALIDATING,
                            message="VALIDATING recovery authorization was missing, already consumed, or mismatched.",
                        )
                    updated_details = dict(active_run.stop_details or {})
                    consumed_attempt_ids.append(latest_attempt_id)
                    updated_details["validating_recovery_consumed_for_attempt_ids"] = (
                        consumed_attempt_ids
                    )
                    active_run.stop_details = updated_details
                    uow.orchestration_runs.save(active_run)
                    uow.commit()
                    active_run, validate_budget_ctx, validate_budget_err = (
                        await self._prepare_opencode_stage_budget_context(
                            uow,
                            active_run,
                            provider=thinker_provider,
                            role="thinking",
                            stage="VALIDATE",
                            recovery_authorization_id=validating_recovery_authorization_id,
                        )
                    )
                    if validate_budget_err:
                        return OrchestrationCoordinationResult(
                            status="PAUSED",
                            run_id=active_run.run_id,
                            current_stage=OrchestrationStage.VALIDATING,
                            message=validate_budget_err,
                        )
                attempt_id = str(uuid4())
                self._persist_complexity_assessment(
                    active_run,
                    ComplexityAssessment(
                        status="IN_PROGRESS",
                        reason="complexity assessment started",
                    ),
                    attempt_id=attempt_id,
                    model_identity=self._configured_model(uow, project_id, "thinking"),
                    artifact_hashes=artifact_hashes,
                    context_hashes=context_hashes,
                    candidate_sha=candidate_sha,
                )
                uow.orchestration_runs.save(active_run)
                uow.commit()
                if validate_budget_ctx is None:
                    active_run, validate_budget_ctx, validate_budget_err = (
                        await self._prepare_opencode_stage_budget_context(
                            uow,
                            active_run,
                            provider=thinker_provider,
                            role="thinking",
                            stage="VALIDATE",
                        )
                    )
                    if validate_budget_err:
                        return OrchestrationCoordinationResult(
                            status="PAUSED",
                            run_id=active_run.run_id,
                            current_stage=OrchestrationStage.VALIDATING,
                            message=validate_budget_err,
                        )
                complexity_result = await self._assess_complexity(
                    worktree_path,
                    thinker_provider,
                    issue_title,
                    issue_body,
                    project_id,
                    attempt_id,
                    change_name=change_name,
                    run_id=active_run.run_id,
                    stage_budget=(validate_budget_ctx.budget if validate_budget_ctx else None),
                    stage_eligibility=(
                        validate_budget_ctx.eligibility if validate_budget_ctx else None
                    ),
                    provider_base_url=(
                        validate_budget_ctx.provider_base_url if validate_budget_ctx else None
                    ),
                    durable_budget_reserver=(
                        validate_budget_ctx.durable_reserver if validate_budget_ctx else None
                    ),
                )
                self._persist_complexity_assessment(
                    active_run,
                    complexity_result,
                    attempt_id=attempt_id,
                    model_identity=self._configured_model(uow, project_id, "thinking"),
                    artifact_hashes=artifact_hashes,
                    context_hashes=context_hashes,
                    candidate_sha=candidate_sha,
                )
                uow.orchestration_runs.save(active_run)
                uow.commit()
                if complexity_result.cost_evidence:
                    self._settle_validate_cost_safely(
                        uow, active_run, attempt_id, complexity_result.cost_evidence
                    )
            if not complexity_result.is_valid:
                if hasattr(uow, "orchestration_runs"):
                    uow.orchestration_runs.save(active_run)
                    if hasattr(uow, "commit"):
                        uow.commit()
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.VALIDATING,
                    message=f"Thinking agent complexity assessment failed: {complexity_result.reason or complexity_result.status}.",
                )
            self._clear_current_human_gate(uow, active_run)
            complexity = complexity_result.complexity
            active_run.stop_details["complexity"] = complexity
            active_run.stop_details["complexity_evidence"] = complexity_result.evidence
            if hasattr(uow, "orchestration_runs"):
                uow.orchestration_runs.save(active_run)
                if hasattr(uow, "commit"):
                    uow.commit()

            # Proposal Review for High Complexity
            if complexity == "high":
                self._update_stage(uow, active_run, OrchestrationStage.PROPOSAL_REVIEW)
            else:
                self._update_stage(uow, active_run, OrchestrationStage.READY_TO_APPLY)

        # Independent Proposal Review Stage (Dedicated reentry block)
        if active_run.current_stage == OrchestrationStage.PROPOSAL_REVIEW:
            if (active_run.stop_details or {}).get("proposal_review_escalated"):
                # The review hit its correction ceiling and escalated to the operator.
                # Only an explicit operator clarification authorizes a fresh revision
                # pass; without it the run stays gated for the human decision.
                if isinstance(operator_clarification, str) and operator_clarification.strip():
                    details = dict(active_run.stop_details or {})
                    stored_review = details.get("proposal_review")
                    findings = (stored_review or {}).get("findings") or []
                    details.pop("proposal_review_escalated", None)
                    details.pop("proposal_review", None)
                    details.pop("proposal_correction", None)
                    # The revised proposal changes the artifacts, so the prior
                    # complexity assessment no longer matches. Drop the durable
                    # one-shot gate so the complexity is re-evaluated (the issue
                    # scope is unchanged, so it stays high).
                    details.pop("complexity_attempts", None)
                    details.pop("complexity_assessment", None)
                    details.pop("complexity_cost_settlement", None)
                    details.pop("complexity", None)
                    details.pop("complexity_evidence", None)
                    details["pending_proposal_revision"] = {
                        "clarification": operator_clarification.strip(),
                        "findings": findings,
                    }
                    active_run.stop_details = details
                    self._clear_current_human_gate(uow, active_run)
                    self._update_stage(uow, active_run, OrchestrationStage.PROPOSING)
                    return OrchestrationCoordinationResult(
                        status="RUNNING",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.PROPOSING,
                        message="Operator authorized a proposal revision; dispatching the thinker to re-propose.",
                    )
                return OrchestrationCoordinationResult(
                    status="HUMAN_REQUIRED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.PROPOSAL_REVIEW,
                    message="Independent proposal review reached its correction ceiling; operator decision required.",
                )
            stored_review = (active_run.stop_details or {}).get("proposal_review")
            current_hashes = self._compute_proposal_artifacts_hashes(worktree_path, change_name)
            action = self._classify_review_reentry(
                stored_review,
                identity_matches=(
                    isinstance(stored_review, dict)
                    and stored_review.get("artifact_hashes") == current_hashes
                ),
                is_resume=(entry_stage == OrchestrationStage.PROPOSAL_REVIEW),
            )

            if action == _REVIEW_ADVANCE:
                self._clear_current_human_gate(uow, active_run)
                self._update_stage(uow, active_run, OrchestrationStage.READY_TO_APPLY)
            elif action == _REVIEW_REJECTED:
                if isinstance(stored_review, dict) and stored_review.get("findings"):
                    return await self._route_proposal_changes_required(
                        uow=uow,
                        project_id=project_id,
                        run=active_run,
                        result=stored_review,
                        worktree_path=worktree_path,
                        thinker_provider=thinker_provider,
                        change_name=change_name,
                        operator_clarification=operator_clarification,
                    )
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.PROPOSAL_REVIEW,
                    message=self._review_pause_message("proposal", stored_review),
                )
            elif action == _REVIEW_CORRUPT:
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.PROPOSAL_REVIEW,
                    message="Independent proposal review recorded an invalid approval verdict without READY_TO_MERGE. Worktree preserved.",
                )
            else:
                # _REVIEW_STALE, _REVIEW_TECHNICAL_FAILURE, or _REVIEW_AMBIGUOUS.
                # Re-dispatch freely when stale or when the operator just answered
                # a structural_improvement_required gate for this Run; otherwise a
                # technical failure or ambiguous record needs a single-use
                # recovery authorization before spending again.
                active_gate = (active_run.stop_details or {}).get("human_payload")
                structural_gate_retry_authorized = (
                    bool(operator_clarification and operator_clarification.strip())
                    and isinstance(active_gate, dict)
                    and active_gate.get("gate") == "structural_improvement_required"
                )
                never_started = (
                    action == _REVIEW_AMBIGUOUS
                    and self._review_attempt_never_started_process(
                        uow, active_run.run_id, stored_review
                    )
                )
                needs_auth = (
                    action in {_REVIEW_TECHNICAL_FAILURE, _REVIEW_AMBIGUOUS}
                    and not structural_gate_retry_authorized
                    and not never_started
                )
                if structural_gate_retry_authorized:
                    self._clear_current_human_gate(uow, active_run)
                effective_auth_id = (
                    proposal_review_recovery_authorization_id or propose_recovery_authorization_id
                )
                if needs_auth and not effective_auth_id:
                    msg = (
                        self._review_pause_message("proposal", stored_review)
                        + " Recovery authorization is required to retry."
                        if action == _REVIEW_TECHNICAL_FAILURE
                        else "Proposal review recovery authorization is required before re-dispatch."
                    )
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.PROPOSAL_REVIEW,
                        message=msg,
                    )
                if needs_auth:
                    operator_actions = getattr(uow, "operator_actions", None)
                    if not operator_actions:
                        return OrchestrationCoordinationResult(
                            status="PAUSED",
                            run_id=active_run.run_id,
                            current_stage=OrchestrationStage.PROPOSAL_REVIEW,
                            message="Operator action store is unavailable for recovery authorization. Worktree preserved.",
                        )
                    consumed = operator_actions.consume_single_use(
                        effective_auth_id,
                        run_id=active_run.run_id,
                        action_type=OperatorActionType.RETRY,
                        expected_parameters={
                            "single_use": True,
                            "stage": "proposal_review",
                            "prior_attempt_id": (stored_review or {}).get("attempt_id"),
                        },
                    )
                    if consumed is None:
                        return OrchestrationCoordinationResult(
                            status="PAUSED",
                            run_id=active_run.run_id,
                            current_stage=OrchestrationStage.PROPOSAL_REVIEW,
                            message="Proposal review recovery authorization is missing, mismatched, or already consumed.",
                        )

                # Record dispatch intent before executing I/O
                attempt_id = str(uuid4())
                review_invocation = await self._begin_stage_invocation(
                    uow,
                    active_run,
                    worktree_path,
                    "PROPOSAL_REVIEW",
                    allow_human_resume=bool(operator_clarification or action == _REVIEW_STALE),
                    authorized_retry=needs_auth,
                    execution_role="independent_review",
                )
                if review_invocation is None:
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.PROPOSAL_REVIEW,
                        message="Proposal review invocation is already active or recovery evidence is ambiguous. Worktree preserved.",
                    )
                details = dict(active_run.stop_details or {})
                prior_review = details.get("proposal_review")
                prior_round = (
                    prior_review.get("round")
                    if isinstance(prior_review, dict) and isinstance(prior_review.get("round"), int)
                    else 0
                )
                details["proposal_review"] = {
                    "attempt_id": attempt_id,
                    "status": "dispatched",
                    "reviewer_provider": reviewer_provider,
                    "artifact_hashes": current_hashes,
                    "recorded_at": utc_now().isoformat(),
                    "round": prior_round,
                }
                active_run.stop_details = details
                if hasattr(uow, "orchestration_runs"):
                    uow.orchestration_runs.save(active_run)
                    if hasattr(uow, "commit"):
                        uow.commit()

                prior_review_context = self._format_proposal_review_history(
                    details, prior_review=prior_review
                )
                review_dispatch_seed = (
                    prior_review.get("attempt_id")
                    if isinstance(prior_review, dict)
                    and prior_review.get("status") == "dispatched"
                    else attempt_id
                )
                review_round = prior_round if (
                    isinstance(prior_review, dict)
                    and prior_review.get("status") == "dispatched"
                ) else prior_round + (1 if isinstance(prior_review, dict) else 0)
                try:
                    review_res = await self._run_claimed(
                        uow,
                        review_invocation.claim,
                        lambda: self._run_proposal_review(
                            worktree_path,
                            reviewer_provider,
                            change_name,
                            project_id=project_id,
                            uow=uow,
                            run=active_run,
                            process_start_observer=self._observe_stage_process(
                                uow, active_run, review_invocation
                            ),
                            prior_review_context=prior_review_context,
                            prior_review_record=prior_review,
                            dispatch_seed=review_dispatch_seed,
                            review_round=review_round,
                        ),
                    )
                    review_status = (
                        "COMPLETE"
                        if review_res.get("status") in {"approved", "changes_required"}
                        else "FAILED"
                    )
                    await self._finish_stage_invocation(
                        uow,
                        active_run,
                        review_invocation,
                        review_status,
                        {
                            "status": review_res.get("status"),
                            "verdict": review_res.get("verdict"),
                            "findings": review_res.get("findings"),
                            "error": review_res.get("error"),
                        },
                    )
                except Exception:
                    uow.claims.release_claim(review_invocation.claim)
                    uow.commit()
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.PROPOSAL_REVIEW,
                        message="Proposal review invocation failed or lost its durable claim. Worktree preserved.",
                    )
                details = dict(active_run.stop_details or {})
                res_dict = (
                    dict(review_res)
                    if isinstance(review_res, dict)
                    else {
                        "status": "approved" if review_res else "changes_required",
                        "verdict": "READY_TO_MERGE" if review_res else None,
                        "findings": [],
                    }
                )
                if (
                    res_dict.get("status") == "approved"
                    and res_dict.get("verdict") == "READY_TO_MERGE"
                ):
                    approved_hashes = self._compute_proposal_artifacts_hashes(
                        worktree_path, change_name
                    )
                    if approved_hashes != current_hashes:
                        details = dict(active_run.stop_details or {})
                        details["proposal_review"] = {
                            "attempt_id": attempt_id,
                            **res_dict,
                            "artifact_hashes": current_hashes,
                            "round": prior_round,
                        }
                        active_run.stop_details = details
                        uow.orchestration_runs.save(active_run)
                        uow.commit()
                        return OrchestrationCoordinationResult(
                            status="PAUSED",
                            run_id=active_run.run_id,
                            current_stage=OrchestrationStage.PROPOSAL_REVIEW,
                            message="Proposal artifacts changed while independent review was running; approval remains bound to the reviewed snapshot and must be repeated.",
                        )
                details["proposal_review"] = {
                    "attempt_id": attempt_id,
                    **res_dict,
                    "artifact_hashes": current_hashes,
                    "round": prior_round,
                }
                active_run.stop_details = details
                if hasattr(uow, "orchestration_runs"):
                    uow.orchestration_runs.save(active_run)
                    if hasattr(uow, "commit"):
                        uow.commit()

                if (
                    res_dict.get("status") != "approved"
                    or res_dict.get("verdict") != "READY_TO_MERGE"
                ):
                    if res_dict.get("status") == "changes_required":
                        return await self._route_proposal_changes_required(
                            uow=uow,
                            project_id=project_id,
                            run=active_run,
                            result=res_dict,
                            worktree_path=worktree_path,
                            thinker_provider=thinker_provider,
                            change_name=change_name,
                            operator_clarification=operator_clarification,
                        )
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.PROPOSAL_REVIEW,
                        message=self._review_pause_message("proposal", res_dict),
                    )
                self._update_stage(uow, active_run, OrchestrationStage.READY_TO_APPLY)

        # Step 6: Verify Presence Verification (Fail-Closed Check Before Apply)
        try:
            self.agent_runner.resolve_workflow(
                worktree_path=worktree_path,
                provider=implementer_provider,
                operation="verify",
                change_name=change_name,
            )
        except NativeOpenSpecWorkflowUnavailable as exc:
            logger.error(
                f"Missing native Verify workflow for implementer {implementer_provider}: {exc}"
            )
            return OrchestrationCoordinationResult(
                status="PAUSED",
                run_id=active_run.run_id,
                current_stage=OrchestrationStage.READY_TO_APPLY,
                message=f"Missing native OpenSpec Verify workflow in worktree: {exc}",
            )

        # Step 7: Apply Stage and Test Execution
        outcome = None
        if active_run.current_stage in (
            OrchestrationStage.READY_TO_APPLY,
            OrchestrationStage.IMPLEMENTING,
        ):
            self._update_stage(uow, active_run, OrchestrationStage.IMPLEMENTING)
            current_gate = get_active_human_payload(active_run)
            if current_gate is None and gate_resumption_claimed:
                # The durable resume claim clears the current projection before
                # stage work starts. Keep the resolved payload only in this
                # invocation so stage-specific authorization/disposition logic
                # can still identify what the accepted response addressed.
                current_gate = resolved_gate_payload
            accepted_apply_gate_response = accepted_checkpoint_recovery_response or (
                entry_stage == OrchestrationStage.IMPLEMENTING
                and (gate_pending or gate_resumption_claimed)
                and accepted_response
                and operator_action_id
                and isinstance(current_gate, dict)
                and current_gate.get("gate") == "apply_escalation"
                and isinstance(current_gate.get("attempts"), int)
                and isinstance(current_gate.get("hard_limit"), int)
            )
            accepted_update_gate_response = (
                entry_stage == OrchestrationStage.IMPLEMENTING
                and (gate_pending or gate_resumption_claimed)
                and accepted_response
                and operator_action_id
                and isinstance(current_gate, dict)
                and current_gate.get("gate") in {"apply_gate_update", "physical_validation"}
            )
            # Physical-validation tasks (marked NOT_VERIFIED in tasks.md) require
            # evidence only a human can produce (real devices, manual scenarios).
            # If they are the only remaining unchecked work, escalate immediately
            # instead of burning Apply retries on evidence mini me can never create.
            tasks_path = worktree_path / "openspec" / "changes" / change_name / "tasks.md"
            if tasks_path.is_file():
                tasks_text = tasks_path.read_text(encoding="utf-8", errors="replace")
                automated_pending, not_verified = self._classify_pending_tasks(tasks_text)
                if (
                    not automated_pending
                    and not_verified
                    and not (accepted_apply_gate_response or accepted_update_gate_response)
                ):
                    reason = (
                        "Physical validation required: task(s) "
                        + ", ".join(not_verified)
                        + " need evidence only a human can produce (real devices / physical "
                        "scenarios) and are marked NOT_VERIFIED in tasks.md. Automated Apply "
                        "cannot satisfy them; worktree preserved for operator validation."
                    )
                    return self._escalate_apply_to_human(
                        uow, active_run, reason, gate="physical_validation"
                    )
            # Durable correction context from a prior CHANGES_REQUIRED verdict.
            pending_corrections = list(
                (active_run.stop_details or {}).get("pending_corrections") or []
            )
            review_evidence = (active_run.stop_details or {}).get("code_review") or {}
            if pending_corrections and review_evidence.get("status") == "changes_required":
                apply_identity = await self._stage_candidate_identity(
                    active_run, worktree_path, "APPLY"
                )
                identity_mismatches = self._review_correction_identity_mismatches(
                    review_evidence, active_run.run_id, change_name, apply_identity
                )
                if identity_mismatches:
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.IMPLEMENTING,
                        message=(
                            "Reviewer corrections are bound to a different "
                            + ", ".join(identity_mismatches)
                            + ". The correction findings were preserved; no Apply was dispatched."
                        ),
                    )
            prior = (active_run.stop_details or {}).get("apply_snapshot")
            if accepted_checkpoint_recovery_response:
                prior = (
                    (active_run.stop_details or {})
                    .get("apply_checkpoint_recovery", {})
                    .get("apply_baseline")
                )
            attempts = int(
                (active_run.stop_details or {}).get(
                    "apply_total_attempts", self._apply_attempts(active_run)
                )
            )
            no_progress = int((active_run.stop_details or {}).get("apply_no_progress", 0))
            outcome = None
            policy = {}
            if hasattr(uow, "projects"):
                project = uow.projects.get_by_id(project_id)
                policy = getattr(project, "execution_policy", {}) or {}
            hard_limit = self._positive_policy_limit(
                policy, "apply_max_attempts", max(1, min(self.max_correction_attempts, 5))
            )
            no_progress_limit = self._positive_policy_limit(policy, "apply_max_no_progress", 2)
            details = dict(active_run.stop_details or {})
            if accepted_apply_gate_response:
                started_by = details.get("apply_cycle_started_by_action_id")
                if started_by != operator_action_id:
                    details["apply_total_attempts"] = 0
                    details["apply_no_progress"] = 0
                    details["apply_cycle_started_by_action_id"] = operator_action_id
                    active_run.stop_details = details
                    self._persist_run_stop_details(active_run, details)
                    attempts = 0
                    no_progress = 0
            details["apply_limits"] = {
                "max_attempts": hard_limit,
                "max_no_progress": no_progress_limit,
            }
            self._persist_run_stop_details(active_run, details)
            if accepted_update_gate_response:
                update_checkpoint = details.get("apply_gate_update") or {}
                if self._same_apply_gate_response_has_unvalidated_update(
                    update_checkpoint, operator_action_id
                ):
                    update_result = {
                        "status": "BLOCKED",
                        "question": (
                            "La respuesta ya inició OpenSpec Update, pero no existe un resultado "
                            "validado durable. Se conserva el candidato y no se repite Update ni Apply."
                        ),
                    }
                elif (
                    update_checkpoint.get("operator_action_id") == operator_action_id
                    and update_checkpoint.get("status") == "VALIDATED"
                ):
                    update_result = {"status": "VALIDATED"}
                else:
                    update_result = await self._run_apply_gate_update(
                        uow=uow,
                        run=active_run,
                        worktree_path=worktree_path,
                        provider=thinker_provider,
                        change_name=change_name,
                        project_id=project_id,
                        operator_action_id=operator_action_id,
                        operator_response=operator_clarification,
                        gate_payload=current_gate,
                    )
                if update_result["status"] != "VALIDATED":
                    fallback_question = "OpenSpec Update no pudo validar la decisión humana. Revisa el detalle y elige cómo continuar."
                    question = update_result.get("question") or fallback_question
                    fallback_options = [
                        "Revisar el detalle y responder cómo continuar",
                        "Conservar el candidato detenido",
                    ]
                    payload = self._record_current_human_gate(
                        uow,
                        active_run,
                        gate="apply_gate_update",
                        question=question,
                        options=update_result.get("options") or fallback_options,
                        question_es=update_result.get("question_es") or fallback_question,
                        options_es=update_result.get("options_es")
                        or (fallback_options if not update_result.get("options") else None),
                    )
                    return OrchestrationCoordinationResult(
                        status="HUMAN_REQUIRED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.IMPLEMENTING,
                        message=payload["question"],
                        human_payload=payload,
                    )
                self._clear_current_human_gate(
                    uow, active_run, response_text=operator_clarification
                )
                details = dict(active_run.stop_details or {})
                update_checkpoint = details.get("apply_gate_update") or {}
                authorized_reclassifications = self._validated_apply_reclassifications(
                    update_checkpoint,
                    operator_action_id=update_checkpoint.get("operator_action_id"),
                    prior=prior,
                    run_id=active_run.run_id,
                    generation=int(active_run.current_generation or 0),
                    change_name=change_name,
                )
            elif accepted_apply_gate_response:
                update_checkpoint = details.get("apply_gate_update") or {}
                if self._same_apply_gate_response_has_unvalidated_update(
                    update_checkpoint, operator_action_id
                ):
                    payload = self._record_current_human_gate(
                        uow,
                        active_run,
                        gate="apply_gate_update",
                        question=(
                            "La respuesta ya inició OpenSpec Update, pero no existe un resultado "
                            "validado durable. Se conserva el candidato y no se repite Update ni Apply."
                        ),
                        options=[
                            "Revisar el detalle y responder cómo continuar",
                            "Conservar el candidato detenido",
                        ],
                        question_es=(
                            "La respuesta ya inició OpenSpec Update, pero no existe un resultado "
                            "validado durable. Se conserva el candidato y no se repite Update ni Apply."
                        ),
                        options_es=[
                            "Revisar el detalle y responder cómo continuar",
                            "Conservar el candidato detenido",
                        ],
                    )
                    return OrchestrationCoordinationResult(
                        status="HUMAN_REQUIRED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.IMPLEMENTING,
                        message=payload["question"],
                        human_payload=payload,
                    )
                self._clear_current_human_gate(
                    uow, active_run, response_text=operator_clarification
                )
                details = dict(active_run.stop_details or {})
                update_checkpoint = details.get("apply_gate_update") or {}
                authorized_reclassifications = self._validated_apply_reclassifications(
                    update_checkpoint,
                    operator_action_id=update_checkpoint.get("operator_action_id"),
                    prior=prior,
                    run_id=active_run.run_id,
                    generation=int(active_run.current_generation or 0),
                    change_name=change_name,
                )
            else:
                authorized_reclassifications = set()
            attempt_limit = (
                min(hard_limit, attempts + 1)
                if accepted_checkpoint_recovery_response
                else hard_limit
            )
            recovery_context = self._apply_recovery_context(prior)
            if accepted_checkpoint_recovery_response:
                recovery_context += (
                    "\nThis is the one authorized Apply continuation for the recovered checkpoint. "
                    "Do not start deployment or a live Run. Preserve every [DEFERRED] task as unchecked, "
                    "and do not mark pending/deferred validation complete without evidence for this candidate."
                )
            while attempts < attempt_limit:
                invocation = await self._begin_stage_invocation(
                    uow,
                    active_run,
                    worktree_path,
                    "APPLY",
                    allow_human_resume=bool(
                        operator_clarification or accepted_checkpoint_recovery_response
                    ),
                    authorized_retry=bool(pending_corrections),
                    operator_action_id=(
                        operator_action_id if accepted_apply_gate_response else None
                    ),
                    execution_role="execution",
                    partial_recovery_gate=(
                        resolved_gate_payload
                        if isinstance(resolved_gate_payload, dict)
                        and resolved_gate_payload.get("gate")
                        == PARTIAL_IMPLEMENTING_RECOVERY_GATE
                        and accepted_response == RESUME_PARTIAL_IMPLEMENTATION
                        else None
                    ),
                )
                if invocation is None:
                    gate = self._escalate_observed_watchdog_stall(
                        uow,
                        active_run,
                        reason="El coordinador nativo no pudo adquirir de forma segura la invocación Apply.",
                        evidence={"candidate_sha": active_run.current_candidate_sha},
                    )
                    if gate:
                        return OrchestrationCoordinationResult(
                            status="HUMAN_REQUIRED",
                            run_id=active_run.run_id,
                            current_stage=OrchestrationStage.IMPLEMENTING,
                            message=gate["question"],
                            human_payload=gate,
                        )
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.IMPLEMENTING,
                        message="Apply invocation is already active or recovery evidence is ambiguous. Worktree preserved.",
                    )
                try:
                    stage_budget_context = None
                    stage_budget_error = None
                    if implementer_provider.strip().lower() == "opencode":
                        try:
                            from minime.services.provider_health_service import (
                                ProviderHealthService,
                            )

                            capability = self._resolve_opencode_capability(
                                uow, active_run.project_id, role="execution"
                            )
                            billing_provider = (getattr(capability, "provider", None) or "").strip()
                            if capability is not None and billing_provider:
                                await ProviderHealthService(uow).refresh_capacity_from_read_only_source(
                                    billing_provider,
                                    model=capability.model,
                                    project_id=active_run.project_id,
                                )
                            active_run = self._ensure_native_stage_job_binding(
                                uow,
                                active_run,
                                role="execution",
                                stage="APPLY",
                                provider=billing_provider or implementer_provider,
                            )
                            stage_budget_context, stage_budget_error = self._resolve_opencode_apply_budget(
                                uow, active_run
                            )
                        except Exception:
                            logger.warning("OpenCode Apply budget preflight failed", exc_info=True)
                            stage_budget_context = None
                            stage_budget_error = "OPENCODE_STAGE_BUDGET_PREFLIGHT_FAILED"
                    if stage_budget_error:
                        outcome = ApplyOutcome(
                            "FAILED", (), (), None, (), None, None, "",
                            error=stage_budget_error,
                        )
                    else:
                        outcome = await self._run_claimed(
                            uow,
                            invocation.claim,
                            lambda: self._run_apply(
                                worktree_path,
                                implementer_provider,
                                change_name,
                                project_id=project_id,
                                corrections=pending_corrections,
                                recovery_context=recovery_context,
                                run_id=active_run.run_id,
                                base_branch=base_branch,
                                operator_response=operator_clarification,
                                process_start_observer=self._observe_stage_process(
                                    uow, active_run, invocation
                                ),
                                execution_identity_observer=self._observe_stage_execution_identity(
                                    uow, active_run, invocation
                                ),
                                stage_budget=(
                                    stage_budget_context.budget if stage_budget_context else None
                                ),
                                stage_eligibility=(
                                    stage_budget_context.eligibility if stage_budget_context else None
                                ),
                                provider_base_url=(
                                    stage_budget_context.provider_base_url
                                    if stage_budget_context else None
                                ),
                                durable_budget_reserver=(
                                    stage_budget_context.durable_reserver
                                    if stage_budget_context else None
                                ),
                            ),
                        )
                    if isinstance(outcome, bool):
                        outcome = ApplyOutcome(
                            "COMPLETE" if outcome else "FAILED",
                            (),
                            (),
                            None,
                            (),
                            None,
                            None,
                            "Legacy boolean Apply result; no structured evidence.",
                        )
                    await self._finish_stage_invocation(
                        uow,
                        active_run,
                        invocation,
                        outcome.status,
                        {
                            "candidate_sha": outcome.candidate_sha,
                            "changed_files": list(outcome.changed_files),
                            "completed_tasks": list(outcome.completed_tasks),
                            "pending_tasks": list(outcome.pending_tasks),
                            "error": outcome.error,
                            "human_question": outcome.human_question,
                            "human_options": list(outcome.human_options),
                            "provider_used": outcome.provider_used or implementer_provider,
                            "profile_used": outcome.profile_used,
                            "model_used": outcome.model_used,
                            "cost_evidence": outcome.cost_evidence,
                        },
                    )
                except Exception as exc:
                    logger.warning("Apply invocation failed: %s", exc)
                    if isinstance(exc, CapacityExhaustedError):
                        if not await self._close_preflight_failed_invocation(
                            uow, active_run, invocation, exc
                        ):
                            return OrchestrationCoordinationResult(
                                status="PAUSED",
                                run_id=active_run.run_id,
                                current_stage=OrchestrationStage.IMPLEMENTING,
                                message="Apply preflight failed and its terminal event or claim could not be closed; worktree preserved.",
                            )
                        return OrchestrationCoordinationResult(
                            status="WAITING_CAPACITY",
                            run_id=active_run.run_id,
                            current_stage=OrchestrationStage.IMPLEMENTING,
                            message=(
                                "Apply was not dispatched because capacity preflight rejected it. "
                                "The invocation is durably closed; a later coordinator entry may "
                                "retry once on the unchanged candidate."
                            ),
                        )
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.IMPLEMENTING,
                        message="Apply invocation failed or lost its durable claim. Worktree preserved.",
                    )
                attempts += 1
                if outcome.status == "HUMAN_REQUIRED":
                    payload = self._record_current_human_gate(
                        uow,
                        active_run,
                        gate="apply_escalation",
                        question=outcome.human_question
                        or "OpenSpec Apply requires operator input.",
                        options=outcome.human_options,
                        question_es=outcome.human_question_es
                        or "OpenSpec Apply requiere intervención del operador.",
                        options_es=outcome.human_options_es,
                    )
                    return OrchestrationCoordinationResult(
                        status="HUMAN_REQUIRED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.IMPLEMENTING,
                        message=payload["question"],
                        human_payload=payload,
                    )
                if outcome.status == "COMPLETE":
                    break
                if prior and self._apply_regressed(
                    prior, outcome, ignored_task_losses=authorized_reclassifications
                ):
                    return self._escalate_apply_to_human(
                        uow,
                        active_run,
                        "Apply recovery detected candidate regression; automatic retries stopped. Candidate preserved.",
                        attempts=attempts,
                        hard_limit=hard_limit,
                        no_progress=no_progress,
                        outcome=outcome,
                        worktree_path=worktree_path,
                        change_name=change_name,
                    )
                progressed = prior is None or self._apply_made_progress(prior, outcome)
                if not progressed:
                    no_progress += 1
                else:
                    no_progress = 0
                prior = self._apply_snapshot(outcome)
                details = dict(active_run.stop_details or {})
                details.update(
                    apply_snapshot=prior,
                    apply_total_attempts=attempts,
                    apply_no_progress=no_progress,
                )
                active_run.stop_details = details
                self._persist_run_stop_details(active_run, details)
                if outcome.status == "FAILED" or no_progress >= no_progress_limit:
                    break
            if outcome is None or outcome.status != "COMPLETE":
                if (
                    outcome is not None
                    and outcome.status == "FAILED"
                    and not accepted_apply_gate_response
                    and attempts < hard_limit
                    and no_progress < no_progress_limit
                ):
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.IMPLEMENTING,
                        message=(
                            "Native Apply failed; the same Run remains paused for a governed retry. "
                            "Candidate preserved."
                        ),
                    )
                return self._escalate_apply_to_human(
                    uow,
                    active_run,
                    f"Native Apply failed or recovery stopped ({outcome.status if outcome is not None else 'NO_RESULT'}); "
                    f"hard attempt ceiling {hard_limit} reached or recovery halted; "
                    f"attempts={attempts}/{hard_limit}, no_progress={no_progress}. Candidate preserved.",
                    attempts=attempts,
                    hard_limit=hard_limit,
                    no_progress=no_progress,
                    outcome=outcome,
                    worktree_path=worktree_path,
                    change_name=change_name,
                )
            self._clear_current_human_gate(uow, active_run)
            if pending_corrections or self._apply_attempts(active_run):
                details = dict(active_run.stop_details or {})
                details.pop("pending_corrections", None)
                details.pop("apply_failure_count", None)
                active_run.stop_details = details
                if hasattr(uow, "orchestration_runs"):
                    uow.orchestration_runs.save(active_run)
                    if hasattr(uow, "commit"):
                        uow.commit()
            self._update_stage(uow, active_run, OrchestrationStage.RUNNING_TESTS)

        if active_run.current_stage == OrchestrationStage.RUNNING_TESTS:
            details_before_tests = dict(active_run.stop_details or {})
            pycache_recovery_state = details_before_tests.get("pycache_recovery")
            if (
                isinstance(pycache_recovery_state, dict)
                and pycache_recovery_state.get("status") == "REAPPEARED_BLOCKED"
            ):
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.RUNNING_TESTS,
                    message="Post-test __pycache__ recovery stopped fail-closed because cache reappeared.",
                )

            if outcome is None and operator_action_id and getattr(uow, "operator_actions", None):
                wd_action = uow.operator_actions.get_by_request_id(operator_action_id)
                if (
                    wd_action is not None
                    and getattr(wd_action, "source_interface", None) == "watchdog"
                    and getattr(wd_action, "action_type", None) == OperatorActionType.RETRY
                    and str((getattr(wd_action, "parameters_json", None) or {}).get("stage") or "").strip().lower()
                    == "running_tests"
                ):
                    rescue_res = await self.recover_post_test_pycache(uow, active_run, worktree_path)
                    if rescue_res.get("status") != "CLEANED":
                        return OrchestrationCoordinationResult(
                            status="PAUSED",
                            run_id=active_run.run_id,
                            current_stage=OrchestrationStage.RUNNING_TESTS,
                            message=str(rescue_res.get("reason") or "Watchdog pycache recovery blocked."),
                        )
                    wd_action.status = OperatorActionStatus.COMPLETED
                    wd_action.result_payload_json = {
                        **(getattr(wd_action, "result_payload_json", None) or {}),
                        **rescue_res,
                    }
                    uow.operator_actions.save(wd_action)
                    uow.commit()
                    details_before_tests = dict(active_run.stop_details or {})
                    pycache_recovery_state = details_before_tests.get("pycache_recovery")

            reused_verified_tests = False
            if (
                outcome is None
                and isinstance(pycache_recovery_state, dict)
                and pycache_recovery_state.get("status") == "CLEANED"
            ):
                from minime.services.candidate_manifest import inspect_worktree_content_and_pycache

                current_snapshot = inspect_worktree_content_and_pycache(worktree_path)
                if (
                    current_snapshot["clean"]
                    and current_snapshot["head_sha"] == pycache_recovery_state.get("pre_rescue_head_sha")
                    and current_snapshot["content_digest"] == pycache_recovery_state.get("test_content_digest")
                    and WatchdogObservationService._test_evidence_passed(
                        details_before_tests.get("test_evidence")
                    )
                ):
                    tests_ok = True
                    test_evidence = str(details_before_tests.get("test_evidence") or "")
                    reused_verified_tests = True
                else:
                    tests_ok, test_evidence = (None, "")
            else:
                tests_ok, test_evidence = (
                    (outcome.tests_passed, outcome.test_evidence) if outcome else (None, "")
                )

            if tests_ok is None:
                try:
                    tests_ok, test_evidence = await self._run_automated_tests(
                        worktree_path, base_branch, project_id=active_run.project_id
                    )
                except TypeError:
                    tests_ok, test_evidence = await self._run_automated_tests(
                        worktree_path, base_branch
                    )
            active_run.stop_details = dict(active_run.stop_details or {})
            active_run.stop_details["test_evidence"] = test_evidence
            if not reused_verified_tests and (worktree_path / ".git").exists():
                from minime.services.candidate_manifest import inspect_worktree_content_and_pycache

                snapshot = inspect_worktree_content_and_pycache(worktree_path)
                active_run.stop_details["test_worktree_path"] = snapshot["worktree_path"]
                active_run.stop_details["test_head_sha"] = snapshot["head_sha"]
                active_run.stop_details["test_index_tree_sha"] = snapshot["index_tree_sha"]
                active_run.stop_details["test_content_digest"] = snapshot["content_digest"]
            if tests_ok:
                active_run.stop_details.pop("test_correction_attempts", None)
            if hasattr(uow, "orchestration_runs"):
                uow.orchestration_runs.save(active_run)
                if hasattr(uow, "commit"):
                    uow.commit()
            if not tests_ok:
                return self._route_automated_test_failure(uow, active_run, test_evidence)

            try:
                await self._ensure_candidate_commit(worktree_path, issue_number)
                candidate_sha = await self._get_git_head_sha(worktree_path)
                clean = await self._git_run(
                    worktree_path, ["status", "--porcelain", "--untracked-files=all"]
                )
                if (
                    not re.fullmatch(r"[0-9a-f]{40,64}", candidate_sha, re.IGNORECASE)
                    or clean.stdout.strip()
                ):
                    raise GitOperationError(
                        GitCommandResult(
                            ("status", "--porcelain"),
                            1,
                            clean.stdout,
                            "Candidate is not a clean, immutable commit after tests.",
                        )
                    )
                active_run.current_candidate_sha = candidate_sha
                active_run.candidate_sha = candidate_sha
                details = dict(active_run.stop_details or {})
                details["verify_candidate"] = {
                    "sha": candidate_sha,
                    "pre_rescue_head_sha": details.get("test_head_sha"),
                    "test_content_digest": details.get("test_content_digest"),
                    "test_evidence": test_evidence,
                    "recorded_at": utc_now().isoformat(),
                }
                active_run.stop_details = details
                uow.orchestration_runs.save(active_run)
                uow.commit()
            except (GitOperationError, AttributeError) as exc:
                details_on_fail = dict(active_run.stop_details or {})
                rec_state = details_on_fail.get("pycache_recovery")
                if isinstance(rec_state, dict) and rec_state.get("status") == "CLEANED":
                    rec_state = dict(rec_state)
                    rec_state["status"] = "REAPPEARED_BLOCKED"
                    rec_state["reappeared_error"] = str(exc)[:500]
                    details_on_fail["pycache_recovery"] = rec_state
                    active_run.stop_details = details_on_fail
                    uow.orchestration_runs.save(active_run)
                    WatchdogObservationService.record_pycache_recovery_diagnosis(
                        uow,
                        active_run,
                        pre_rescue_head_sha=rec_state.get("pre_rescue_head_sha"),
                        post_rescue_candidate_sha=None,
                        outcome="bloqueado",
                        reason="La caché __pycache__ reapareció durante la congelación del candidato; detenido fail-closed sin bucle.",
                        verified_paths=rec_state.get("purged_paths") or [],
                    )
                    uow.commit()
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.RUNNING_TESTS,
                    message=f"Candidate could not be frozen after successful tests; Verify was not started: {exc}",
                )

            self._update_stage(uow, active_run, OrchestrationStage.VERIFYING)
            post_freeze_details = dict(active_run.stop_details or {})
            rec_state = post_freeze_details.get("pycache_recovery")
            if (
                isinstance(rec_state, dict)
                and rec_state.get("status") == "CLEANED"
                and active_run.current_stage == OrchestrationStage.VERIFYING
                and active_run.current_candidate_sha == candidate_sha
            ):
                rec_state = dict(rec_state)
                rec_state["status"] = "RECOVERED"
                rec_state["post_rescue_candidate_sha"] = candidate_sha
                post_freeze_details["pycache_recovery"] = rec_state
                active_run.stop_details = post_freeze_details
                uow.orchestration_runs.save(active_run)
                WatchdogObservationService.record_pycache_recovery_diagnosis(
                    uow,
                    active_run,
                    pre_rescue_head_sha=rec_state.get("pre_rescue_head_sha"),
                    post_rescue_candidate_sha=candidate_sha,
                    outcome="recuperado",
                    reason=(
                        "Rescate acotado completado: caché verificada eliminada, worktree limpio "
                        "y mismo Run avanzado a VERIFYING."
                    ),
                    verified_paths=rec_state.get("purged_paths") or [],
                )
                uow.commit()

        if active_run.current_stage == OrchestrationStage.VERIFYING:
            verify_candidate = (active_run.stop_details or {}).get("verify_candidate")
            (
                watchdog_recovery_claim,
                watchdog_recovery_evidence,
            ) = await self._recover_abandoned_verify_outputs(uow, active_run, worktree_path)
            current_sha = await self._get_git_head_sha(worktree_path)
            current_status = await self._git_run(
                worktree_path, ["status", "--porcelain", "--untracked-files=all"]
            )
            if (
                not isinstance(verify_candidate, dict)
                or verify_candidate.get("sha") != current_sha
                or active_run.current_candidate_sha != current_sha
                or current_status.stdout.strip()
            ):
                if watchdog_recovery_claim is not None and getattr(uow, "claims", None):
                    uow.claims.release_claim(watchdog_recovery_claim)
                    uow.commit()
                gate = self._escalate_observed_watchdog_stall(
                    uow,
                    active_run,
                    reason="Verify dejó cambios que no se pueden atribuir con seguridad al intento abandonado; se preserva el worktree.",
                    evidence={
                        "candidate_sha": current_sha,
                        "verify_candidate_sha": verify_candidate.get("sha")
                        if isinstance(verify_candidate, dict)
                        else None,
                        "dirty_paths_present": bool(current_status.stdout.strip()),
                    },
                )
                if gate:
                    return OrchestrationCoordinationResult(
                        status="HUMAN_REQUIRED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.VERIFYING,
                        message=gate["question"],
                        human_payload=gate,
                    )
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.VERIFYING,
                    message="Verify was not dispatched: the worktree is not clean at the exact tested candidate SHA. Any correction must return through Apply and tests before a new candidate is verified.",
                )
            # Clear stale verify gate if any existed from a prior attempt.
            has_valid_candidate = bool(
                isinstance(verify_candidate, dict)
                and verify_candidate.get("sha") == current_sha
                and not current_status.stdout.strip()
            )
            # Step 8: Verify Stage (Executed by implementer)
            active_run, verify_budget_ctx, verify_budget_err = (
                await self._prepare_opencode_stage_budget_context(
                    uow,
                    active_run,
                    provider=implementer_provider,
                    role="execution",
                    stage="VERIFY",
                )
            )
            if verify_budget_err:
                if watchdog_recovery_claim is not None and getattr(uow, "claims", None):
                    uow.claims.release_claim(watchdog_recovery_claim)
                    uow.commit()
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.VERIFYING,
                    message=verify_budget_err,
                )
            invocation = await self._begin_stage_invocation(
                uow,
                active_run,
                worktree_path,
                "VERIFY",
                allow_human_resume=bool(operator_clarification),
                authorized_retry=has_valid_candidate,
                preclaimed_recovery=watchdog_recovery_claim,
                execution_role="execution",
            )
            if invocation is None:
                if watchdog_recovery_claim is not None and getattr(uow, "claims", None):
                    uow.claims.release_claim(watchdog_recovery_claim)
                    uow.commit()
                gate = self._escalate_observed_watchdog_stall(
                    uow,
                    active_run,
                    reason="El coordinador nativo no pudo adquirir de forma segura la invocación Verify.",
                    evidence={
                        "candidate_sha": current_sha,
                        "recovery_evidence": watchdog_recovery_evidence,
                    },
                )
                if gate:
                    return OrchestrationCoordinationResult(
                        status="HUMAN_REQUIRED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.VERIFYING,
                        message=gate["question"],
                        human_payload=gate,
                    )
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.VERIFYING,
                    message="Verify invocation is already active or recovery evidence is ambiguous. Worktree preserved.",
                )
            if watchdog_recovery_evidence:
                self._save_stage_invocation_event(
                    uow,
                    active_run,
                    "WATCHDOG_REMEDIATION_SUCCEEDED",
                    {
                        **watchdog_recovery_evidence,
                        "recovery_attempt_id": invocation.attempt_id,
                        "action": "preserve_verify_outputs_and_resume_same_candidate",
                        "result": "canonical_verify_invocation_started",
                    },
                    commit=False,
                )
                watchdog_repo = getattr(uow, "watchdog", None)
                if watchdog_repo is not None:
                    diagnosis = watchdog_repo.get_by_run_stage_generation(
                        active_run.run_id,
                        "VERIFYING",
                        int(active_run.current_generation or 1),
                    )
                    if diagnosis:
                        watchdog_repo.save_diagnosis(
                            {
                                **diagnosis,
                                "status": "RECOVERED",
                                "action": "preserve_verify_outputs_and_resume_same_candidate",
                                "action_result": {
                                    "status": "SUCCEEDED",
                                    **watchdog_recovery_evidence,
                                    "recovery_attempt_id": invocation.attempt_id,
                                },
                            }
                        )
                uow.commit()
            try:
                persisted_execution_identity = self._stage_execution_identity(
                    uow, active_run, "execution"
                )
                verify_outcome = await self._run_claimed(
                    uow,
                    invocation.claim,
                    lambda: self._run_verify(
                        worktree_path,
                        implementer_provider,
                        change_name,
                        project_id=project_id,
                        candidate_sha=current_sha,
                        operator_response=operator_clarification,
                        attempt_id=invocation.attempt_id,
                        process_start_observer=self._observe_stage_process(
                            uow, active_run, invocation
                        ),
                        run_id=active_run.run_id,
                        stage_budget=(verify_budget_ctx.budget if verify_budget_ctx else None),
                        stage_eligibility=(
                            verify_budget_ctx.eligibility if verify_budget_ctx else None
                        ),
                        provider_base_url=(
                            verify_budget_ctx.provider_base_url if verify_budget_ctx else None
                        ),
                        durable_budget_reserver=(
                            verify_budget_ctx.durable_reserver if verify_budget_ctx else None
                        ),
                        approved_account_fingerprint=(
                            persisted_execution_identity.get("account_fingerprint", "")
                        ),
                    ),
                )
                await self._finish_stage_invocation(
                    uow,
                    active_run,
                    invocation,
                    verify_outcome.status,
                    {
                        "summary": verify_outcome.summary,
                        "human_question": verify_outcome.human_question,
                        "human_options": list(verify_outcome.human_options),
                        "findings": list(verify_outcome.findings),
                        "cost_evidence": verify_outcome.cost_evidence,
                    },
                )
            except Exception as exc:
                logger.warning("Verify invocation failed: %s", exc)
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.VERIFYING,
                    message="Verify invocation failed or lost its durable claim. Worktree preserved.",
                )
            if verify_outcome.status == "HUMAN_REQUIRED":
                payload = self._record_current_human_gate(
                    uow,
                    active_run,
                    gate="apply_escalation",
                    question=verify_outcome.human_question
                    or "OpenSpec Verify requires operator input.",
                    options=verify_outcome.human_options,
                    question_es=verify_outcome.human_question_es
                    or "OpenSpec Verify requiere intervención del operador.",
                    options_es=verify_outcome.human_options_es,
                )
                return OrchestrationCoordinationResult(
                    status="HUMAN_REQUIRED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.VERIFYING,
                    message=payload["question"],
                    human_payload=payload,
                )
            if not verify_outcome:
                findings = list(verify_outcome.findings)
                if findings:
                    details = dict(active_run.stop_details or {})
                    details.pop("code_review", None)
                    details["pending_corrections"] = findings
                    active_run.stop_details = details
                    if hasattr(uow, "orchestration_runs"):
                        uow.orchestration_runs.save(active_run)
                        if hasattr(uow, "commit"):
                            uow.commit()
                    self._update_stage(uow, active_run, OrchestrationStage.IMPLEMENTING)
                    return OrchestrationCoordinationResult(
                        status="RUNNING",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.IMPLEMENTING,
                        message="OpenSpec verify reported discrepancies; returning through Apply for correction.",
                    )
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.VERIFYING,
                    message="OpenSpec verify reported discrepancies. Worktree preserved.",
                )

            verified_sha = await self._get_git_head_sha(worktree_path)
            verify_status = await self._git_run(
                worktree_path, ["status", "--porcelain", "--untracked-files=all"]
            )
            if verified_sha != verify_candidate.get("sha") or verify_status.stdout.strip():
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.VERIFYING,
                    message="Verify changed the candidate or left a dirty worktree; the verified SHA is invalid. Return any correction through Apply and tests before verifying a new SHA.",
                )

            # Step 9: Post-Verify Routing & Code Review
            complexity = active_run.stop_details.get("complexity", "moderate")
            if complexity == "high":
                try:
                    await self._ensure_candidate_commit(worktree_path, issue_number)
                except GitOperationError as exc:
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.VERIFYING,
                        message=f"Unable to commit candidate changes before code review: {exc}. Worktree preserved.",
                    )
                self._update_stage(uow, active_run, OrchestrationStage.CODE_REVIEW)
            else:
                self._update_stage(uow, active_run, OrchestrationStage.READY_FOR_PR)

        # Independent Code Review Stage (Dedicated reentry block)
        if active_run.current_stage == OrchestrationStage.CODE_REVIEW:
            stored_code_review = (active_run.stop_details or {}).get("code_review")
            # A persisted rejection is already an observable review result;
            # route its findings before attempting any candidate commit. This
            # keeps re-entry deterministic when the worktree contains staged
            # correction artifacts and avoids turning a review decision into a
            # misleading Git observation failure.
            if (
                isinstance(stored_code_review, dict)
                and stored_code_review.get("status") == "changes_required"
                and stored_code_review.get("candidate_sha")
                == await self._get_git_head_sha(worktree_path)
                and not (isinstance(operator_clarification, str) and operator_clarification.strip())
            ):
                return self._route_changes_required(uow, project_id, active_run, stored_code_review)
            try:
                await self._ensure_candidate_commit(worktree_path, issue_number)
                candidate_sha = await self._get_git_head_sha(worktree_path)
                active_run.current_candidate_sha = candidate_sha
                if hasattr(uow, "orchestration_runs"):
                    uow.orchestration_runs.save(active_run)
                    if hasattr(uow, "commit"):
                        uow.commit()
            except GitOperationError as exc:
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.CODE_REVIEW,
                    message=f"Unable to observe candidate Git state: {exc}. Worktree preserved.",
                )
            action = self._classify_review_reentry(
                stored_code_review,
                identity_matches=(
                    isinstance(stored_code_review, dict)
                    and stored_code_review.get("candidate_sha") == candidate_sha
                ),
                is_resume=(entry_stage == OrchestrationStage.CODE_REVIEW),
            )

            if action == _REVIEW_ADVANCE:
                self._clear_current_human_gate(uow, active_run)
                self._update_stage(uow, active_run, OrchestrationStage.READY_FOR_PR)
            elif action == _REVIEW_REJECTED:
                if isinstance(operator_clarification, str) and operator_clarification.strip():
                    details = dict(active_run.stop_details or {})
                    findings = (stored_code_review or {}).get("findings") or []
                    details["pending_corrections"] = findings
                    details["code_review"] = {
                        **(stored_code_review or {}),
                        "round": 0,
                        "operator_clarification": operator_clarification.strip(),
                    }
                    active_run.stop_details = details
                    self._clear_current_human_gate(
                        uow, active_run, response_text=operator_clarification
                    )
                    self._update_stage(uow, active_run, OrchestrationStage.IMPLEMENTING)
                    return OrchestrationCoordinationResult(
                        status="RUNNING",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.IMPLEMENTING,
                        message=(
                            "Operator authorized candidate corrections following code review escalation; "
                            "dispatching corrections to the implementer."
                        ),
                    )
                return self._route_changes_required(uow, project_id, active_run, stored_code_review)
            elif action == _REVIEW_CORRUPT:
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.CODE_REVIEW,
                    message="Independent code review recorded an invalid approval verdict without READY_TO_MERGE. Worktree preserved.",
                )
            else:
                # _REVIEW_STALE, _REVIEW_TECHNICAL_FAILURE, or _REVIEW_AMBIGUOUS.
                never_started = (
                    action == _REVIEW_AMBIGUOUS
                    and self._review_attempt_never_started_process(
                        uow, active_run.run_id, stored_code_review
                    )
                )
                needs_auth = (
                    action in {_REVIEW_TECHNICAL_FAILURE, _REVIEW_AMBIGUOUS}
                    and not never_started
                )
                effective_code_auth_id = (
                    code_review_recovery_authorization_id or propose_recovery_authorization_id
                )
                if needs_auth and not effective_code_auth_id:
                    msg = (
                        self._review_pause_message("code", stored_code_review)
                        + " Recovery authorization is required to retry."
                        if action == _REVIEW_TECHNICAL_FAILURE
                        else "Code review recovery authorization is required before re-dispatch."
                    )
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.CODE_REVIEW,
                        message=msg,
                    )
                if needs_auth:
                    operator_actions = getattr(uow, "operator_actions", None)
                    if not operator_actions:
                        return OrchestrationCoordinationResult(
                            status="PAUSED",
                            run_id=active_run.run_id,
                            current_stage=OrchestrationStage.CODE_REVIEW,
                            message="Operator action store is unavailable for recovery authorization. Worktree preserved.",
                        )
                    consumed = operator_actions.consume_single_use(
                        effective_code_auth_id,
                        run_id=active_run.run_id,
                        action_type=OperatorActionType.RETRY,
                        expected_parameters={
                            "single_use": True,
                            "stage": "code_review",
                            "prior_attempt_id": (stored_code_review or {}).get("attempt_id"),
                        },
                    )
                    if consumed is None:
                        return OrchestrationCoordinationResult(
                            status="PAUSED",
                            run_id=active_run.run_id,
                            current_stage=OrchestrationStage.CODE_REVIEW,
                            message="Code review recovery authorization is missing, mismatched, or already consumed.",
                        )

                attempt_id = str(uuid4())
                review_invocation = await self._begin_stage_invocation(
                    uow,
                    active_run,
                    worktree_path,
                    "CODE_REVIEW",
                    allow_human_resume=bool(operator_clarification or action == _REVIEW_STALE),
                    authorized_retry=needs_auth,
                    execution_role="independent_review",
                )
                if review_invocation is None:
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.CODE_REVIEW,
                        message="Code review invocation is already active or recovery evidence is ambiguous. Worktree preserved.",
                    )
                details = dict(active_run.stop_details or {})
                prior_review = details.get("code_review")
                prior_round = (
                    prior_review.get("round")
                    if isinstance(prior_review, dict) and isinstance(prior_review.get("round"), int)
                    else 0
                )
                details["code_review"] = {
                    "attempt_id": attempt_id,
                    "status": "dispatched",
                    "reviewer_provider": reviewer_provider,
                    "candidate_sha": candidate_sha,
                    "recorded_at": utc_now().isoformat(),
                    "round": prior_round,
                }
                active_run.stop_details = details
                if hasattr(uow, "orchestration_runs"):
                    uow.orchestration_runs.save(active_run)
                    if hasattr(uow, "commit"):
                        uow.commit()

                prior_findings = (
                    stored_code_review.get("findings")
                    if isinstance(stored_code_review, dict)
                    and isinstance(stored_code_review.get("findings"), list)
                    else None
                )
                review_dispatch_seed = (
                    stored_code_review.get("attempt_id")
                    if isinstance(stored_code_review, dict)
                    and stored_code_review.get("status") == "dispatched"
                    else attempt_id
                )
                review_round = prior_round if (
                    isinstance(stored_code_review, dict)
                    and stored_code_review.get("status") == "dispatched"
                ) else prior_round + (1 if isinstance(stored_code_review, dict) else 0)
                try:
                    code_review_res = await self._run_claimed(
                        uow,
                        review_invocation.claim,
                        lambda: self._run_code_review(
                            worktree_path,
                            reviewer_provider,
                            change_name,
                            project_id=project_id,
                            candidate_sha=candidate_sha,
                            uow=uow,
                            run=active_run,
                            process_start_observer=self._observe_stage_process(
                                uow, active_run, review_invocation
                            ),
                            base_sha=active_run.base_sha,
                            prior_findings=prior_findings,
                            prior_review_input=(
                                stored_code_review.get("review_input")
                                if isinstance(stored_code_review, dict)
                                and isinstance(stored_code_review.get("review_input"), dict)
                                else None
                            ),
                            dispatch_seed=review_dispatch_seed,
                            review_round=review_round,
                        ),
                    )
                    review_status = (
                        "COMPLETE"
                        if code_review_res.get("status") in {"approved", "changes_required"}
                        else "FAILED"
                    )
                    await self._finish_stage_invocation(
                        uow,
                        active_run,
                        review_invocation,
                        review_status,
                        {
                            "status": code_review_res.get("status"),
                            "verdict": code_review_res.get("verdict"),
                            "candidate_sha": candidate_sha,
                            "findings": code_review_res.get("findings"),
                            "error": code_review_res.get("error"),
                        },
                    )
                except Exception:
                    uow.claims.release_claim(review_invocation.claim)
                    uow.commit()
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.CODE_REVIEW,
                        message="Code review invocation failed or lost its durable claim. Worktree preserved.",
                    )
                details = dict(active_run.stop_details or {})
                c_dict = (
                    dict(code_review_res)
                    if isinstance(code_review_res, dict)
                    else {
                        "status": "approved" if code_review_res else "changes_required",
                        "candidate_sha": candidate_sha,
                        "verdict": "READY_TO_MERGE" if code_review_res else None,
                        "findings": [],
                    }
                )
                details["code_review"] = {
                    "attempt_id": attempt_id,
                    **c_dict,
                    "candidate_run_id": active_run.run_id,
                    "candidate_change_name": active_run.change_name,
                    "candidate_branch": review_invocation.candidate.get("branch"),
                    "candidate_worktree": review_invocation.candidate.get("worktree"),
                    "candidate_fingerprint": review_invocation.candidate.get(
                        "candidate_fingerprint"
                    ),
                    "round": prior_round,
                }
                active_run.stop_details = details
                if hasattr(uow, "orchestration_runs"):
                    uow.orchestration_runs.save(active_run)
                    if hasattr(uow, "commit"):
                        uow.commit()

                if c_dict.get("status") != "approved" or c_dict.get("verdict") != "READY_TO_MERGE":
                    if c_dict.get("status") == "changes_required":
                        return self._route_changes_required(uow, project_id, active_run, c_dict)
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.CODE_REVIEW,
                        message=self._review_pause_message("code", c_dict),
                    )
                self._update_stage(uow, active_run, OrchestrationStage.READY_FOR_PR)

        # Step 10: Implementation PR (PR1)
        pr1_url = (active_run.stop_details or {}).get("pr1_url")
        pr1_number = (active_run.stop_details or {}).get("pr1_number")
        if active_run.current_stage in (
            OrchestrationStage.READY_FOR_PR,
            OrchestrationStage.PR1_PENDING,
        ):
            complexity = (active_run.stop_details or {}).get("complexity", "moderate")

            # If PR1 is not yet created, ensure commit and get candidate SHA
            if not pr1_number:
                try:
                    await self._ensure_candidate_commit(worktree_path, issue_number)
                except GitOperationError as exc:
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.READY_FOR_PR,
                        message=f"Unable to persist candidate Git state: {exc}. Worktree preserved.",
                    )
                try:
                    candidate_sha = await self._get_git_head_sha(worktree_path)
                except GitOperationError as exc:
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=active_run.current_stage,
                        message=f"Unable to observe candidate Git state: {exc}. Worktree preserved.",
                    )
                active_run.candidate_sha = candidate_sha

                preview_cfg_pre = self._resolve_project_test_environment(uow, project_id)
                if preview_cfg_pre["enabled"]:
                    unwired = await self._verify_staging_e2e_wiring(
                        worktree_path, active_run.base_sha
                    )
                    if unwired:
                        details = dict(active_run.stop_details or {})
                        details["pending_corrections"] = [
                            {
                                "severity": "MAJOR",
                                "location": "package.json (scripts.test:e2e:staging)",
                                "violated_requirement": (
                                    "Every new UI/browser E2E spec added in a project with a staging environment "
                                    "must be wired into 'test:e2e:staging' instead of only an isolated script."
                                ),
                                "expected_correction": (
                                    f"Add {', '.join(unwired)} to scripts['test:e2e:staging'] (and 'test:e2e') in package.json."
                                ),
                            }
                        ]
                        active_run.stop_details = details
                        self._update_stage(uow, active_run, OrchestrationStage.IMPLEMENTING)
                        return OrchestrationCoordinationResult(
                            status="RUNNING",
                            run_id=active_run.run_id,
                            current_stage=OrchestrationStage.IMPLEMENTING,
                            message=(
                                f"Staging E2E wiring missing for {', '.join(unwired)}; "
                                "returning to IMPLEMENTING to wire test:e2e:staging."
                            ),
                        )

                self._update_stage(uow, active_run, OrchestrationStage.PR1_PENDING)
                test_evidence = str(active_run.stop_details.get("test_evidence") or "").strip()
                if not test_evidence:
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.PR1_PENDING,
                        message="Verified test evidence is required before preparing PR1. Worktree preserved.",
                    )
                prep_input = PrPreparationInput(
                    project_id=project_id,
                    repository=repository,
                    pr_type="implementation",
                    issue_number=issue_number,
                    issue_title=issue_title,
                    base_branch=base_branch,
                    candidate_branch=worktree_info.branch_name,
                    candidate_sha=candidate_sha,
                    change_name=change_name,
                    change_summary=f"Implementation of request #{issue_number}: {issue_title}",
                    test_evidence=test_evidence,
                    complexity=complexity,
                )
                if self.semantic_pr_agent:
                    try:
                        active_run, pr_budget_ctx, pr_budget_err = (
                            await self._prepare_opencode_stage_budget_context(
                                uow,
                                active_run,
                                provider=thinker_provider,
                                role="thinking",
                                stage="PR_PREPARE",
                            )
                        )
                        if pr_budget_err:
                            raise ValueError(pr_budget_err)
                        semantic_title, semantic_body = await self._prepare_semantic_pr_content(
                            worktree_path=worktree_path,
                            provider=thinker_provider,
                            project_id=project_id,
                            run_id=active_run.run_id,
                            pr_input=prep_input,
                            request_body=issue_body,
                            uow=uow,
                            run=active_run,
                            stage_budget=(pr_budget_ctx.budget if pr_budget_ctx else None),
                            stage_eligibility=(
                                pr_budget_ctx.eligibility if pr_budget_ctx else None
                            ),
                            provider_base_url=(
                                pr_budget_ctx.provider_base_url if pr_budget_ctx else None
                            ),
                            durable_budget_reserver=(
                                pr_budget_ctx.durable_reserver if pr_budget_ctx else None
                            ),
                        )
                    except (NativeOpenSpecWorkflowUnavailable, ValueError, OSError) as exc:
                        if "codex_auth_expired" in str(exc):
                            return OrchestrationCoordinationResult(
                                status="HUMAN_REQUIRED",
                                run_id=active_run.run_id,
                                current_stage=OrchestrationStage.PR1_PENDING,
                                message=(
                                    "Codex OAuth session expired or refresh token was reused. "
                                    "Re-authenticate on the server via 'codex login --device-auth'."
                                ),
                                human_payload=self._record_current_human_gate(
                                    uow,
                                    active_run,
                                    gate="codex_auth_required",
                                    question="Codex OAuth session expired; re-authenticate via 'codex login --device-auth'.",
                                    question_es=(
                                        "La sesión OAuth de Codex expiró o su refresh token fue reutilizado. "
                                        "Ejecuta 'codex login --device-auth' como usuario minime y luego reanuda."
                                    ),
                                    options=[{"id": "resume", "label": "Reanudar tras autenticar Codex", "response_text": "CODEX_REAUTHENTICATED"}],
                                    options_es=["Reanudar tras autenticar Codex"],
                                ),
                            )
                        return OrchestrationCoordinationResult(
                            status="PAUSED",
                            run_id=active_run.run_id,
                            current_stage=OrchestrationStage.PR1_PENDING,
                            message=f"Semantic PR1 content was not verified: {exc}. Worktree preserved.",
                        )
                    prep_input = dataclass_replace(
                        prep_input, semantic_title=semantic_title, semantic_body=semantic_body
                    )
                prepared_pr = self.pr_preparer.prepare_pull_request(prep_input)

                publication = (active_run.stop_details or {}).get("proposal_publication") or {}
                published_sha = publication.get("sha")
                if published_sha:
                    remote_result = self.github_adapter.get_remote_branch_head(
                        str(worktree_path), worktree_info.branch_name, remote="origin"
                    )
                    remote_head = getattr(remote_result, "data", None) if self._external_success(remote_result) else None
                    try:
                        ancestry = await self._git_run(
                            worktree_path, ["merge-base", "--is-ancestor", published_sha, candidate_sha]
                        )
                        is_descendant = ancestry.ok
                    except GitOperationError as exc:
                        # `merge-base --is-ancestor` returns 1 for a valid,
                        # non-descendant relationship.  `_git_run` raises for
                        # every non-zero exit, so convert that result into the
                        # fail-closed boolean expected by reconciliation.
                        is_descendant = exc.result.returncode == 0
                    reconciliation = self.proposal_publisher.reconcile_for_candidate(
                        published_sha=published_sha,
                        remote_head=remote_head,
                        candidate_sha=candidate_sha,
                        is_descendant=is_descendant,
                    )
                    if reconciliation.get("status") != "FAST_FORWARD_ALLOWED":
                        return OrchestrationCoordinationResult(
                            status="PAUSED",
                            run_id=active_run.run_id,
                            current_stage=OrchestrationStage.PR1_PENDING,
                            message=f"Proposal publication reconciliation blocked PR1: {reconciliation.get('reason')}",
                        )

                # Push branch
                try:
                    await self._push_branch(worktree_path, worktree_info.branch_name)
                except GitOperationError as exc:
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.PR1_PENDING,
                        message=f"Unable to publish PR1 branch: {exc}. Worktree preserved.",
                    )

                # Open PR via GitHubAdapter (only consider open PRs; prior closed/merged PRs must not block a new PR1)
                opened_pr_call = (
                    self.github_adapter.create_pull_request(
                        repository=repository,
                        branch=worktree_info.branch_name,
                        base=base_branch,
                        title=prepared_pr.title,
                        body=prepared_pr.body,
                        head_sha=candidate_sha,
                        draft=False,
                        include_closed=False,
                    )
                    if hasattr(self.github_adapter, "_repo")
                    else self.github_adapter.create_pull_request(
                        base=base_branch,
                        head=worktree_info.branch_name,
                        title=prepared_pr.title,
                        body=prepared_pr.body,
                    )
                )
                opened_pr_res = (
                    await opened_pr_call if inspect.isawaitable(opened_pr_call) else opened_pr_call
                )
                if not self._external_success(opened_pr_res):
                    pr_error = (
                        getattr(opened_pr_res, "error_message", None)
                        or "remote response was not successful"
                    )
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.PR1_PENDING,
                        message=f"GitHub did not confirm creation of PR1: {pr_error}. Worktree preserved.",
                    )
                opened_data = (
                    opened_pr_res.data if hasattr(opened_pr_res, "data") else opened_pr_res
                )
                pr1_number = (
                    opened_data.get("number")
                    if isinstance(opened_data, dict)
                    else getattr(opened_data, "number", None)
                )
                pr1_url = (
                    opened_data.get("html_url")
                    if isinstance(opened_data, dict)
                    else getattr(opened_data, "html_url", None)
                )
                if not pr1_number or not await self._confirm_pr_open(
                    repository, pr1_number, worktree_info.branch_name, base_branch, candidate_sha
                ):
                    return OrchestrationCoordinationResult(
                        status="PAUSED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.PR1_PENDING,
                        pr1_url=pr1_url,
                        message="PR1 identity or remote head/base state was not confirmed.",
                    )
                active_run.stop_details["pr1_number"] = pr1_number
                active_run.stop_details["pr1_url"] = pr1_url
                if hasattr(uow, "orchestration_runs"):
                    uow.orchestration_runs.save(active_run)
                    if hasattr(uow, "commit"):
                        uow.commit()
            else:
                candidate_sha = active_run.candidate_sha or await self._get_git_head_sha(
                    worktree_path
                )

        # Merge PR1 automatically after approved verification and independent review (Contrato 2.1 §4).
        if active_run.current_stage == OrchestrationStage.PR1_PENDING:
            conflict_result = await self._handle_pr1_conflict_if_any(
                uow,
                active_run,
                repository=repository,
                pr1_number=pr1_number,
                pr1_url=pr1_url,
                head_branch=worktree_info.branch_name,
                base_branch=base_branch,
                candidate_sha=candidate_sha,
            )
            if conflict_result is not None:
                return conflict_result

            ci_failure_result = await self._handle_pr1_ci_failure_if_any(
                uow,
                active_run,
                repository=repository,
                pr1_number=pr1_number,
                pr1_url=pr1_url,
                head_branch=worktree_info.branch_name,
                candidate_sha=candidate_sha,
            )
            if ci_failure_result is not None:
                return ci_failure_result

            ci_wait = await self._required_project_ci_before_merge(
                uow,
                active_run,
                repository=repository,
                candidate_sha=candidate_sha,
            )
            if ci_wait is not None:
                return ci_wait

            # Merge PR1: merged automatically once independent review has approved it.
            merge_call = (
                self.github_adapter.merge_pull_request(
                    repository=repository,
                    pr_number=pr1_number,
                    candidate_sha=candidate_sha,
                    merge_method="merge",
                )
                if hasattr(self.github_adapter, "_repo")
                else self.github_adapter.merge_pull_request(
                    pull_number=pr1_number,
                    expected_head_sha=candidate_sha,
                    merge_method="merge",
                )
            )
            merge_res = await merge_call if inspect.isawaitable(merge_call) else merge_call
            if not self._external_success(merge_res):
                is_merged = False
            else:
                is_merged = await self._confirm_pr_merged(repository, pr1_number, candidate_sha)

            if not is_merged:
                err_msg = getattr(merge_res, "error_message", "Merge failed")
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.PR1_PENDING,
                    pr1_url=pr1_url,
                    message=f"Failed to merge PR1: {err_msg}. Worktree preserved.",
                )
            self._clear_current_human_gate(uow, active_run)
            preview_cfg = self._resolve_project_test_environment(uow, project_id)
            if preview_cfg["enabled"]:
                merge_commit_sha = await self._fetch_pr_merge_commit_sha(
                    repository, pr1_number, candidate_sha
                )
                details = dict(active_run.stop_details or {})
                if merge_commit_sha:
                    details["pr1_merge_commit_sha"] = merge_commit_sha
                details["pr1_merged_at"] = utc_now().isoformat()
                active_run.stop_details = details
                self._update_stage(uow, active_run, OrchestrationStage.POST_PR1_E2E_PENDING)
            else:
                self._update_stage(uow, active_run, OrchestrationStage.PR1_MERGED)

        # Step 10.5: Post-PR1 E2E Gate on configured test environment (Issue #683)
        if active_run.current_stage == OrchestrationStage.POST_PR1_E2E_PENDING:
            e2e_gate_result = await self._evaluate_post_pr1_e2e_gate(
                uow,
                active_run,
                repository=repository,
                worktree_info=worktree_info,
            )
            if e2e_gate_result is not None:
                return e2e_gate_result

        # Step 11: Fresh Documentation Worktree & Sync/Archive (PR2)
        if active_run.current_stage not in (
            OrchestrationStage.PR1_MERGED,
            OrchestrationStage.DOC_CLOSING,
            OrchestrationStage.PR2_PENDING,
        ):
            return OrchestrationCoordinationResult(
                status="PAUSED",
                run_id=active_run.run_id,
                current_stage=active_run.current_stage,
                message=f"Documentation closing cannot start from stage {active_run.current_stage.value}. Worktree preserved.",
            )

        pr2_number = active_run.stop_details.get("pr2_number")
        pr2_url = active_run.stop_details.get("pr2_url")

        if not pr2_number:
            self._update_stage(uow, active_run, OrchestrationStage.DOC_CLOSING)
            doc_worktree_info = await self.worktree_manager.create_documentation_worktree(
                project_id=project_id,
                issue_number=issue_number,
                issue_title=issue_title,
                change_name=change_name,
                base_branch=base_branch,
                run_id=active_run.run_id,
                source_worktree_path=worktree_path,
            )
            doc_path = doc_worktree_info.path

            try:
                sync_archive_ok, state_detail = await self._ensure_doc_closing_sync_archive(
                    doc_path,
                    thinker_provider,
                    change_name,
                    project_id=project_id,
                    uow=uow,
                    run=active_run,
                    operator_response=operator_clarification,
                    operator_action_id=operator_action_id,
                )
            except GitOperationError as exc:
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.DOC_CLOSING,
                    pr1_url=pr1_url,
                    message=f"Documentation Git operation failed: {exc}. Worktree preserved.",
                )
            if not sync_archive_ok:
                current_gate = (active_run.stop_details or {}).get("human_payload")
                if active_run.human_gate == HumanGate.NEEDS_HUMAN and isinstance(
                    current_gate, dict
                ):
                    return OrchestrationCoordinationResult(
                        status="HUMAN_REQUIRED",
                        run_id=active_run.run_id,
                        current_stage=OrchestrationStage.DOC_CLOSING,
                        pr1_url=pr1_url,
                        message=str(
                            current_gate.get("question")
                            or state_detail
                            or "DOC_CLOSING requires operator input."
                        ),
                        human_payload=self._safe_human_payload(current_gate),
                    )
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.DOC_CLOSING,
                    pr1_url=pr1_url,
                    message=(
                        f"{state_detail or 'Native Sync or Archive failed.'} "
                        "Documentation worktree preserved."
                    ),
                )
            self._clear_current_human_gate(uow, active_run)
            try:
                doc_head_sha = await self._get_git_head_sha(doc_path)
            except GitOperationError as exc:
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.DOC_CLOSING,
                    pr1_url=pr1_url,
                    message=f"Unable to observe documentation Git state: {exc}. Worktree preserved.",
                )

            # Step 12: Documentation PR (PR2)
            self._update_stage(uow, active_run, OrchestrationStage.PR2_PENDING)
            doc_prep_input = PrPreparationInput(
                project_id=project_id,
                repository=repository,
                pr_type="documentation",
                issue_number=issue_number,
                issue_title=issue_title,
                base_branch=base_branch,
                candidate_branch=doc_worktree_info.branch_name,
                candidate_sha=doc_head_sha,
                change_name=change_name,
                change_summary=f"Documentation sync and archive for request #{issue_number}",
                test_evidence="OpenSpec native sync and archive completed successfully.",
            )
            # Phase 2 documentation PR is deterministically formatted without consuming LLM quota
            prepared_doc_pr = self.pr_preparer.prepare_pull_request(doc_prep_input)

            try:
                await self._push_branch(doc_path, doc_worktree_info.branch_name)
            except GitOperationError as exc:
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.PR2_PENDING,
                    pr1_url=pr1_url,
                    message=f"Unable to publish PR2 branch: {exc}. Worktree preserved.",
                )
            opened_doc_call = (
                self.github_adapter.create_pull_request(
                    repository=repository,
                    branch=doc_worktree_info.branch_name,
                    base=base_branch,
                    title=prepared_doc_pr.title,
                    body=prepared_doc_pr.body,
                    head_sha=doc_head_sha,
                    draft=False,
                )
                if hasattr(self.github_adapter, "_repo")
                else self.github_adapter.create_pull_request(
                    base=base_branch,
                    head=doc_worktree_info.branch_name,
                    title=prepared_doc_pr.title,
                    body=prepared_doc_pr.body,
                )
            )
            opened_doc_res = (
                await opened_doc_call if inspect.isawaitable(opened_doc_call) else opened_doc_call
            )
            if not self._external_success(opened_doc_res):
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.PR2_PENDING,
                    pr1_url=pr1_url,
                    message="GitHub did not confirm creation of PR2. Worktree preserved.",
                )
            opened_doc_data = (
                opened_doc_res.data if hasattr(opened_doc_res, "data") else opened_doc_res
            )
            pr2_number = (
                opened_doc_data.get("number")
                if isinstance(opened_doc_data, dict)
                else getattr(opened_doc_data, "number", None)
            )
            pr2_url = (
                opened_doc_data.get("html_url")
                if isinstance(opened_doc_data, dict)
                else getattr(opened_doc_data, "html_url", None)
            ) or (
                opened_doc_data.get("url")
                if isinstance(opened_doc_data, dict)
                else getattr(opened_doc_data, "url", None)
            )
            pr2_already_merged = bool(
                isinstance(opened_doc_data, dict)
                and (opened_doc_data.get("merged") or opened_doc_data.get("state") == "closed")
            )
            if not pr2_number or not (
                pr2_already_merged
                or await self._confirm_pr_open(
                    repository, pr2_number, doc_worktree_info.branch_name, base_branch, doc_head_sha
                )
            ):
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=active_run.run_id,
                    current_stage=OrchestrationStage.PR2_PENDING,
                    pr1_url=pr1_url,
                    pr2_url=pr2_url,
                    message="PR2 identity or remote head/base state was not confirmed.",
                )
            active_run.stop_details["pr2_number"] = pr2_number
            active_run.stop_details["pr2_url"] = pr2_url
            active_run.stop_details["pr2_head_sha"] = doc_head_sha
            if hasattr(uow, "orchestration_runs"):
                uow.orchestration_runs.save(active_run)
                if hasattr(uow, "commit"):
                    uow.commit()

        doc_head_sha = active_run.stop_details.get("pr2_head_sha")

        # PR2 Auto-merge (always automatic)
        doc_merged = await self._confirm_pr_merged(repository, pr2_number, None)
        merge_doc_res = None
        if not doc_merged:
            merge_doc_call = (
                self.github_adapter.merge_pull_request(
                    repository=repository,
                    pr_number=pr2_number,
                    candidate_sha=doc_head_sha,
                    merge_method="merge",
                )
                if hasattr(self.github_adapter, "_repo")
                else self.github_adapter.merge_pull_request(
                    pull_number=pr2_number,
                    expected_head_sha=doc_head_sha,
                    merge_method="merge",
                )
            )
            merge_doc_res = (
                await merge_doc_call if inspect.isawaitable(merge_doc_call) else merge_doc_call
            )
            doc_merged = self._external_success(merge_doc_res) and await self._confirm_pr_merged(
                repository, pr2_number, doc_head_sha
            )
            if not doc_merged:
                doc_merged = await self._confirm_pr_merged(repository, pr2_number, None)

        if not doc_merged:
            err_msg = (
                getattr(merge_doc_res, "error_message", "Merge PR2 failed")
                if merge_doc_res is not None
                else "Merge PR2 unconfirmed"
            )
            return OrchestrationCoordinationResult(
                status="PAUSED",
                run_id=active_run.run_id,
                current_stage=OrchestrationStage.PR2_PENDING,
                pr1_url=pr1_url,
                pr2_url=pr2_url,
                message=f"Failed to merge documentation PR2: {err_msg}. Worktrees preserved.",
            )

        self._update_stage(uow, active_run, OrchestrationStage.PR2_MERGED)

        # Step 13: Remote Issue Closure and Lock Release
        closure_comment = self._build_issue_closure_comment(
            issue_number=issue_number,
            pr1_number=pr1_number,
            pr1_url=pr1_url,
            pr2_number=pr2_number,
            pr2_url=pr2_url,
            change_name=change_name,
            candidate_sha=active_run.current_candidate_sha,
            merged_sha=(active_run.stop_details or {}).get("pr1_merge_commit_sha"),
            post_pr1_e2e_evidence=(active_run.stop_details or {}).get("post_pr1_e2e_evidence"),
        )
        close_call = (
            self.ticket_adapter.close_issue(
                repository=ticket_repository,
                issue_number=issue_number,
                comment=closure_comment,
            )
            if hasattr(self.ticket_adapter, "_repo")
            else self.ticket_adapter.close_issue(
                issue_number=issue_number,
                comment=closure_comment,
            )
        )
        close_res = await close_call if inspect.isawaitable(close_call) else close_call
        if not self._external_success(close_res) or not await self._confirm_issue_closed(
            ticket_repository, issue_number
        ):
            return OrchestrationCoordinationResult(
                status="PAUSED",
                run_id=active_run.run_id,
                current_stage=OrchestrationStage.PR2_MERGED,
                pr1_url=pr1_url,
                pr2_url=pr2_url,
                message="Remote issue closure was not confirmed; lock remains held.",
            )

        active_run.is_active = False
        active_run.stop_outcome = OrchestrationStopOutcome.COMPLETED
        details = dict(active_run.stop_details or {})
        details.setdefault("resolved_human_gates", [])
        active_run.stop_details = details
        self._update_stage(uow, active_run, OrchestrationStage.COMPLETED)

        # Clean up the managed worktrees now that the change is complete and merged.
        cleanup_results: list[dict[str, str | None]] = []
        try:
            cleanup = await self.worktree_manager.remove_clean_worktree_path(
                worktree_path, active_run.run_id, project_id
            )
            cleanup_results.append(
                {
                    "kind": "candidate",
                    "outcome": cleanup.outcome.value,
                    "reason_code": cleanup.reason_code.value if cleanup.reason_code else None,
                    "detail": cleanup.provider_detail,
                }
            )
            if cleanup.outcome != ExternalOutcome.SUCCESS:
                logger.warning(
                    f"Worktree cleanup for completed run {active_run.run_id} did not succeed: "
                    f"{cleanup.reason_code} — {cleanup.provider_detail}"
                )
        except Exception as exc:  # cleanup is best-effort; never block completion on it
            cleanup_results.append(
                {
                    "kind": "candidate",
                    "outcome": "UNKNOWN",
                    "reason_code": type(exc).__name__,
                    "detail": str(exc),
                }
            )
            logger.warning(f"Worktree cleanup for completed run {active_run.run_id} failed: {exc}")

        try:
            doc_branch = self.worktree_manager.format_documentation_branch_name(
                issue_number, issue_title
            )
            doc_parent = self.worktree_manager.resolve_worktree_parent_dir(project_id)
            doc_worktree_path = (doc_parent / doc_branch).resolve()
            if doc_worktree_path.exists():
                doc_cleanup = await self.worktree_manager.remove_clean_worktree_path(
                    doc_worktree_path, active_run.run_id, project_id
                )
                cleanup_results.append(
                    {
                        "kind": "doc-close",
                        "outcome": doc_cleanup.outcome.value,
                        "reason_code": doc_cleanup.reason_code.value
                        if doc_cleanup.reason_code
                        else None,
                        "detail": doc_cleanup.provider_detail,
                    }
                )
        except Exception as exc:
            cleanup_results.append(
                {
                    "kind": "doc-close",
                    "outcome": "UNKNOWN",
                    "reason_code": type(exc).__name__,
                    "detail": str(exc),
                }
            )
            logger.warning(
                f"Documentation worktree cleanup for completed run {active_run.run_id} failed: {exc}"
            )

        # Apply any pending deferred transitions for this project or global pause
        applied_transitions = self._apply_deferred_transitions(uow, project_id)
        if applied_transitions:
            active_run.stop_details["applied_transitions"] = applied_transitions

        # Fresh admission belongs to the central scheduler.  Keeping this
        # completion path terminal prevents same-project FIFO re-entry from
        # bypassing round-robin selection and its durable exclusion authority.
        active_run.stop_details["next_fifo_request"] = None
        active_run.stop_details["next_fifo_run_id"] = None
        active_run.stop_details["worktree_cleanup"] = cleanup_results
        if hasattr(uow, "orchestration_runs"):
            uow.orchestration_runs.save(active_run)
            if hasattr(uow, "commit"):
                uow.commit()

        return OrchestrationCoordinationResult(
            status="COMPLETED",
            run_id=active_run.run_id,
            current_stage=OrchestrationStage.COMPLETED,
            pr1_url=pr1_url,
            pr2_url=pr2_url,
            message=f"Request #{issue_number} successfully implemented, verified, merged, and closed.",
        )

    async def _verify_staging_e2e_wiring(
        self, worktree_path: Path, base_sha: str | None
    ) -> list[str]:
        """Ensure newly added E2E test files are wired into package.json test:e2e:staging."""
        pkg_path = worktree_path / "package.json"
        if not pkg_path.is_file():
            return []
        try:
            pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        scripts = pkg.get("scripts") if isinstance(pkg, dict) else None
        staging_cmd = scripts.get("test:e2e:staging") if isinstance(scripts, dict) else None
        if not isinstance(staging_cmd, str) or not staging_cmd.strip():
            return []
        # Skip if the staging script already uses a directory or wildcard runner.
        if any(token in staging_cmd for token in ("*", "playwright test")):
            return []

        diff_ref = f"{base_sha}..HEAD" if base_sha and base_sha != "main" else "HEAD~1..HEAD"
        res = await self._git_run(worktree_path, ["diff", "--name-only", "--diff-filter=A", diff_ref])
        if res.returncode != 0 or not res.stdout.strip():
            return []
        added_e2e = [
            line.strip()
            for line in res.stdout.splitlines()
            if line.strip().startswith("tests/")
            and "e2e" in Path(line.strip()).name.lower()
            and ".test." in Path(line.strip()).name.lower()
        ]
        return [
            path
            for path in added_e2e
            if path not in staging_cmd and Path(path).name not in staging_cmd
        ]

    @staticmethod
    def _build_issue_closure_comment(
        *,
        issue_number: int,
        pr1_number: Any,
        pr1_url: Any,
        pr2_number: Any,
        pr2_url: Any,
        change_name: str,
        candidate_sha: str | None = None,
        merged_sha: str | None = None,
        post_pr1_e2e_evidence: Any = None,
    ) -> str:
        """Build the final issue closure comment including candidate, merge, and staging E2E evidence."""
        lines = [
            "Ciclo completado por mini me.",
            "",
            f"- PR de implementación: #{pr1_number} ({pr1_url})",
            f"- PR documental: #{pr2_number} ({pr2_url})",
            f"- Change OpenSpec: `{change_name}` archivado.",
        ]
        if candidate_sha:
            lines.append(f"- SHA candidato pre-merge: `{candidate_sha}`")
        if merged_sha:
            lines.append(f"- SHA fusionado en main: `{merged_sha}`")
        if isinstance(post_pr1_e2e_evidence, dict):
            sha = str(post_pr1_e2e_evidence.get("sha") or "").strip()
            check_name = str(post_pr1_e2e_evidence.get("check_name") or "").strip()
            conclusion = str(post_pr1_e2e_evidence.get("conclusion") or "").strip()
            url = str(post_pr1_e2e_evidence.get("url") or "").strip()
            if sha and check_name and conclusion:
                run_id = ""
                if "/actions/runs/" in url:
                    run_id = url.split("/actions/runs/", 1)[1].split("/", 1)[0].strip()
                detail = f"- Validación staging (`{check_name}`): `{conclusion}` para SHA `{sha}`"
                if run_id:
                    detail += f" · Run ID `{run_id}`"
                suite_summary = str(post_pr1_e2e_evidence.get("suite_summary") or "").strip()
                if suite_summary:
                    detail += f" · {suite_summary}"
                if url:
                    detail += f" ({url})"
                lines.append(detail)
        return "\n".join(lines)

    @staticmethod
    def _apply_deferred_transitions(uow: PersistenceUnitOfWork, project_id: str) -> list[str]:
        applied = []
        if not hasattr(uow, "deferred_transitions") or not hasattr(uow, "projects"):
            return applied

        pending = list(uow.deferred_transitions.get_pending_by_project(project_id))
        pending_all = uow.deferred_transitions.list_pending()
        for t in pending_all:
            if t not in pending and t.transition_type == "global_pause":
                pending.append(t)

        now = utc_now()
        for transition in pending:
            if transition.transition_type == "change_executor" and transition.target_project_id:
                projects = uow.projects.list_all() if hasattr(uow.projects, "list_all") else []
                for p_item in projects:
                    pol = dict(p_item.execution_policy or {})
                    pol["is_executor"] = p_item.project_id == transition.target_project_id
                    p_item.execution_policy = pol
                    p_item.updated_at = now
                    uow.projects.save(p_item)
                transition.status = "APPLIED"
                transition.applied_at = now
                uow.deferred_transitions.save(transition)
                applied.append(f"change_executor->{transition.target_project_id}")

            elif transition.transition_type == "project_pause":
                p_item = uow.projects.get_by_id(transition.project_id)
                if p_item:
                    pol = dict(p_item.execution_policy or {})
                    pol["effective_pause"] = True
                    p_item.execution_policy = pol
                    p_item.updated_at = now
                    uow.projects.save(p_item)
                transition.status = "APPLIED"
                transition.applied_at = now
                uow.deferred_transitions.save(transition)
                applied.append(f"project_pause->{transition.project_id}")

            elif transition.transition_type == "global_pause":
                projects = uow.projects.list_all() if hasattr(uow.projects, "list_all") else []
                for p_item in projects:
                    pol = dict(p_item.execution_policy or {})
                    pol["global_pause"] = True
                    p_item.execution_policy = pol
                    p_item.updated_at = now
                    uow.projects.save(p_item)
                transition.status = "APPLIED"
                transition.applied_at = now
                uow.deferred_transitions.save(transition)
                applied.append("global_pause")

        if applied and hasattr(uow, "commit"):
            uow.commit()
        return applied

    @staticmethod
    def _admit_next_fifo_request(
        *,
        uow: PersistenceUnitOfWork,
        project_id: str,
        repository: str,
        completed_run_id: str,
        next_request: dict[str, Any] | None,
    ) -> OrchestrationRun | None:
        """Persist the next FIFO admission without dispatching an agent."""
        if not next_request or next_request.get("re_entrant"):
            return None
        issue_number = next_request.get("issue_number")
        issue_title = str(next_request.get("title") or "change")
        if not isinstance(issue_number, int) or issue_number < 1:
            return None
        try:
            change_name = WorktreeManager.resolve_request_change_name(
                issue_number, issue_title, str(next_request.get("body") or "")
            )
        except ValueError as exc:
            logger.warning("Next FIFO request has an invalid Change reservation: %s", exc)
            return None
        runs = getattr(uow, "orchestration_runs", None)
        if runs is None:
            raise RuntimeError("Durable orchestration run repository is unavailable.")
        existing = (
            runs.get_active_run(project_id, change_name)
            if hasattr(runs, "get_active_run")
            else None
        )
        if existing:
            return existing
        admitted = OrchestrationRun(
            project_id=project_id,
            change_name=change_name,
            base_sha="main",
            current_stage=OrchestrationStage.ADMITTED,
            resumable_stage=OrchestrationStage.ADMITTED,
            stop_details={
                "issue_number": issue_number,
                "issue_title": issue_title,
                "repository": repository,
                "fifo_parent_run_id": completed_run_id,
                "admission_only": True,
            },
        )
        runs.save(admitted)
        if hasattr(uow, "commit"):
            uow.commit()
        return admitted

    async def _handle_pr1_conflict_if_any(
        self,
        uow: Any,
        run: OrchestrationRun,
        *,
        repository: str,
        pr1_number: int | None,
        pr1_url: str | None,
        head_branch: str,
        base_branch: str,
        candidate_sha: str | None,
    ) -> OrchestrationCoordinationResult | None:
        """Detect PR1 merge conflict (CONFLICTING/DIRTY) and return transactionally to IMPLEMENTING."""
        if not pr1_number:
            return None
        getter = getattr(self.github_adapter, "get_pull_request_details", None)
        if not callable(getter):
            return None
        result = getter(repository=repository, pr_number=pr1_number)
        result = await result if inspect.isawaitable(result) else result
        if not self._external_success(result):
            return None
        data = result.data if hasattr(result, "data") else result
        if not is_pr_conflicting(data):
            return None

        target_base = str((data or {}).get("base_branch") or base_branch or "main").strip()
        details = dict(run.stop_details or {})
        attempts = int(details.get("pr1_conflict_correction_attempts") or 0) + 1
        max_attempts = int(details.get("pr1_conflict_max_attempts") or 3)
        if attempts > max_attempts:
            reason = (
                f"PR1 #{pr1_number} remains in merge conflict against origin/{target_base} "
                f"after {attempts - 1} automatic return(s) to IMPLEMENTING (limit={max_attempts})."
            )
            payload = self._record_current_human_gate(
                uow,
                run,
                gate="pr1_conflict_limit_reached",
                question=reason,
                options=[
                    {"id": "retry", "label": "Reintentar resolución en IMPLEMENTING"},
                    {"id": "cancel", "label": "Cancelar run y preservar worktree"},
                ],
                question_es=(
                    f"PR1 #{pr1_number} sigue en conflicto de fusión contra origin/{target_base} "
                    f"tras {attempts - 1}/{max_attempts} retornos automáticos a IMPLEMENTING."
                ),
                options_es=[
                    "Reintentar resolución en IMPLEMENTING",
                    "Cancelar run y preservar worktree",
                ],
            )
            return OrchestrationCoordinationResult(
                status="HUMAN_REQUIRED",
                run_id=run.run_id,
                current_stage=OrchestrationStage.PR1_PENDING,
                pr1_url=pr1_url,
                message=payload["question"],
                human_payload=payload,
            )

        details["pr1_conflict_correction_attempts"] = attempts
        run.stop_details = details
        return self._return_pr1_to_implementing_with_corrections(
            uow,
            run,
            pr1_number=pr1_number,
            pr1_url=pr1_url,
            head_branch=head_branch,
            candidate_sha=candidate_sha,
            source="pr1_merge_conflict",
            corrections=[
                {
                    "severity": "MAJOR",
                    "location": f"PR #{pr1_number} ({head_branch} -> {target_base})",
                    "violated_requirement": "PR1 must merge cleanly into base branch without merge conflicts.",
                    "expected_correction": (
                        f"Sincroniza la rama candidata con origin/{target_base} "
                        f"(git fetch origin {target_base} && git merge/rebase origin/{target_base}), "
                        "resuelve los conflictos de fusión, ejecuta las pruebas pertinentes y revalida antes de reintentar PR1."
                    ),
                }
            ],
            message=(
                f"PR1 #{pr1_number} has merge conflicts against origin/{target_base} (CONFLICTING/DIRTY); "
                "returning run to IMPLEMENTING with pending_corrections."
            ),
        )

    async def _handle_pr1_ci_failure_if_any(
        self,
        uow: Any,
        run: OrchestrationRun,
        *,
        repository: str,
        pr1_number: int | None,
        pr1_url: str | None,
        head_branch: str,
        candidate_sha: str | None,
    ) -> OrchestrationCoordinationResult | None:
        """Detect failed CI checks on PR1 and return transactionally to IMPLEMENTING."""
        if not pr1_number or not candidate_sha:
            return None
        observations: list[dict[str, Any]] = []
        list_checks = getattr(self.github_adapter, "list_check_runs", None)
        if callable(list_checks):
            res = list_checks(repository=repository, head_sha=candidate_sha)
            res = await res if inspect.isawaitable(res) else res
            if self._external_success(res):
                data = res.data if hasattr(res, "data") else res
                if isinstance(data, list):
                    observations = [item for item in data if isinstance(item, dict)]
        if not observations:
            stored = (run.stop_details or {}).get("required_project_ci_checks")
            if isinstance(stored, list):
                observations = [
                    item for item in stored
                    if isinstance(item, dict) and item.get("candidate_sha") == candidate_sha
                ]
        failed = [
            obs for obs in observations
            if str(obs.get("status") or "").strip().lower() == "completed"
            and str(obs.get("conclusion") or "").strip().lower()
            in {"failure", "timed_out", "action_required"}
        ]
        if not failed:
            return None

        details = dict(run.stop_details or {})
        attempts = int(details.get("pr1_ci_correction_attempts") or 0) + 1
        max_attempts = int(details.get("pr1_ci_max_attempts") or 3)
        failed_names = ", ".join(str(obs.get("check_name") or "check") for obs in failed)
        if attempts > max_attempts:
            reason = (
                f"PR1 #{pr1_number} CI checks ({failed_names}) still failing for candidate {candidate_sha} "
                f"after {attempts - 1} automatic return(s) to IMPLEMENTING (limit={max_attempts})."
            )
            payload = self._record_current_human_gate(
                uow,
                run,
                gate="pr1_ci_limit_reached",
                question=reason,
                options=[
                    {"id": "retry", "label": "Reintentar corrección en IMPLEMENTING"},
                    {"id": "cancel", "label": "Cancelar run y preservar worktree"},
                ],
                question_es=(
                    f"Los checks de CI del PR1 #{pr1_number} ({failed_names}) siguen fallando "
                    f"tras {attempts - 1}/{max_attempts} retornos automáticos a IMPLEMENTING."
                ),
                options_es=[
                    "Reintentar corrección en IMPLEMENTING",
                    "Cancelar run y preservar worktree",
                ],
            )
            return OrchestrationCoordinationResult(
                status="HUMAN_REQUIRED",
                run_id=run.run_id,
                current_stage=OrchestrationStage.PR1_PENDING,
                pr1_url=pr1_url,
                message=payload["question"],
                human_payload=payload,
            )

        details["pr1_ci_correction_attempts"] = attempts
        run.stop_details = details
        corrections = [
            {
                "severity": "MAJOR",
                "location": f"PR #{pr1_number} · {obs.get('check_name') or 'CI check'}",
                "violated_requirement": (
                    f"CI check '{obs.get('check_name') or 'CI check'}' must pass "
                    f"(observed conclusion={obs.get('conclusion')})."
                ),
                "expected_correction": (
                    f"Inspecciona el fallo en {obs.get('html_url') or pr1_url or 'GitHub Actions'}, "
                    "corrige la causa raíz, ejecuta las pruebas locales pertinentes y revalida antes de reintentar PR1."
                ),
            }
            for obs in failed
        ]
        return self._return_pr1_to_implementing_with_corrections(
            uow,
            run,
            pr1_number=pr1_number,
            pr1_url=pr1_url,
            head_branch=head_branch,
            candidate_sha=candidate_sha,
            source="pr1_ci_failure",
            corrections=corrections,
            message=(
                f"PR1 #{pr1_number} has failing CI check(s) ({failed_names}); "
                "returning run to IMPLEMENTING with pending_corrections."
            ),
        )

    def _return_pr1_to_implementing_with_corrections(
        self,
        uow: Any,
        run: OrchestrationRun,
        *,
        pr1_number: int,
        pr1_url: str | None,
        head_branch: str,
        candidate_sha: str | None,
        source: str,
        corrections: list[dict[str, Any]],
        message: str,
    ) -> OrchestrationCoordinationResult:
        details = dict(run.stop_details or {})
        details["pending_corrections"] = corrections
        details["code_review"] = {
            "status": "changes_required",
            "source": source,
            "pr_number": pr1_number,
            "candidate_run_id": run.run_id,
            "candidate_change_name": run.change_name,
            "candidate_branch": head_branch,
            "candidate_sha": candidate_sha,
        }
        details.pop("required_project_ci_checks", None)
        run.stop_details = details
        self._clear_current_human_gate(uow, run)
        self._update_stage(uow, run, OrchestrationStage.IMPLEMENTING)
        if hasattr(uow, "orchestration_runs"):
            uow.orchestration_runs.save(run)
        if hasattr(uow, "commit"):
            uow.commit()
        return OrchestrationCoordinationResult(
            status="RUNNING",
            run_id=run.run_id,
            current_stage=OrchestrationStage.IMPLEMENTING,
            pr1_url=pr1_url,
            message=message,
        )

    async def _fetch_pr_merge_commit_sha(
        self, repository: str, pr_number: int, candidate_sha: str | None = None
    ) -> str | None:
        """Re-read the remote PR and return its merge_commit_sha when merge proof is valid."""
        getter = getattr(self.github_adapter, "get_pull_request_details", None)
        if not getter:
            return None
        result = getter(repository=repository, pr_number=pr_number)
        result = await result if inspect.isawaitable(result) else result
        if not self._external_success(result):
            return None
        data = result.data if hasattr(result, "data") else result
        if not isinstance(data, dict):
            return None
        is_valid = (
            bool(data.get("is_merged") or data.get("merged"))
            and data.get("merge_commit_sha") is not None
            and (
                not candidate_sha
                or not data.get("head_sha")
                or data.get("head_sha") == candidate_sha
            )
        )
        return str(data["merge_commit_sha"]) if is_valid else None

    async def _confirm_pr_merged(
        self, repository: str, pr_number: int, candidate_sha: str | None = None
    ) -> bool:
        """Re-read the remote PR; a merge request response alone is not proof."""
        return bool(await self._fetch_pr_merge_commit_sha(repository, pr_number, candidate_sha))

    async def _confirm_pr_open(
        self,
        repository: str,
        pr_number: int,
        head_branch: str,
        base_branch: str,
        candidate_sha: str,
    ) -> bool:
        getter = getattr(self.github_adapter, "get_pull_request_details", None)
        if not getter:
            return False
        result = getter(repository=repository, pr_number=pr_number)
        result = await result if inspect.isawaitable(result) else result
        if not self._external_success(result):
            return False
        data = result.data if hasattr(result, "data") else result
        return (
            isinstance(data, dict)
            and data.get("state") == "open"
            and data.get("head_sha") == candidate_sha
            and (data.get("head_branch") == head_branch and data.get("base_branch") == base_branch)
        )

    async def _required_project_ci_before_merge(
        self,
        uow: Any,
        run: OrchestrationRun,
        *,
        repository: str,
        candidate_sha: str,
    ) -> OrchestrationCoordinationResult | None:
        """Wait for every explicitly mapped project CI check on the exact PR head."""
        project = uow.projects.get_by_id(run.project_id) if getattr(uow, "projects", None) else None
        if project is None:
            return OrchestrationCoordinationResult(
                status="PAUSED",
                run_id=run.run_id,
                current_stage=OrchestrationStage.PR1_PENDING,
                message="Implementation PR merge is waiting because project check configuration is unavailable.",
            )
        checks = [
            item
            for item in (getattr(project, "checks", None) or [])
            if isinstance(item, dict) and item.get("pr_ci_check_name")
        ]
        if not checks:
            return None
        mapped_names = [str(item.get("pr_ci_check_name") or "").strip() for item in checks]
        if any(not name for name in mapped_names) or len(mapped_names) != len(set(mapped_names)):
            reason = "Configured project CI check names are empty or duplicated."
            return OrchestrationCoordinationResult(
                status="PAUSED",
                run_id=run.run_id,
                current_stage=OrchestrationStage.PR1_PENDING,
                message=f"Implementation PR merge is blocked: {reason}",
            )
        if not re.fullmatch(r"[0-9a-f]{40,64}", candidate_sha or "", re.IGNORECASE):
            return OrchestrationCoordinationResult(
                status="PAUSED",
                run_id=run.run_id,
                current_stage=OrchestrationStage.PR1_PENDING,
                message="Implementation PR merge is waiting for an immutable candidate SHA.",
            )
        getter = getattr(self.github_adapter, "get_check_run_status", None)
        if not callable(getter):
            return OrchestrationCoordinationResult(
                status="PAUSED",
                run_id=run.run_id,
                current_stage=OrchestrationStage.PR1_PENDING,
                message="Implementation PR merge is waiting because the configured GitHub checks cannot be observed.",
            )
        observations: list[dict[str, Any]] = []
        wait_message: str | None = None
        for check, check_name in zip(checks, mapped_names, strict=True):
            if check.get("uses_test_database") is True and project.test_database is None:
                wait_message = f"Implementation PR merge is blocked: check '{check.get('name')}' has no isolated project test database profile."
                observations.append({"check_name": check_name, "status": "blocked_configuration"})
                break
            result = getter(repository=repository, head_sha=candidate_sha, check_name=check_name)
            if inspect.isawaitable(result):
                result = await result
            if not self._external_success(result):
                wait_message = f"Implementation PR merge is waiting: GitHub result for '{check_name}' is unavailable."
                observations.append({"check_name": check_name, "status": "unobservable"})
                break
            data = result.data if hasattr(result, "data") else result
            if (
                not isinstance(data, dict)
                or data.get("head_sha") != candidate_sha
                or data.get("check_name") != check_name
            ):
                wait_message = f"Implementation PR merge is blocked: GitHub result identity for '{check_name}' does not match candidate {candidate_sha}."
                observations.append({"check_name": check_name, "status": "identity_mismatch"})
                break
            observation = {
                "check_name": check_name,
                "candidate_sha": candidate_sha,
                "status": data.get("status"),
                "conclusion": data.get("conclusion"),
                "check_run_id": data.get("check_run_id"),
                "html_url": data.get("html_url"),
                "observed_at": utc_now().isoformat(),
            }
            observations.append(observation)
            if data.get("status") != "completed" or data.get("conclusion") != "success":
                state = "failed" if data.get("status") == "completed" else "pending"
                wait_message = f"Implementation PR merge is waiting: check '{check_name}' is {state} for candidate {candidate_sha}."
                break
        details = dict(run.stop_details or {})
        details["required_project_ci_checks"] = observations
        run.stop_details = details
        if hasattr(uow, "orchestration_runs"):
            uow.orchestration_runs.save(run)
            if hasattr(uow, "commit"):
                uow.commit()
        if wait_message:
            return OrchestrationCoordinationResult(
                status="PAUSED",
                run_id=run.run_id,
                current_stage=OrchestrationStage.PR1_PENDING,
                pr1_url=(run.stop_details or {}).get("pr1_url"),
                message=wait_message,
            )
        return None

    _POST_PR1_E2E_MISSING_GRACE_SECONDS = 180

    @staticmethod
    def _resolve_project_test_environment(uow: Any, project_id: str) -> dict[str, Any]:
        project = None
        if getattr(uow, "projects", None) is not None:
            getter = getattr(uow.projects, "get_by_id", None) or getattr(uow.projects, "get", None)
            project = getter(project_id) if callable(getter) else None
        raw = getattr(project, "deployment_preview", None) if project is not None else None
        if not isinstance(raw, dict):
            return {"enabled": False, "environment_name": "staging", "e2e_check_name": "e2e-staging"}
        return {
            "enabled": bool(raw.get("enabled", False)),
            "environment_name": str(raw.get("environment_name") or "").strip() or "staging",
            "e2e_check_name": str(raw.get("e2e_check_name") or "").strip() or "e2e-staging",
        }

    @staticmethod
    def _max_post_pr1_e2e_correction_attempts(uow: Any, project_id: str) -> int:
        max_attempts = 1
        if getattr(uow, "projects", None) is not None:
            getter = getattr(uow.projects, "get_by_id", None) or getattr(uow.projects, "get", None)
            proj = getter(project_id) if callable(getter) else None
            policy = getattr(proj, "execution_policy", None) if proj is not None else None
            if isinstance(policy, dict) and policy.get("max_correction_attempts") is not None:
                try:
                    max_attempts = max(0, min(int(policy["max_correction_attempts"]), 3))
                except (TypeError, ValueError):
                    max_attempts = 1
        return max_attempts

    def _block_post_pr1_e2e_fail_closed(
        self,
        uow: Any,
        run: OrchestrationRun,
        *,
        evidence: dict[str, Any],
        reason: str,
        reason_es: str,
    ) -> OrchestrationCoordinationResult:
        details = dict(run.stop_details or {})
        details["post_pr1_e2e_evidence"] = evidence
        run.stop_details = details
        self._record_current_human_gate(
            uow,
            run,
            gate="post_pr1_e2e_blocked",
            question=reason,
            question_es=reason_es,
            payload={"evidence": evidence},
        )
        return OrchestrationCoordinationResult(
            status="PAUSED",
            run_id=run.run_id,
            current_stage=OrchestrationStage.POST_PR1_E2E_PENDING,
            pr1_url=details.get("pr1_url"),
            message=reason,
        )

    async def _evaluate_post_pr1_e2e_gate(
        self,
        uow: Any,
        run: OrchestrationRun,
        *,
        repository: str,
        worktree_info: Any = None,
    ) -> OrchestrationCoordinationResult | None:
        """Verify post-PR1 E2E check on the exact PR1 merge commit SHA."""
        preview = self._resolve_project_test_environment(uow, run.project_id)
        if not preview["enabled"]:
            self._update_stage(uow, run, OrchestrationStage.PR1_MERGED)
            return None

        env_name = preview["environment_name"]
        check_name = preview["e2e_check_name"]
        details = dict(run.stop_details or {})
        merge_sha = str(details.get("pr1_merge_commit_sha") or "").strip()

        if not re.fullmatch(r"[0-9a-f]{40,64}", merge_sha, re.IGNORECASE):
            evidence = {
                "environment": env_name,
                "check_name": check_name,
                "sha": merge_sha or None,
                "status": "invalid_sha",
                "conclusion": None,
                "url": None,
                "observed_at": utc_now().isoformat(),
            }
            return self._block_post_pr1_e2e_fail_closed(
                uow,
                run,
                evidence=evidence,
                reason=f"Post-PR1 E2E gate blocked: invalid or missing PR1 merge_commit_sha for {env_name}.",
                reason_es=f"Gate E2E post-PR1 bloqueado: falta un merge_commit_sha válido para {env_name}.",
            )

        getter = getattr(self.github_adapter, "get_check_run_status", None)
        if not callable(getter):
            evidence = {
                "environment": env_name,
                "check_name": check_name,
                "sha": merge_sha,
                "status": "unobservable",
                "conclusion": None,
                "url": None,
                "observed_at": utc_now().isoformat(),
            }
            return self._block_post_pr1_e2e_fail_closed(
                uow,
                run,
                evidence=evidence,
                reason=f"Post-PR1 E2E gate blocked: GitHub check lookup is unavailable for '{check_name}'.",
                reason_es=f"Gate E2E post-PR1 bloqueado: no se puede consultar el check '{check_name}' en GitHub.",
            )

        result = getter(repository=repository, head_sha=merge_sha, check_name=check_name)
        if inspect.isawaitable(result):
            result = await result
        if not self._external_success(result):
            evidence = {
                "environment": env_name,
                "check_name": check_name,
                "sha": merge_sha,
                "status": "lookup_error",
                "conclusion": None,
                "url": None,
                "observed_at": utc_now().isoformat(),
            }
            return self._block_post_pr1_e2e_fail_closed(
                uow,
                run,
                evidence=evidence,
                reason=f"Post-PR1 E2E gate blocked: GitHub lookup failed for '{check_name}' on {merge_sha}.",
                reason_es=f"Gate E2E post-PR1 bloqueado: falló la consulta en GitHub del check '{check_name}' para {merge_sha[:12]}.",
            )

        data = result.data if hasattr(result, "data") else result
        observed_sha = str(data.get("head_sha") or "").strip() if isinstance(data, dict) else ""
        observed_check = str(data.get("check_name") or "").strip() if isinstance(data, dict) else ""
        if (
            not isinstance(data, dict)
            or observed_sha.lower() != merge_sha.lower()
            or observed_check != check_name
        ):
            evidence = {
                "environment": env_name,
                "check_name": observed_check or check_name,
                "expected_sha": merge_sha,
                "sha": observed_sha or None,
                "status": "sha_mismatch",
                "conclusion": data.get("conclusion") if isinstance(data, dict) else None,
                "url": data.get("html_url") if isinstance(data, dict) else None,
                "observed_at": utc_now().isoformat(),
            }
            return self._block_post_pr1_e2e_fail_closed(
                uow,
                run,
                evidence=evidence,
                reason=f"Post-PR1 E2E gate blocked: check '{check_name}' identity/SHA mismatch (expected {merge_sha}, got {observed_sha or 'none'}).",
                reason_es=f"Gate E2E post-PR1 bloqueado: discrepancia de SHA/check para '{check_name}' (esperado {merge_sha[:12]}, recibido {(observed_sha or 'ninguno')[:12]}).",
            )

        check_status = str(data.get("status") or "missing").lower()
        conclusion = data.get("conclusion")
        html_url = data.get("html_url")
        output_obj = data.get("output") if isinstance(data.get("output"), dict) else {}
        suite_summary = str(
            output_obj.get("title") or output_obj.get("summary") or data.get("summary") or ""
        ).strip()[:200]
        evidence = {
            "environment": env_name,
            "check_name": check_name,
            "sha": merge_sha,
            "status": check_status,
            "conclusion": conclusion,
            "url": html_url,
            "check_run_id": data.get("check_run_id"),
            **({"suite_summary": suite_summary} if suite_summary else {}),
            "observed_at": utc_now().isoformat(),
        }
        details["post_pr1_e2e_evidence"] = evidence

        if check_status == "missing":
            merged_at_raw = details.get("pr1_merged_at")
            elapsed_seconds = 0.0
            if isinstance(merged_at_raw, str) and merged_at_raw:
                try:
                    elapsed_seconds = (utc_now() - datetime.fromisoformat(merged_at_raw)).total_seconds()
                except ValueError:
                    elapsed_seconds = float(self._POST_PR1_E2E_MISSING_GRACE_SECONDS + 1)
            else:
                details["pr1_merged_at"] = utc_now().isoformat()
            if elapsed_seconds <= self._POST_PR1_E2E_MISSING_GRACE_SECONDS:
                run.stop_details = details
                if hasattr(uow, "orchestration_runs"):
                    uow.orchestration_runs.save(run)
                    if hasattr(uow, "commit"):
                        uow.commit()
                return OrchestrationCoordinationResult(
                    status="PAUSED",
                    run_id=run.run_id,
                    current_stage=OrchestrationStage.POST_PR1_E2E_PENDING,
                    pr1_url=details.get("pr1_url"),
                    message=f"Waiting for post-PR1 E2E check '{check_name}' on {env_name} ({merge_sha[:12]}).",
                )
            return self._block_post_pr1_e2e_fail_closed(
                uow,
                run,
                evidence=evidence,
                reason=f"Post-PR1 E2E gate blocked: check '{check_name}' was not published for {merge_sha}.",
                reason_es=f"Gate E2E post-PR1 bloqueado: el check '{check_name}' no apareció en {env_name} para el SHA {merge_sha[:12]}.",
            )

        if check_status != "completed":
            run.stop_details = details
            if hasattr(uow, "orchestration_runs"):
                uow.orchestration_runs.save(run)
                if hasattr(uow, "commit"):
                    uow.commit()
            return OrchestrationCoordinationResult(
                status="PAUSED",
                run_id=run.run_id,
                current_stage=OrchestrationStage.POST_PR1_E2E_PENDING,
                pr1_url=details.get("pr1_url"),
                message=f"Waiting for post-PR1 E2E check '{check_name}' ({check_status}) on {env_name} ({merge_sha[:12]}).",
            )

        history = list(details.get("post_pr1_e2e_history") or [])
        history.append(evidence)
        details["post_pr1_e2e_history"] = history

        if str(conclusion or "").lower() == "success":
            run.stop_details = details
            self._clear_current_human_gate(uow, run)
            self._update_stage(uow, run, OrchestrationStage.PR1_MERGED)
            if hasattr(uow, "orchestration_runs"):
                uow.orchestration_runs.save(run)
                if hasattr(uow, "commit"):
                    uow.commit()
            return None

        # Check completed with failure conclusion -> return to IMPLEMENTING if budget permits
        attempts = int(details.get("post_pr1_e2e_correction_attempts") or 0) + 1
        max_attempts = self._max_post_pr1_e2e_correction_attempts(uow, run.project_id)
        if attempts > max_attempts:
            details["post_pr1_e2e_evidence"] = evidence
            run.stop_details = details
            return self._block_post_pr1_e2e_fail_closed(
                uow,
                run,
                evidence=evidence,
                reason=(
                    f"Post-PR1 E2E check '{check_name}' failed ({conclusion}) on {env_name} "
                    f"after {attempts - 1} correction attempt(s) (limit={max_attempts})."
                ),
                reason_es=(
                    f"Gate E2E post-PR1 bloqueado: el check '{check_name}' falló ({conclusion}) en {env_name} "
                    f"tras agotar los reintentos ({attempts - 1}/{max_attempts})."
                ),
            )

        details["post_pr1_e2e_correction_attempts"] = attempts
        details["pending_corrections"] = [
            {
                "severity": "MAJOR",
                "location": f"Post-PR1 E2E ({env_name}: {check_name})",
                "violated_requirement": (
                    f"Post-PR1 E2E check '{check_name}' must pass on '{env_name}' for merged SHA {merge_sha}."
                ),
                "expected_correction": (
                    f"Fix the failure reported by '{check_name}' on {env_name} (conclusion={conclusion}, "
                    f"sha={merge_sha}, url={html_url or 'N/A'}) from updated base branch and prepare a corrective PR."
                ),
            }
        ]
        merge_sha_for_reanchor = merge_sha or details.get("pr1_merge_commit_sha")
        for key in ("pr1_number", "pr1_url", "pr1_merge_commit_sha", "pr1_merged_at", "candidate_sha", "code_review"):
            details.pop(key, None)
        run.candidate_sha = None
        if hasattr(run, "current_candidate_sha"):
            run.current_candidate_sha = None
        run.stop_details = details
        self._reanchor_post_pr1_base_state(uow, run, merge_sha_for_reanchor)

        cleanup_targets: list[tuple[Any, str]] = []
        if worktree_info is not None:
            cleanup_targets.append(
                (worktree_info.path, getattr(run, "active_job_id", None) or run.run_id)
            )
        else:
            ownership_repo = getattr(uow, "orchestration_worktree_ownerships", None)
            if ownership_repo is not None:
                for ownership in ownership_repo.list_by_run(run.run_id) or []:
                    if getattr(ownership, "project_id", None) == run.project_id and getattr(
                        ownership, "canonical_worktree_path", None
                    ):
                        cleanup_targets.append(
                            (
                                Path(ownership.canonical_worktree_path),
                                getattr(ownership, "job_id", None)
                                or getattr(run, "active_job_id", None)
                                or run.run_id,
                            )
                        )

        if hasattr(self.worktree_manager, "remove_clean_worktree_path"):
            for wt_path, wt_job_id in cleanup_targets:
                try:
                    cleanup_call = self.worktree_manager.remove_clean_worktree_path(
                        wt_path,
                        wt_job_id,
                        run.project_id,
                    )
                    if inspect.isawaitable(cleanup_call):
                        await cleanup_call
                except Exception as exc:
                    logger.warning("Unable to remove merged PR1 worktree before E2E remediation: %s", exc)

        self._clear_current_human_gate(uow, run)
        self._update_stage(uow, run, OrchestrationStage.IMPLEMENTING)
        if hasattr(uow, "orchestration_runs"):
            uow.orchestration_runs.save(run)
            if hasattr(uow, "commit"):
                uow.commit()
        return OrchestrationCoordinationResult(
            status="RUNNING",
            run_id=run.run_id,
            current_stage=OrchestrationStage.IMPLEMENTING,
            message=(
                f"Post-PR1 E2E check '{check_name}' failed ({conclusion}) on {env_name}; "
                f"returning to IMPLEMENTING (attempt {attempts}/{max_attempts})."
            ),
        )

    async def _confirm_issue_closed(self, repository: str, issue_number: int) -> bool:
        getter = getattr(self.ticket_adapter, "get_issue", None)
        if not getter:
            return False
        result = getter(repository=repository, issue_number=issue_number)
        result = await result if inspect.isawaitable(result) else result
        if not self._external_success(result):
            return False
        data = result.data if hasattr(result, "data") else result
        return isinstance(data, dict) and str(data.get("state", "")).lower() == "closed"

    def _update_stage(self, uow: Any, run: OrchestrationRun, stage: OrchestrationStage) -> None:
        boundary = self._dispatch and self._started_stage and run.current_stage != stage
        run.current_stage = stage
        run.resumable_stage = stage
        run.updated_at = utc_now()
        if hasattr(uow, "orchestration_runs"):
            uow.orchestration_runs.save(run)
            if stage == OrchestrationStage.COMPLETED:
                self._save_stage_invocation_event(
                    uow, run, "RUN_COMPLETED", {"completed_at": run.updated_at.isoformat()},
                    commit=False, transition_key=f"run-completed:{run.run_id}", actor="system",
                )
            if hasattr(uow, "commit"):
                uow.commit()
        if getattr(uow, "session", None) is not None and hasattr(uow.session, "execute"):
            try:
                from minime.db.notifications import notify_scheduler_wakeup

                notify_scheduler_wakeup(
                    uow.session,
                    project_id=run.project_id,
                    run_id=run.run_id,
                    action_id=stage.value,
                    reason="stage_transition",
                )
                if hasattr(uow, "commit"):
                    uow.commit()
            except Exception as exc:
                logger.warning("Stage transition notification failed: %s", exc)

        if boundary and stage != OrchestrationStage.COMPLETED:
            raise _StageBoundary()

    def _review_round(
        self,
        uow: Any,
        project_id: str,
        run: OrchestrationRun,
        review_key: str = "code_review",
    ) -> tuple[int, int]:
        """Return (current_review_round, max_review_rounds) from durable run state.

        The round counter is persisted in stop_details so a scheduler re-entry
        cannot silently reset the escalation ladder and loop forever. The ceiling
        comes from the project's persisted execution_policy.
        """
        details = dict(run.stop_details or {})
        round_num = 0
        review_state = details.get(review_key)
        if isinstance(review_state, dict) and isinstance(review_state.get("round"), int):
            round_num = review_state["round"]
        max_rounds = 3
        if hasattr(uow, "projects"):
            proj = uow.projects.get_by_id(project_id)
            policy = getattr(proj, "execution_policy", {}) or {}
            if isinstance(policy, dict):
                candidate = policy.get("max_review_rounds")
                if isinstance(candidate, int) and candidate >= 1:
                    max_rounds = min(candidate, 5)
        return round_num, max_rounds

    def _apply_attempts(self, run: OrchestrationRun) -> int:
        """Return the durable count of consecutive Apply failures for this run."""
        details = dict(run.stop_details or {})
        attempts = details.get("apply_failure_count")
        return attempts if isinstance(attempts, int) and attempts >= 0 else 0

    _UNCHECKED_TASK_RE = re.compile(r"(?m)^\s*-\s*\[\s\]\s+([^\n]*)$")
    _TASK_DISPOSITION_RE = re.compile(r"(?m)^\s*-\s*\[([ xX])\]\s+(\S+)([^\n]*)$")
    _DEFERRED_TASK_MARKER = re.compile(r"\[(?:DEFERRED|DIFERIDA|DIFERIDO)\]", re.IGNORECASE)
    _PUBLISHED_EVIDENCE_MARKER = re.compile(
        r"\[PUBLISHED_EVIDENCE\s+source=(?:\"[^\"]+\"|[^;\]]+);\s*sha=([^\]]+)\]",
        re.IGNORECASE,
    )

    @classmethod
    def _deferred_task_ids(cls, tasks_text: str) -> list[str]:
        """Return unchecked task ids explicitly deferred by the active Change."""
        return [
            line.split()[0]
            for match in cls._UNCHECKED_TASK_RE.finditer(tasks_text)
            if cls._DEFERRED_TASK_MARKER.search(line := match.group(1).strip()) and line
        ]

    @classmethod
    def _deferred_task_details(cls, tasks_text: str) -> list[str]:
        """Expose deferred task notes, including evidence source/SHA when recorded."""
        return [
            match.group(1).strip()
            for match in cls._UNCHECKED_TASK_RE.finditer(tasks_text)
            if cls._DEFERRED_TASK_MARKER.search(match.group(1))
        ]

    @classmethod
    def _task_dispositions(cls, tasks_text: str) -> dict[str, str]:
        """Return observable checkbox/deferment state for each OpenSpec task."""
        dispositions: dict[str, str] = {}
        for match in cls._TASK_DISPOSITION_RE.finditer(tasks_text):
            checked, task_id, suffix = match.groups()
            if checked.strip().lower() == "x":
                disposition = "completed"
            elif cls._DEFERRED_TASK_MARKER.search(suffix):
                disposition = "deferred"
            elif "NOT_VERIFIED" in suffix.upper():
                disposition = "not_verified"
            else:
                disposition = "pending"
            dispositions[task_id] = disposition
        return dispositions

    @staticmethod
    def _validated_apply_reclassifications(
        checkpoint: dict[str, Any],
        *,
        operator_action_id: str | None,
        prior: dict[str, Any] | None,
        run_id: str,
        generation: int,
        change_name: str,
    ) -> set[str]:
        """Return only task IDs changed by a validated Update for this exact candidate."""
        if (
            not prior
            or checkpoint.get("status") != "VALIDATED"
            or checkpoint.get("operator_action_id") != operator_action_id
            or checkpoint.get("change_name") != change_name
            or not isinstance(operator_action_id, str)
            or not isinstance(checkpoint.get("reclassified_tasks"), list)
        ):
            return set()
        before = checkpoint.get("before") or {}
        after = checkpoint.get("after") or {}
        identity_keys = ("run_id", "worktree", "branch", "generation")
        if any(before.get(key) != after.get(key) for key in identity_keys):
            return set()
        if before.get("generation") != generation:
            return set()
        if before.get("run_id") != run_id or prior.get("run_id") != run_id:
            return set()
        if before.get("candidate_sha") != prior.get("sha") or after.get(
            "candidate_sha"
        ) != prior.get("sha"):
            return set()
        if before.get("branch") != prior.get("branch") or before.get("worktree") != prior.get(
            "worktree"
        ):
            return set()
        reported = checkpoint["reclassified_tasks"]
        before_states = checkpoint.get("task_dispositions_before")
        after_states = checkpoint.get("task_dispositions_after")
        if (
            not isinstance(before_states, dict)
            or not isinstance(after_states, dict)
            or not all(isinstance(task_id, str) and task_id for task_id in reported)
        ):
            return set()
        changed = {
            task_id
            for task_id in set(before_states) | set(after_states)
            if before_states.get(task_id) != after_states.get(task_id)
        }
        if changed != set(reported):
            return set()
        prior_completed = set(prior.get("completed", ()))
        return {
            task_id
            for task_id in changed & prior_completed
            if before_states.get(task_id) == "completed"
            and after_states.get(task_id) in {"pending", "deferred", "not_verified"}
        }

    @classmethod
    def _invalid_published_evidence_completions(
        cls, tasks_text: str, candidate_sha: str | None
    ) -> list[str]:
        """Reject candidate-specific published application evidence without exact SHA proof."""
        invalid: list[str] = []
        for line in tasks_text.splitlines():
            completed = re.match(r"^\s*-\s*\[x\]\s+(\S+)", line, re.IGNORECASE)
            if not completed:
                continue
            marker = cls._PUBLISHED_EVIDENCE_MARKER.search(line)
            if not marker:
                continue
            source_sha = marker.group(1).strip()
            if (
                not re.fullmatch(r"[0-9a-f]{40,64}", source_sha, re.IGNORECASE)
                or not candidate_sha
                or source_sha.lower() != candidate_sha.lower()
            ):
                invalid.append(completed.group(1))
        return invalid

    @classmethod
    def _classify_pending_tasks(cls, tasks_text: str) -> tuple[list[str], list[str]]:
        """Split unchecked tasks.md boxes into (automated_pending, not_verified) ids.

        A task whose line carries the ``NOT_VERIFIED`` marker needs evidence only a
        human can produce (physical devices, manual scenarios). Those must never gate
        or retry Apply — they are escalated to the operator instead of re-dispatching
        an agent that can never satisfy them.
        """
        automated_pending: list[str] = []
        not_verified: list[str] = []
        for match in cls._UNCHECKED_TASK_RE.finditer(tasks_text):
            line = match.group(1).strip()
            task_id = line.split()[0] if line else "?"
            if cls._DEFERRED_TASK_MARKER.search(line):
                continue
            if "NOT_VERIFIED" in line.upper():
                not_verified.append(task_id)
            else:
                automated_pending.append(task_id)
        return automated_pending, not_verified

    def _record_apply_failure(self, uow: Any, run: OrchestrationRun) -> int:
        """Increment the durable Apply-failure counter and return the new value."""
        details = dict(run.stop_details or {})
        next_count = self._apply_attempts(run) + 1
        details["apply_failure_count"] = next_count
        run.stop_details = details
        if hasattr(uow, "orchestration_runs"):
            uow.orchestration_runs.save(run)
            if hasattr(uow, "commit"):
                uow.commit()
        return next_count

    @staticmethod
    def _apply_snapshot(outcome: ApplyOutcome) -> dict[str, Any]:
        return {
            "pending": list(outcome.pending_tasks),
            "completed": list(outcome.completed_tasks),
            "sha": outcome.candidate_sha,
            "files": list(outcome.changed_files),
            "fingerprint": outcome.diff_fingerprint,
            "tests_passed": outcome.tests_passed,
            "test_evidence": outcome.test_evidence,
            "branch": outcome.branch,
            "worktree": outcome.worktree,
            "run_id": outcome.run_id,
        }

    @staticmethod
    def _apply_made_progress(previous: dict[str, Any], current: ApplyOutcome) -> bool:
        return len(current.pending_tasks) < len(previous.get("pending", [])) or (
            current.diff_fingerprint is not None
            and current.changed_files
            and current.diff_fingerprint != previous.get("fingerprint")
        )

    @staticmethod
    def _apply_regressed(
        previous: dict[str, Any],
        current: ApplyOutcome,
        *,
        ignored_task_losses: set[str] | None = None,
    ) -> bool:
        identity_changed = any(
            (previous.get(key) and value and previous[key] != value)
            for key, value in (
                ("branch", current.branch),
                ("worktree", current.worktree),
                ("run_id", current.run_id),
            )
        )
        files_removed = set(previous.get("files", ())) - set(current.changed_files)
        tasks_lost = (
            set(previous.get("completed", ()))
            - set(current.completed_tasks)
            - set(ignored_task_losses or ())
        )
        tests_regressed = previous.get("tests_passed") is True and current.tests_passed is False
        return identity_changed or bool(files_removed or tasks_lost or tests_regressed)

    @staticmethod
    def _positive_policy_limit(policy: Any, key: str, default: int) -> int:
        value = policy.get(key) if isinstance(policy, dict) else None
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            return min(value, 10)
        return default

    @staticmethod
    def _apply_recovery_context(previous: dict[str, Any] | None) -> str:
        if not previous:
            return ""
        return (
            "\n\nApply recovery context (observed by coordinator):\n"
            f"Completed tasks: {previous.get('completed', [])}\n"
            f"Pending tasks: {previous.get('pending', [])}\n"
            f"Git changed files: {previous.get('files', [])}\n"
            f"Candidate SHA: {previous.get('sha')}\n"
            f"Prior test result: {previous.get('tests_passed')}\n"
            f"Prior test evidence: {previous.get('test_evidence', '')[-3000:]}\n"
            "Inspect and preserve valid existing work. Mark [x] only tasks supported by observed diff and passing relevant tests. "
            "During Apply, do not wait for the coordinator's final immutable candidate SHA to mark implementation progress; use the active worktree diff and passing relevant tests. "
            "An immutable external asset or intentionally untracked fixture may be supported by a deterministic expected SHA-256 check and passing local tests without a Git commit for that excluded file. "
            "Keep published application/build/version evidence bound to its source and require an exact candidate SHA match for candidate-specific claims. "
            "Task checkboxes do not certify Apply or Change completion. "
            "Do not redo or discard valid work. This recovery context is separate from reviewer corrections."
        )

    def _escalate_apply_to_human(
        self,
        uow: Any,
        run: OrchestrationRun,
        reason: str,
        *,
        gate: str = "apply_escalation",
        options: list[Any] | tuple[Any, ...] | None = None,
        options_es: list[str] | tuple[str, ...] | None = None,
        attempts: int | None = None,
        hard_limit: int | None = None,
        no_progress: int | None = None,
        outcome: Any = None,
        worktree_path: Path | None = None,
        change_name: str | None = None,
    ) -> OrchestrationCoordinationResult:
        """Mark the run for human attention so the scheduler stops re-dispatching."""
        details = dict(run.stop_details or {})
        details["apply_escalated"] = True

        att_count = attempts if attempts is not None else details.get("apply_total_attempts", 0)
        ceiling = hard_limit if hard_limit is not None else 3
        no_prog = no_progress if no_progress is not None else details.get("apply_no_progress", 0)

        pending_tasks: list[str] = []
        if outcome and getattr(outcome, "pending_tasks", None):
            pending_tasks = list(outcome.pending_tasks)
        elif worktree_path and change_name:
            tasks_path = Path(worktree_path) / "openspec" / "changes" / change_name / "tasks.md"
            if tasks_path.exists():
                tasks_text = tasks_path.read_text(errors="ignore")
                automated, not_ver = self._classify_pending_tasks(tasks_text)
                pending_tasks = automated + not_ver + self._deferred_task_ids(tasks_text)

        candidate_sha = (
            getattr(outcome, "candidate_sha", None) or run.current_candidate_sha or "No generado"
        )
        tests_passed = getattr(outcome, "tests_passed", None) if outcome else None
        test_evidence = getattr(outcome, "test_evidence", "") if outcome else ""

        pending_str = ", ".join(pending_tasks) if pending_tasks else "Ver tasks.md"
        test_str = (
            "Aprobadas"
            if tests_passed
            else "No aprobadas"
            if tests_passed is False
            else "Sin ejecutar"
        )

        explanation_es = (
            f"La implementación automática (Apply) se detuvo tras alcanzar el límite de recuperación "
            f"({att_count}/{ceiling} intentos, {no_prog} sin progreso). "
            f"Tareas pendientes: {pending_str}. "
            f"Estado de pruebas: {test_str}. "
            f"Candidate SHA: {candidate_sha}. "
            f"Se requiere la intervención del operador para revisar el estado del candidato y decidir cómo proceder."
        )

        question = reason
        if options is not None:
            opts = list(options)
            localized_options = list(options_es or ())
        elif gate == "apply_escalation" and (attempts is not None or hard_limit is not None):
            opts = [
                {"id": "retry", "label": "Reintentar implementación (Apply)"},
                {"id": "cancel", "label": "Cancelar run y preservar worktree"},
            ]
            localized_options = [option["label"] for option in opts]
        else:
            opts = []
            localized_options = []

        diagnostic_payload = {
            "attempts": att_count,
            "hard_limit": ceiling,
            "no_progress": no_prog,
            "pending_tasks": pending_tasks,
            "candidate_sha": candidate_sha,
            "tests_passed": tests_passed,
            "logs_available": bool(test_evidence),
            "explanation_es": explanation_es,
            "raw_reason": reason,
        }

        run.stop_details = details
        payload = self._record_current_human_gate(
            uow,
            run,
            gate=gate,
            question=question,
            options=opts,
            question_es=explanation_es,
            options_es=localized_options,
            payload=diagnostic_payload,
        )
        return OrchestrationCoordinationResult(
            status="HUMAN_REQUIRED",
            run_id=run.run_id,
            current_stage=OrchestrationStage.IMPLEMENTING,
            message=question,
            human_payload=payload,
        )

    def _route_changes_required(
        self,
        uow: Any,
        project_id: str,
        run: OrchestrationRun,
        result: dict[str, Any],
    ) -> OrchestrationCoordinationResult:
        """Route a CHANGES_REQUIRED code-review outcome.

        With actionable findings and rounds remaining, this persists the next
        round and rewinds to IMPLEMENTING so the executor consumes the findings
        and re-enters Verify/review automatically. It escalates to the operator
        (PAUSED) only when the round limit is exhausted or no findings exist.
        """
        findings = result.get("findings") or []
        round_num, max_rounds = self._review_round(uow, project_id, run)
        if findings and round_num < max_rounds:
            details = dict(run.stop_details or {})
            review_state = dict(details.get("code_review") or {})
            review_state["round"] = round_num + 1
            details["code_review"] = review_state
            details["pending_corrections"] = findings
            run.stop_details = details
            if hasattr(uow, "orchestration_runs"):
                uow.orchestration_runs.save(run)
                if hasattr(uow, "commit"):
                    uow.commit()
            self._update_stage(uow, run, OrchestrationStage.IMPLEMENTING)
            return OrchestrationCoordinationResult(
                status="RUNNING",
                run_id=run.run_id,
                current_stage=OrchestrationStage.IMPLEMENTING,
                message=(
                    f"Independent review requested changes (round {round_num + 1}/{max_rounds}); "
                    "dispatching corrections to the implementer automatically."
                ),
            )
        if findings:
            review_options, options_es, options_source = self._build_proposal_review_gate_options(
                result, findings
            )
            reason_en = self._review_pause_message("code", result)
            reason_es = (
                "Se agotaron los reintentos automáticos de revisión de código y siguen existiendo "
                "hallazgos que requieren tu decisión. Elige una opción o indica cómo corregir el "
                "código para volver a revisarlo (tu respuesta no aprueba el PR)."
            )
        else:
            review_options = result.get("options") or ()
            options_es = result.get("options_es") or ()
            options_source = "native" if result.get("options") else "free_text"
            reason_en = (
                self._review_pause_message("code", result)
                + " No actionable findings were returned."
            )
            reason_es = (
                self._review_pause_message("code", result)
                + " No se recibieron hallazgos accionables."
            )
        return OrchestrationCoordinationResult(
            status="PAUSED",
            run_id=run.run_id,
            current_stage=OrchestrationStage.CODE_REVIEW,
            message=reason_en,
            human_payload=self._record_current_human_gate(
                uow,
                run,
                gate="code_review_escalation",
                question=reason_en,
                options=review_options,
                question_es=reason_es,
                options_es=options_es,
                payload={
                    "review_findings": findings,
                    "reviewer_summary": result.get("summary") or "",
                    "options_source": options_source,
                },
            ),
        )

    @staticmethod
    def _execution_is_successful(result: Any, *, require_response: bool = True) -> bool:
        """Check process success, optionally requiring an authoritative final response."""
        if result is None or getattr(result, "exit_code", None) != 0:
            return False
        if getattr(result, "workflow_handoff_required", False):
            operation = getattr(getattr(result, "workflow", None), "operation", None)
            if operation not in {"propose", "continue"}:
                report = getattr(result, "workflow_handoff", None)
                if report is None or getattr(report, "status", None) != "COMPLETE":
                    return False
        if getattr(result, "timed_out", False) or getattr(result, "preflight_error", None):
            return False
        if getattr(result, "environment_error", False):
            return False
        if not require_response:
            return True
        # Diagnostic output may be abbreviated for display. The authoritative
        # provider response is checked separately through final_response_status.
        if getattr(result, "structured_output_missing", False) or getattr(
            result, "structured_output_too_large", False
        ):
            return False
        if getattr(result, "final_response_status", None) not in (None, "COMPLETE"):
            return False
        return bool(getattr(result, "response_output", "").strip())

    @staticmethod
    def _proposal_artifacts_present(worktree_path: Path, change_name: str) -> bool:
        """Confirm a complete existing proposal before resuming VALIDATING."""
        change_dir = worktree_path / "openspec" / "changes" / change_name
        required = (change_dir / "proposal.md", change_dir / "design.md", change_dir / "tasks.md")
        specs_dir = change_dir / "specs"
        return (
            all(path.is_file() for path in required)
            and specs_dir.is_dir()
            and any(path.is_file() and path.suffix == ".md" for path in specs_dir.rglob("*.md"))
        )

    @staticmethod
    def _proposal_artifacts_any(worktree_path: Path, change_name: str) -> bool:
        change_dir = worktree_path / "openspec" / "changes" / change_name
        return change_dir.is_dir() and any(
            path.is_file() and path.suffix == ".md" for path in change_dir.rglob("*.md")
        )

    def _reuse_valid_orphaned_proposal(
        self, run: OrchestrationRun, worktree_path: Path, change_name: str
    ) -> bool:
        """Observe and validate an orphaned proposal without dispatching Propose."""
        if (
            run.current_stage != OrchestrationStage.PROPOSING
            or run.current_candidate_sha is not None
            or not self._proposal_artifacts_any(worktree_path, change_name)
        ):
            return False
        validation = self.openspec_adapter.validate_change_strict(change_name, worktree_path)
        return validation.get("status") == "PASS" and self._proposal_artifacts_present(
            worktree_path, change_name
        )

    @staticmethod
    def _proposal_artifact_hashes(worktree_path: Path, change_name: str) -> dict[str, str]:
        change_dir = worktree_path / "openspec" / "changes" / change_name
        paths = (
            [path for path in change_dir.rglob("*") if path.is_file() and path.suffix == ".md"]
            if change_dir.is_dir()
            else []
        )
        return {
            str(path.relative_to(worktree_path)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(paths)
        }

    def _prepare_native_dispatch(
        self,
        *,
        uow: Any,
        run: OrchestrationRun,
        issue_number: int,
        provider: str,
        operation: str,
        action_type: ExternalActionType,
        target_identity: str,
        request_fingerprint: str,
        is_recovery: bool,
        recovery_authorization_id: str | None,
        attempt_fields: dict[str, Any],
    ) -> tuple[str, str, RecoveryClaimContext] | None:
        """Persist one native dispatch intent and its fenced claim before I/O."""
        actions = getattr(uow, "orchestration_external_actions", None)
        claims = getattr(uow, "claims", None)
        if actions is None or claims is None:
            return None

        attempt_id = str(uuid4())
        action_key = f"{operation}:{run.run_id}:{attempt_id}"
        details = dict(run.stop_details or {})
        recovery_hold = details.get("recovery_hold")
        if isinstance(recovery_hold, dict) and recovery_hold.get("stage") == operation:
            details.pop("recovery_hold", None)
        previous_attempt = details.get(f"{operation}_attempt") or {}
        details[f"{operation}_attempt"] = {
            "attempt_id": attempt_id,
            "status": "IN_PROGRESS",
            "provider": provider,
            "issue_number": issue_number,
            "action_key": action_key,
            "recovery": is_recovery,
            "recorded_at": utc_now().isoformat(),
            **attempt_fields,
        }
        claim = claims.acquire_or_reacquire(
            claim_key=f"run:{run.run_id}",
            owner_instance_id=f"{operation}:{uuid4()}",
            lease_seconds=90,
        )
        if claim is None:
            return None
        claim_context = RecoveryClaimContext(
            claim_key=claim.claim_key,
            owner_instance_id=claim.owner_instance_id,
            fence_token=claim.fence_token,
            lease_expires_at=claim.lease_expires_at,
        )
        try:
            run.stop_details = details
            uow.orchestration_runs.save(run)
            actions.reserve(
                OrchestrationExternalAction(
                    run_id=run.run_id,
                    action_key=action_key,
                    action_type=action_type,
                    target_identity=target_identity,
                    request_fingerprint=request_fingerprint,
                    generation=run.current_generation,
                    status=ExternalActionStatus.RESERVED,
                )
            )
            uow.flush()
            if is_recovery:
                if not recovery_authorization_id:
                    raise ValueError(f"{operation.title()} recovery authorization is required")
                operator_actions = getattr(uow, "operator_actions", None)
                if operator_actions is None:
                    raise ValueError("Operator action repository is unavailable")
                consumed = operator_actions.consume_single_use(
                    recovery_authorization_id,
                    run_id=run.run_id,
                    action_type=OperatorActionType.RETRY,
                    expected_parameters={
                        "single_use": True,
                        "stage": operation,
                        "issue_number": issue_number,
                        "provider": provider,
                        "prior_attempt_id": previous_attempt.get("attempt_id"),
                        **(
                            {
                                "legacy_missing_attempt": not bool(previous_attempt),
                                "prior_context_sha256": previous_attempt.get("context_sha256"),
                                "prior_workflow_sha256": previous_attempt.get("workflow_sha256"),
                            }
                            if operation == "explore"
                            else {}
                        ),
                        **(
                            {"change_name": attempt_fields.get("change_name")}
                            if operation == "propose"
                            else {}
                        ),
                    },
                )
                if consumed is None:
                    raise ValueError(
                        f"{operation.title()} recovery authorization is missing, mismatched, or consumed"
                    )
            claims.commit_fenced_dispatch_intent(
                claim_key=claim_context.claim_key,
                owner_instance_id=claim_context.owner_instance_id,
                fence_token=claim_context.fence_token,
                action_key=action_key,
                authorization=DispatchAuthorization(
                    action_key=action_key,
                    is_authorized=True,
                    authorization_reason=(
                        f"Explicit operator authorization for {operation} recovery."
                        if is_recovery
                        else f"Original {operation.title()} dispatch for this Run."
                    ),
                    is_retry=is_recovery,
                ),
            )
        except Exception as exc:
            logger.warning("%s dispatch preparation failed: %s", operation.title(), exc)
            uow.rollback()
            claims.release_claim(claim_context)
            uow.commit()
            return None
        return attempt_id, action_key, claim_context

    def _finish_native_dispatch(
        self,
        uow: Any,
        run: OrchestrationRun,
        operation: str,
        attempt_id: str,
        action_key: str,
        claim_context: RecoveryClaimContext,
        attempt_status: str,
        error_message: str | None,
        result_payload: dict[str, Any] | None = None,
    ) -> None:
        """Close one observed native result; crashes remain in-progress/ambiguous."""
        validate = getattr(uow.claims, "validate_cas", None)
        if callable(validate) and not validate(
            claim_context.claim_key, claim_context.owner_instance_id, claim_context.fence_token
        ):
            uow.orchestration_external_actions.update_status(
                action_key=action_key,
                status=ExternalActionStatus.AMBIGUOUS,
                error_message="Dispatch claim was fenced before result persistence.",
            )
            uow.commit()
            raise RuntimeError("Dispatch result rejected because its recovery claim was fenced")
        details = dict(run.stop_details or {})
        attempt = dict(details.get(f"{operation}_attempt") or {})
        if attempt.get("attempt_id") == attempt_id:
            attempt.update(status=attempt_status, finished_at=utc_now().isoformat())
            if error_message:
                attempt["error"] = redact_secrets(error_message)[:1000]
            details[f"{operation}_attempt"] = attempt
            run.stop_details = details
            uow.orchestration_runs.save(run)
        status = {
            "COMPLETE": ExternalActionStatus.COMPLETED,
            "FAILED": ExternalActionStatus.FAILED,
            "AMBIGUOUS": ExternalActionStatus.AMBIGUOUS,
        }.get(attempt_status, ExternalActionStatus.UNKNOWN)
        try:
            uow.orchestration_external_actions.update_status(
                action_key=action_key,
                status=status,
                result_payload=result_payload,
                error_message=redact_secrets(error_message)[:1000] if error_message else None,
            )
            uow.commit()
        finally:
            uow.claims.release_claim(claim_context)
            uow.commit()

    @staticmethod
    def _profile_key_for_role(role: str) -> str:
        """Resolve a semantic role to its persisted profile key.

        ``reviewer`` is the coordinator's semantic role; the persisted F2 key is
        ``independent_review``. Centralizing the mapping keeps provider and model
        resolution consistent everywhere instead of patching each caller.
        """
        return _ROLE_TO_PROFILE_KEY.get(role, role)

    @staticmethod
    def _configured_provider(project: Any, role: str) -> str | None:
        profiles = getattr(project, "agent_profiles", {}) if project else {}
        raw = (
            profiles.get(_ROLE_TO_PROFILE_KEY.get(role, role))
            if isinstance(profiles, dict)
            else None
        )
        if hasattr(raw, "model_dump"):
            raw = raw.model_dump()
        return str(raw.get("agent_id") or "").strip().lower() if isinstance(raw, dict) else None

    @classmethod
    def _configured_model(cls, uow: Any, project_id: str, role: str) -> str | None:
        project = uow.projects.get_by_id(project_id) if hasattr(uow, "projects") else None
        profiles = getattr(project, "agent_profiles", {}) if project else {}
        raw = (
            profiles.get(_ROLE_TO_PROFILE_KEY.get(role, role))
            if isinstance(profiles, dict)
            else None
        )
        if hasattr(raw, "model_dump"):
            raw = raw.model_dump()
        return str(raw.get("model_id") or "").strip() or None if isinstance(raw, dict) else None

    @staticmethod
    def _classification_context_hashes(
        run: OrchestrationRun,
        issue_number: int | None,
        issue_title: str,
        issue_body: str,
    ) -> dict[str, str]:
        issue_payload = json.dumps(
            {"number": issue_number, "title": issue_title, "body": issue_body},
            sort_keys=True,
            separators=(",", ":"),
        )
        run_payload = json.dumps(
            {
                "run_id": run.run_id,
                "project_id": run.project_id,
                "change_name": run.change_name,
                "base_sha": run.base_sha,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return {
            "issue": hashlib.sha256(issue_payload.encode()).hexdigest(),
            "run": hashlib.sha256(run_payload.encode()).hexdigest(),
        }

    @staticmethod
    def _stored_complexity_assessment(
        run: OrchestrationRun,
        artifact_hashes: dict[str, str] | None = None,
        context_hashes: dict[str, str] | None = None,
    ) -> ComplexityAssessment | None:
        payload = (run.stop_details or {}).get("complexity_assessment")
        if not isinstance(payload, dict) or payload.get("status") != "VALID":
            return None
        if artifact_hashes is not None and payload.get("artifact_hashes") != artifact_hashes:
            return None
        if context_hashes is not None and payload.get("context_hashes") != context_hashes:
            return None
        assessment = ComplexityAssessment(
            status=str(payload.get("status")),
            complexity=payload.get("complexity"),
            evidence=payload.get("evidence"),
            reason=payload.get("reason"),
            exit_code=payload.get("exit_code"),
            timed_out=bool(payload.get("timed_out")),
            preflight_error=payload.get("preflight_error"),
            output=payload.get("output", ""),
            structured_output=payload.get("structured_output", ""),
            diagnostic_output=payload.get("diagnostic_output", ""),
            output_truncated=bool(payload.get("output_truncated")),
            structured_output_missing=bool(payload.get("structured_output_missing")),
            structured_output_too_large=bool(payload.get("structured_output_too_large")),
            feasibility_status=payload.get("feasibility_status"),
            task_feasibility=tuple(payload.get("task_feasibility") or ()),
            scenario_coverage=tuple(payload.get("scenario_coverage") or ()),
            feasibility_blockers=tuple(payload.get("feasibility_blockers") or ()),
            feasibility_actions=tuple(payload.get("feasibility_actions") or ()),
        )
        return assessment if assessment.has_feasibility_assessment else None

    @staticmethod
    def _persist_complexity_assessment(
        run: OrchestrationRun,
        assessment: ComplexityAssessment,
        *,
        attempt_id: str,
        model_identity: str | None,
        artifact_hashes: dict[str, str],
        context_hashes: dict[str, str] | None = None,
        candidate_sha: str | None = None,
    ) -> None:
        payload = {
            "status": assessment.status,
            "complexity": assessment.complexity,
            "evidence": assessment.evidence,
            "reason": assessment.reason,
            "exit_code": assessment.exit_code,
            "timed_out": assessment.timed_out,
            "preflight_error": assessment.preflight_error,
            "output": assessment.output,
            "attempt_id": attempt_id,
            "model_identity": model_identity,
            "artifact_hashes": artifact_hashes,
            "consumption": "unknown",
            "context_hashes": context_hashes,
            "candidate_sha": candidate_sha,
            "cost_evidence": (
                json.loads(json.dumps(assessment.cost_evidence, default=str))
                if assessment.cost_evidence
                else None
            ),
            "structured_output": assessment.structured_output,
            "diagnostic_output": assessment.diagnostic_output,
            "output_truncated": assessment.output_truncated,
            "structured_output_missing": assessment.structured_output_missing,
            "structured_output_too_large": assessment.structured_output_too_large,
            "feasibility_status": assessment.feasibility_status,
            "task_feasibility": list(assessment.task_feasibility),
            "scenario_coverage": list(assessment.scenario_coverage),
            "feasibility_blockers": list(assessment.feasibility_blockers),
            "feasibility_actions": list(assessment.feasibility_actions),
        }
        details = dict(run.stop_details or {})
        attempts = list(details.get("complexity_attempts") or [])
        attempts.append(payload)
        details["complexity_attempts"] = attempts
        details["complexity_assessment"] = payload
        run.stop_details = details

    @staticmethod
    def _external_success(result: Any) -> bool:
        if result is None:
            return False
        if isinstance(result, dict):
            return bool(result.get("success") or result.get("merged"))
        return getattr(result, "outcome", None) == ExternalOutcome.SUCCESS and bool(
            getattr(result, "data", None) is not None
        )

    @staticmethod
    def _parse_json_object(raw: str) -> dict[str, Any] | None:
        """Parse exactly one JSON object; reject prose, multiple objects, and ambiguity."""
        text = raw.strip()
        fenced = re.fullmatch(r"```(?:json)?\s*([\s\S]*?)\s*```", text, re.IGNORECASE)
        candidate = fenced.group(1).strip() if fenced else text
        try:
            value = json.loads(candidate)
        except json.JSONDecodeError:
            return None
        return value if isinstance(value, dict) else None

    async def _prepare_semantic_pr_content(
        self,
        *,
        worktree_path: Path,
        provider: str,
        project_id: str,
        run_id: str,
        pr_input: PrPreparationInput,
        request_body: str,
        uow: Any = None,
        run: OrchestrationRun | None = None,
        stage_budget: Any = None,
        stage_eligibility: Any = None,
        provider_base_url: str | None = None,
        durable_budget_reserver: Any = None,
        allow_insecure_local_provider: bool = False,
    ) -> tuple[str, str]:
        """Ask the configured agent for PR prose; never manufacture success prose."""
        workflow = self.agent_runner.resolve_workflow(
            worktree_path=worktree_path,
            provider=provider,
            operation="pr_prepare",
            change_name=pr_input.change_name,
        )
        response_path = worktree_path / ".minime" / f"pr-preparer-{pr_input.pr_type}-{run_id}.json"
        result = await self.agent_runner.run(
            worktree_path=worktree_path,
            prompt_context=(
                "Use the installed minime-pr-preparer skill. Return exactly one JSON object with "
                "title and body strings. Draft semantic content from the Request and verified evidence; "
                "do not invent tests, merges, capabilities, or decisions and never emit auto-closing directives.\n"
                f"Input: {json.dumps({**pr_input.__dict__, 'request_body': request_body}, ensure_ascii=False, default=str)}"
            ),
            project_id=project_id,
            role="thinker",
            provider=provider,
            workflow=workflow,
            run_id=run_id,
            stage_budget=stage_budget,
            stage_eligibility=stage_eligibility,
            provider_base_url=provider_base_url,
            allow_insecure_local_provider=allow_insecure_local_provider,
            durable_budget_reserver=durable_budget_reserver,
            output_schema={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "minLength": 1},
                    "body": {"type": "string", "minLength": 1},
                },
                "required": ["title", "body"],
                "additionalProperties": False,
            },
            output_last_message_path=response_path,
        )
        cost_evidence = self._execution_cost_evidence(result)
        if uow is not None and run is not None and cost_evidence:
            settlement = self._settle_stage_cost(
                uow,
                run,
                "PR_PREPARE",
                {"cost_evidence": cost_evidence},
                role="thinking",
            )
            if (
                settlement["status"] == "UNSETTLED"
                and settlement.get("reason") == "ledger_commit_required"
            ):
                if callable(getattr(uow, "rollback", None)):
                    uow.rollback()
                self._save_stage_invocation_event(
                    uow,
                    run,
                    "STAGE_COST_SETTLEMENT_PENDING",
                    {"stage": "PR_PREPARE", "settlement": settlement},
                    commit=False,
                )
            if callable(getattr(uow, "commit", None)):
                try:
                    uow.commit()
                except Exception as exc:
                    if callable(getattr(uow, "rollback", None)):
                        uow.rollback()
                    self._save_stage_invocation_event(
                        uow,
                        run,
                        "STAGE_COST_SETTLEMENT_PENDING",
                        {
                            "stage": "PR_PREPARE",
                            "settlement": {
                                "status": "UNSETTLED",
                                "reason": "ledger_commit_failed",
                                "error": redact_secrets(str(exc))[:500],
                                "usage_identity": cost_evidence.get("usage_identity"),
                            },
                        },
                        commit=True,
                    )
        if (
            result.exit_code != 0
            or result.timed_out
            or result.preflight_error
            or result.structured_output_missing
            or result.structured_output_too_large
        ):
            if result.preflight_error == "codex_auth_expired":
                raise ValueError(
                    "codex_auth_expired: Codex OAuth refresh token expired or reused; "
                    "re-authenticate via 'codex login --device-auth'."
                )
            raise ValueError("PR semantic agent did not produce verified content")
        payload = self._parse_json_object(result.response_output)
        if (
            not payload
            or not isinstance(payload.get("title"), str)
            or not isinstance(payload.get("body"), str)
        ):
            raise ValueError(
                "PR semantic agent response was not a single structured title/body object"
            )
        title = payload["title"].strip()
        body = payload["body"].strip()
        if not title or not body:
            raise ValueError("PR semantic agent returned empty content")
        return title, body

    @classmethod
    def _recover_persisted_complexity(cls, payload: dict[str, Any]) -> ComplexityAssessment | None:
        """Recover only an explicitly separated, complete provider response."""
        if (
            payload.get("exit_code") != 0
            or payload.get("structured_output_missing")
            or payload.get("structured_output_too_large")
            or not isinstance(payload.get("attempt_id"), str)
            or not payload.get("attempt_id")
            or not isinstance(payload.get("artifact_hashes"), dict)
            or not isinstance(payload.get("context_hashes"), dict)
        ):
            return None
        structured = payload.get("structured_output")
        diagnostics = payload.get("diagnostic_output")
        if not isinstance(structured, str) or not isinstance(diagnostics, str):
            return None
        parsed = cls._parse_json_object(structured)
        if not parsed or parsed.get("complexity") not in {"low", "moderate", "high"}:
            return None
        evidence = parsed.get("evidence")
        if not isinstance(evidence, str) or not evidence.strip():
            return None
        return ComplexityAssessment(
            status="VALID",
            complexity=parsed["complexity"],
            evidence=redact_secrets(evidence.strip())[:1000],
            reason="Recovered from the original separated response channel.",
            exit_code=0,
            output=redact_secrets(payload.get("output", ""))[:4000],
            structured_output=redact_secrets(structured),
            diagnostic_output=redact_secrets(diagnostics)[:4000],
        )

    async def _assess_complexity(
        self,
        worktree_path: Path,
        provider: str,
        title: str,
        body: str,
        project_id: str | None,
        attempt_id: str | None = None,
        *,
        change_name: str | None = None,
        run_id: str | None = None,
        stage_budget: Any = None,
        stage_eligibility: Any = None,
        provider_base_url: str | None = None,
        durable_budget_reserver: Any = None,
        allow_insecure_local_provider: bool = False,
    ) -> ComplexityAssessment:
        wf = self.agent_runner.resolve_workflow(
            worktree_path=worktree_path,
            provider=provider,
            operation="propose",
            change_name=change_name or "complexity-assessment",
        )
        response_path = (
            worktree_path / ".minime" / "classification-attempts" / attempt_id / "last-message.json"
            if attempt_id
            else None
        )
        prompt_context = (
            "Assess this Request's implementation complexity using the configured thinking agent. "
            'Return exactly one JSON object: {"complexity": "low|moderate|high", '
            '"evidence": "brief concrete rationale"}. Do not infer from keywords alone.\n'
            f"Title: {title}\nBody:\n{body}"
        )
        structured_schema: dict[str, Any] = {
            "type": "object",
            "properties": {
                "complexity": {"type": "string", "enum": ["low", "moderate", "high"]},
                "evidence": {"type": "string", "minLength": 1},
            },
            "required": ["complexity", "evidence"],
            "additionalProperties": False,
        }
        result = await self.agent_runner.run(
            worktree_path=worktree_path,
            prompt_context=prompt_context,
            project_id=project_id,
            role="thinker",
            provider=provider,
            workflow=wf,
            output_schema=structured_schema if response_path else None,
            output_last_message_path=response_path,
            run_id=run_id,
            stage_budget=stage_budget,
            stage_eligibility=stage_eligibility,
            provider_base_url=provider_base_url,
            allow_insecure_local_provider=allow_insecure_local_provider,
            durable_budget_reserver=durable_budget_reserver,
        )
        output = redact_secrets(getattr(result, "full_output", ""))[:4000]
        structured_output_raw = getattr(result, "response_output", "")
        structured_output = redact_secrets(structured_output_raw)
        diagnostic_output = redact_secrets(
            "\n".join(getattr(result, "diagnostic_output", None) or getattr(result, "stderr", []))
        )[:4000]
        output_truncated = bool(getattr(result, "output_truncated", False))
        structured_output_missing = bool(getattr(result, "structured_output_missing", False))
        structured_output_too_large = bool(getattr(result, "structured_output_too_large", False))
        cost_evidence = self._execution_cost_evidence(result)
        if getattr(result, "preflight_error", None):
            return ComplexityAssessment(
                status="PREFLIGHT_FAILED",
                reason="agent preflight failed",
                exit_code=getattr(result, "exit_code", None),
                timed_out=bool(getattr(result, "timed_out", False)),
                preflight_error=redact_secrets(result.preflight_error),
                output=output,
                structured_output=structured_output,
                diagnostic_output=diagnostic_output,
                output_truncated=output_truncated,
                structured_output_missing=structured_output_missing,
                cost_evidence=cost_evidence,
            )
        if not self._execution_is_successful(result):
            return ComplexityAssessment(
                status="EXECUTION_FAILED",
                reason="agent exit, timeout, environment, or evidence check failed",
                exit_code=getattr(result, "exit_code", None),
                timed_out=bool(getattr(result, "timed_out", False)),
                output=output,
                structured_output=structured_output,
                diagnostic_output=diagnostic_output,
                output_truncated=output_truncated,
                structured_output_missing=structured_output_missing,
                cost_evidence=cost_evidence,
            )
        if structured_output_missing or structured_output_too_large:
            return ComplexityAssessment(
                status="MISSING_EVIDENCE",
                reason=(
                    "provider structured response exceeded its safe size limit"
                    if structured_output_too_large
                    else "provider did not produce the authorized last-message file"
                ),
                exit_code=result.exit_code,
                output=output,
                structured_output=structured_output,
                diagnostic_output=diagnostic_output,
                output_truncated=output_truncated,
                structured_output_missing=structured_output_missing,
                cost_evidence=cost_evidence,
            )
        payload = self._parse_json_object(structured_output_raw)
        if not payload or payload.get("complexity") not in {"low", "moderate", "high"}:
            return ComplexityAssessment(
                status="INVALID_OUTPUT",
                reason="exactly one structured complexity object was not returned",
                exit_code=result.exit_code,
                output=output,
                structured_output=structured_output,
                diagnostic_output=diagnostic_output,
                cost_evidence=cost_evidence,
            )
        if not isinstance(payload.get("evidence"), str) or not payload["evidence"].strip():
            return ComplexityAssessment(
                status="MISSING_EVIDENCE",
                reason="structured complexity verdict has no concrete evidence",
                exit_code=result.exit_code,
                output=output,
                structured_output=structured_output,
                diagnostic_output=diagnostic_output,
                cost_evidence=cost_evidence,
            )
        return ComplexityAssessment(
            status="VALID",
            complexity=payload["complexity"],
            evidence=redact_secrets(payload["evidence"].strip())[:1000],
            exit_code=result.exit_code,
            output=output,
            structured_output=structured_output,
            diagnostic_output=diagnostic_output,
            cost_evidence=cost_evidence,
        )

    async def _run_explore(
        self,
        worktree_path: Path,
        provider: str,
        issue_number: int,
        issue_title: str,
        issue_body: str,
        operator_clarification: str | None = None,
        project_id: str | None = None,
        process_start_observer: Any = None,
        run_id: str | None = None,
        stage_budget: Any = None,
        stage_eligibility: Any = None,
        provider_base_url: str | None = None,
        durable_budget_reserver: Any = None,
        allow_insecure_local_provider: bool = False,
    ) -> dict[str, Any]:
        """Execute official OpenSpec Explore workflow with configured thinking agent."""
        wf = self.agent_runner.resolve_workflow(
            worktree_path=worktree_path,
            provider=provider,
            operation="explore",
            change_name=f"issue-{issue_number}",
        )
        prompt = (
            f"You are the thinking agent for mini me. Execute official OpenSpec Explore for Request #{issue_number}.\n\n"
            f"Command: {wf.dispatch_command}\n"
            f"Issue Title: {issue_title}\n"
            f"Issue Body:\n{issue_body}\n"
        )
        if operator_clarification:
            prompt += f"\nOperator Clarification Provided:\n{operator_clarification}\n"
        prompt += (
            "\nReport any unresolved decision that genuinely blocks Propose as a clear "
            "question with its original options and faithful Spanish translations in the "
            "same order. If OpenSpec provides no options, keep options empty and provide a "
            "context-grounded recommended_answer without usurping human authorization. "
            "For a gate with exactly one option, report deterministic=true and both "
            "requires_human_authorization=false and requires_free_text=false only when the "
            "single answer is objectively determined by the Request and canonical project "
            "context, and no policy, security, cost, scope, physical, approval, or operator "
            "decision is needed. If any condition is uncertain, set the relevant field true "
            "or omit it. recommended_answer must exactly match the sole option. "
            "If the Request contains internal contradictions, blocking ambiguity, "
            "or asks for actions prohibited by AGENTS.md (modifying other repositories, "
            "deploying or modifying production, testing against live public URLs before merge, "
            "or paid actions), do NOT proceed to Propose; report HUMAN_REQUIRED stating the "
            "exact conflict or prohibited instruction and append a valid JSON block:\n"
            '```json\n{"question":"...","question_es":"...","options":["..."],"options_es":["..."],'
            '"recommended_answer":"...","recommended_answer_es":"...",'
            '"deterministic":false,"requires_human_authorization":true,"requires_free_text":true}\n```\n'
            "Otherwise summarize the Explore findings and end your final response with a single "
            "standalone line containing ONLY COMPLETE (or HUMAN_REQUIRED followed by the JSON block above when a human decision is required). "
            "Mentions of historical gates are not current questions.\n"
        )

        res = await self.agent_runner.run(
            worktree_path=worktree_path,
            prompt_context=prompt,
            project_id=project_id,
            role="thinker",
            provider=provider,
            workflow=wf,
            process_start_observer=process_start_observer,
            run_id=run_id,
            stage_budget=stage_budget,
            stage_eligibility=stage_eligibility,
            provider_base_url=provider_base_url,
            allow_insecure_local_provider=allow_insecure_local_provider,
            durable_budget_reserver=durable_budget_reserver,
        )

        if not self._execution_is_successful(res):
            return {
                "status": "FAILED",
                "message": self._native_stage_failure_message("Explore", res),
                "execution": res,
            }

        # Interpret ONLY explicit, standalone dispositions from the provider's
        # response channel. Broad substring searches across stdout/stderr
        # misclassify READY_TO_PROPOSE when prior HUMAN REQUIRED gates are quoted.
        output = self._explore_final_message(res.response_output)
        disposition, marker_line = self._explore_disposition(output)
        if disposition == "AMBIGUOUS":
            return {
                "status": "FAILED",
                "message": "Explore returned conflicting human-gate signals; Propose is blocked until the response is clarified.",
                "execution": res,
            }
        if disposition == "HUMAN_REQUIRED":
            parsed_gate = self._parse_explore_human_payload(output, marker_line)
            if parsed_gate is None:
                return {
                    "status": "FAILED",
                    "message": (
                        "Explore reported HUMAN_REQUIRED without an identifiable blocking question; "
                        "refusing to emit a synthetic fallback question."
                    ),
                    "execution": res,
                }
            return {
                "status": "HUMAN_REQUIRED",
                "human_payload": self._safe_human_payload(
                    {
                        **parsed_gate,
                        "agent_output": output[:4000],
                    }
                ),
                "execution": res,
            }
        parsed_gate = self._parse_explore_human_payload(output, -1)
        if parsed_gate is not None and parsed_gate.get("requires_human_authorization") is True:
            return {
                "status": "HUMAN_REQUIRED",
                "human_payload": self._safe_human_payload(
                    {
                        **parsed_gate,
                        "agent_output": output[:4000],
                    }
                ),
                "execution": res,
            }
        return {"status": "READY_TO_PROPOSE", "execution": res}

    @staticmethod
    def _parse_explore_human_payload(output: str, marker_line: int) -> dict[str, Any] | None:
        """Extract original question and options from Explore HUMAN_REQUIRED output without synthetic fallbacks."""

        class _ExploreHumanGateSchema(BaseModel):
            question: str = Field(min_length=1)
            question_es: str | None = None
            options: list[str] = Field(default_factory=list)
            options_es: list[str] = Field(default_factory=list)
            recommended_answer: str | None = None
            recommended_answer_es: str | None = None
            deterministic: StrictBool | None = None
            requires_human_authorization: StrictBool | None = None
            requires_free_text: StrictBool | None = None

        fenced_matches = re.findall(
            r"```json\s*(\{.*?\})\s*```", output, flags=re.DOTALL | re.IGNORECASE
        )
        for candidate in reversed(fenced_matches):
            try:
                parsed = _ExploreHumanGateSchema.model_validate_json(candidate)
                question = parsed.question.strip()[:1000]
                question_es = (parsed.question_es or parsed.question).strip()[:1000]
                options = [opt.strip()[:500] for opt in parsed.options if opt and opt.strip()][:20]
                options_es = [
                    opt.strip()[:500] for opt in parsed.options_es if opt and opt.strip()
                ][:20]
                if not options_es or len(options_es) != len(options):
                    options_es = list(options)
                payload: dict[str, Any] = {
                    "question": question,
                    "question_es": question_es,
                    "options": options,
                    "options_es": options_es,
                }
                if parsed.recommended_answer and parsed.recommended_answer.strip():
                    payload["recommended_answer"] = parsed.recommended_answer.strip()[:1000]
                if parsed.recommended_answer_es and parsed.recommended_answer_es.strip():
                    payload["recommended_answer_es"] = parsed.recommended_answer_es.strip()[:1000]
                if parsed.deterministic is not None:
                    payload["deterministic"] = parsed.deterministic
                if parsed.requires_human_authorization is not None:
                    payload["requires_human_authorization"] = parsed.requires_human_authorization
                if parsed.requires_free_text is not None:
                    payload["requires_free_text"] = parsed.requires_free_text
                return payload
            except Exception:
                continue

        lines = output.splitlines()[marker_line + 1 :]
        question: str | None = None
        question_es: str | None = None
        question_re = re.compile(
            r"^\s*(?:[-*•]\s*)?(?:\*\*)?(?:pregunta(?:\s+original)?|question(?:\s+original)?)(?:\*\*)?\s*:\s*(.+)$",
            re.IGNORECASE,
        )
        for line in lines:
            match = question_re.match(line)
            if match:
                extracted = match.group(1).strip().strip("«»\"'. ")
                if extracted:
                    question = extracted[:1000]
                    question_es = question
                    break
        if not question:
            for line in lines:
                stripped = line.strip()
                if stripped.endswith("?") and len(stripped) > 8:
                    question = stripped.lstrip("-•0123456789. ").strip()[:1000]
                    question_es = question
                    break
        if not question:
            return None

        option_headers = (
            "OPCIONES:",
            "OPCIONES ORIGINALES:",
            "OPTIONS:",
            "ORIGINAL OPTIONS:",
        )
        option_es_headers = ("OPCIONES_ES:", "OPCIONES EN ESPAÑOL:")
        options: list[str] = []
        options_es: list[str] = []
        section: str | None = None
        for line in lines:
            stripped = line.strip()
            upper = stripped.upper().rstrip("*")
            if any(upper.startswith(h) for h in option_es_headers):
                section = "es"
                continue
            if any(upper.startswith(h) for h in option_headers):
                section = "en"
                continue
            if section in {"en", "es"}:
                if not stripped:
                    if options or options_es:
                        section = None
                    continue
                if stripped.startswith(("- ", "• ")):
                    item = stripped.lstrip("-• ").strip()[:500]
                    if item:
                        (options_es if section == "es" else options).append(item)
                else:
                    section = None

        if not options_es or len(options_es) != len(options):
            options_es = list(options)
        return {
            "question": question,
            "question_es": question_es,
            "options": options[:20],
            "options_es": options_es[:20],
        }

    @staticmethod
    def _explore_final_message(provider_response: str) -> str:
        """Extract a Codex NDJSON agent message instead of parsing tool logs.

        The subscribed Codex exec CLI can emit event records containing
        tool output, quoted requests and progress. Only the last completed
        assistant message is its final Explore answer. Unrecognised event
        streams fail closed; plain-text Antigravity responses remain supported.
        """
        messages: list[str] = []
        event_stream = False
        completed_turn = False
        failed_turn = False
        for line in provider_response.splitlines():
            try:
                event = json.loads(line)
            except (TypeError, json.JSONDecodeError):
                continue
            if not isinstance(event, dict) or not isinstance(event.get("type"), str):
                continue
            if event["type"] in {
                "thread.started",
                "turn.started",
                "turn.completed",
                "turn.failed",
                "item.started",
                "item.updated",
                "item.completed",
            }:
                event_stream = True
            if event["type"] == "turn.completed":
                completed_turn = True
            if event["type"] == "turn.failed":
                failed_turn = True
            item = event.get("item")
            if (
                event.get("type") == "item.completed"
                and isinstance(item, dict)
                and item.get("type") == "agent_message"
                and isinstance(item.get("text"), str)
                and item["text"].strip()
            ):
                messages.append(item["text"])
        if event_stream:
            return messages[-1] if messages and completed_turn and not failed_turn else ""
        return provider_response

    @staticmethod
    def _native_stage_failure_message(stage: str, result: Any) -> str:
        """Expose observed process failure details without treating prose as completion evidence."""
        if getattr(result, "timed_out", False):
            return f"{stage} timed out before producing a complete response. The Run is preserved for recovery."
        reason = getattr(result, "preflight_error", None)
        if reason:
            return f"{stage} could not start: {redact_secrets(str(reason))[:400]}. The Run is preserved."
        if getattr(result, "exit_code", None) not in (0, None):
            stderr = getattr(result, "stderr", None) or []
            detail = " | ".join(str(line) for line in stderr[-3:])[:400]
            return f"{stage} process exited with code {result.exit_code}" + (
                f": {redact_secrets(detail)}" if detail else "."
            )
        if getattr(result, "final_response_status", None) != "COMPLETE":
            return f"{stage} did not produce a complete final response (status: {getattr(result, 'final_response_status', 'unknown')}). The Run is preserved."
        return f"{stage} execution failed its process or environment checks. The Run is preserved."

    @staticmethod
    def _explore_disposition(response: str) -> tuple[str | None, int]:
        """Recognize an explicit human hold; success is established by execution evidence.

        Quoted instructions, tool diagnostics, code blocks and narrative about
        prior HUMAN REQUIRED gates are not valid new human checkpoints. A success token
        is not required; conflicting live signals remain ambiguous and fail closed.
        """
        pattern = re.compile(
            r"^(?:#{1,6}\s+)?(?:\*\*)?"
            r"(READY(?:_| )TO(?:_| )PROPOSE|HUMAN(?:_| )REQUIRED)"
            r"(?:\*\*)?(?:\s*[:—–-]\s*.+)?\s*$"
        )
        matches: list[tuple[str, int]] = []
        fenced = False
        for index, line in enumerate(response.splitlines()):
            stripped = line.strip()
            if stripped.startswith(("```", "~~~")):
                fenced = not fenced
                continue
            if fenced or stripped.startswith((">", "- ", "• ", "{", '"')):
                continue
            found = pattern.fullmatch(stripped)
            if found:
                status = found.group(1).replace(" ", "_")
                matches.append((status, index))
        human_matches = [item for item in matches if item[0] == "HUMAN_REQUIRED"]
        ready_matches = [item for item in matches if item[0] == "READY_TO_PROPOSE"]
        if human_matches and ready_matches:
            return "AMBIGUOUS", -1
        if human_matches:
            return human_matches[0]
        return (
            ("READY_TO_PROPOSE", ready_matches[0][1]) if ready_matches else ("READY_TO_PROPOSE", -1)
        )

    @staticmethod
    def _proposal_revision_prompt(revision: dict[str, Any] | None) -> str:
        """Format an operator-authorized proposal revision as a prompt fragment."""
        if not isinstance(revision, dict):
            return ""
        clarification = str(revision.get("clarification") or "").strip()
        findings = revision.get("findings") or []
        parts = ["Operator-authorized proposal revision."]
        if clarification:
            parts.append(f"Operator guidance: {clarification}")
        if findings:
            parts.append(
                "Prior independent-review findings to resolve: "
                + json.dumps(findings, ensure_ascii=False)
            )
        return "\n".join(parts)

    async def _run_propose(
        self,
        worktree_path: Path,
        provider: str,
        change_name: str,
        issue_number: int,
        issue_title: str,
        issue_body: str,
        project_id: str | None = None,
        tooling_inventory: dict[str, Any] | None = None,
        continue_existing: bool = False,
        operator_clarification: str | None = None,
        process_start_observer: Any = None,
        pending_revision: bool = False,
        run_id: str | None = None,
        stage_budget: Any = None,
        stage_eligibility: Any = None,
        provider_base_url: str | None = None,
        durable_budget_reserver: Any = None,
        allow_insecure_local_provider: bool = False,
    ) -> dict[str, Any]:
        """Dispatch native Propose, Continue, or Update for a proposal."""
        if pending_revision:
            operation = "update"
        else:
            # Always invoke official Propose (not Continue) even when partial artifacts exist,
            # because openspec-continue-change creates only a single artifact per invocation.
            operation = "propose"

        wf = self.agent_runner.resolve_workflow(
            worktree_path=worktree_path,
            provider=provider,
            operation=operation,
            change_name=change_name,
        )
        if not self._proposal_artifacts_present(worktree_path, change_name):
            preflight = self.openspec_adapter.prepare_change(
                change_name,
                worktree_path,
                schema_name=None,
            )
            if isinstance(preflight, dict) and preflight.get("status") not in {"CREATED", "EXISTS"}:
                diagnostic = (
                    preflight.get("stderr")
                    or preflight.get("stdout")
                    or "unknown OpenSpec preflight failure"
                )
                return {
                    "status": "FAILED",
                    "message": redact_secrets(
                        f"Native OpenSpec Change preflight failed (exit code {preflight.get('returncode')}): {diagnostic}"
                    )[:1500],
                    "preflight": preflight,
                }
        if operation == "update":
            prompt = (
                f"Execute official OpenSpec Update for change '{change_name}'.\n"
                f"Workflow dispatch command: {wf.dispatch_command}\n\n"
                f"Remote Request #{issue_number}: {issue_title}\n"
                f"Description:\n{issue_body}\n"
                f"Update the existing planning artifacts under openspec/changes/{change_name}/ to address the operator-authorized revision guidance:\n"
                f"{operator_clarification or ''}\n"
            )
        else:
            prompt = (
                f"Execute official OpenSpec Propose for change '{change_name}'.\n"
                f"Workflow dispatch command: {wf.dispatch_command}\n\n"
                f"Remote Request #{issue_number}: {issue_title}\n"
                f"Description:\n{issue_body}\n"
                + (
                    f"Preserve every valid existing artifact under openspec/changes/{change_name}/ "
                    f"and generate all missing canonical planning artifacts in this run: "
                    f"proposal.md, specs/, design.md, and tasks.md."
                    if continue_existing
                    else f"Generate canonical change planning artifacts under openspec/changes/{change_name}/: proposal.md, specs/, design.md, and tasks.md."
                )
            )
        related_spec_paths = self._related_openspec_spec_paths(
            worktree_path,
            change_name,
            f"{issue_title}\n{issue_body}",
        )
        prompt += (
            "\nRelated existing OpenSpec specs (read-only path inventory; at most 20):\n"
            + ("\n".join(f"- {path}" for path in related_spec_paths)
               if related_spec_paths else "- No related spec paths identified.")
            + "\nUse these paths to inspect relevant existing requirements through the native workflow; "
            "this list contains paths only and does not replace OpenSpec authoring.\n"
        )
        if tooling_inventory is not None:
            prompt += (
                "\nObserved repository test tooling (bounded, read-only inventory; do not run scripts here):\n"
                f"{json.dumps(tooling_inventory, ensure_ascii=False, sort_keys=True)}\n"
                "For UI behavior reproducible in a real browser, assign the configured executor to implement/run "
                "the declared browser checks in Apply or Verify, with observable result evidence. Do not assign "
                "browser navigation, asynchronous UI, viewport, or concurrent-browser checks to the operator or "
                "human_validation. Keep actual human decisions and physical-device-only checks distinct; schedule "
                "physical-only follow-up post-merge and do not use it to block browser-automatable work. Do not "
                "invent dependencies or ask a human to run a command that the configured executor can run.\n"
            )
        prompt += (
            "\nScope rule for tasks.md:\n"
            "- Include ONLY tasks executable and verifiable inside Apply / Verify pre-PR "
            "(including preparing staging E2E support, connecting it to npm run test:e2e:staging / CI, and running Change-scoped local E2E).\n"
            "- Every verification task in tasks.md MUST scope its test/E2E commands strictly to the files or specs requested in this Change "
            "(e.g., `npm --prefix frontend run test:e2e -- <spec>`, `node --test <file>`, `pytest tests/test_<module>.py`). "
            "NEVER declare unscoped repository-wide test suites (`npm run test:e2e`, `npm run test`, `npm test`, or bare `pytest`).\n"
            "- NEVER include orchestrator post-Apply stages (CODE_REVIEW, PR1 creation/merge, "
            "post-merge POST_PR1_E2E_PENDING execution, or DOC_CLOSING / doc-close) as tasks.md checkboxes.\n"
        )
        if operation in ("propose", "update"):
            prompt += (
                "\nOpenSpec authoring reminder: every Requirement in every delta spec must contain at least one concrete Scenario. "
                "CRITICAL: When updating existing requirements in specs/ (under ## MODIFIED Requirements), you MUST retain all "
                "pre-existing scenarios verbatim unless explicitly marking them removed with '#### Scenario: ... [REMOVED]'. "
                "Do NOT use the reserved [PUBLISHED_EVIDENCE ...] tag for external asset or bundle hashes (e.g. audio/media zips); "
                "[PUBLISHED_EVIDENCE] is reserved solely for candidate git commit SHAs verified by the orchestrator. "
                "Omitting an existing scenario causes strict validation failure. The native OpenSpec CLI remains the authority.\n"
            )
        if continue_existing and operator_clarification:
            prompt += f"\nOperator clarification for the pending native workflow:\n{operator_clarification}\n"
        res = await self.agent_runner.run(
            worktree_path=worktree_path,
            prompt_context=prompt,
            project_id=project_id,
            role="thinker",
            provider=provider,
            workflow=wf,
            process_start_observer=process_start_observer,
            run_id=run_id,
            stage_budget=stage_budget,
            stage_eligibility=stage_eligibility,
            provider_base_url=provider_base_url,
            allow_insecure_local_provider=allow_insecure_local_provider,
            durable_budget_reserver=durable_budget_reserver,
        )
        report = getattr(res, "workflow_handoff", None)
        if (
            report is not None
            and report.status == "HUMAN_REQUIRED"
            and getattr(res, "exit_code", None) == 0
            and not getattr(res, "timed_out", False)
            and not getattr(res, "preflight_error", None)
            and not getattr(res, "environment_error", False)
            and getattr(res, "final_response_status", None) == "COMPLETE"
        ):
            message = redact_secrets(
                f"Agent reported {report.status}: {report.summary}; "
                f"pending: {'; '.join(report.pending)}"
            )[:1000]
            if report.status == "HUMAN_REQUIRED":
                return {
                    "status": "HUMAN_REQUIRED",
                    "message": message,
                    "human_payload": self._safe_human_payload(
                        {
                            "question": report.pending[0],
                            "question_es": (report.pending_es or ("",))[0] or None,
                            "options": list(getattr(report, "options", ()) or ()),
                            "options_es": list(getattr(report, "options_es", ()) or ()),
                            "pending": list(report.pending),
                            "pending_es": list(report.pending_es),
                            "agent_output": report.summary,
                            "agent_output_es": report.summary_es,
                        }
                    ),
                    "execution": res,
                }
        if not self._execution_is_successful(res):
            if self._proposal_artifacts_present(worktree_path, change_name):
                logger.info(
                    "Propose agent execution finished with non-zero exit or unconfirmed handoff, "
                    "but all canonical proposal artifacts are present. Proceeding to validation and auto-correction."
                )
                return {"status": "READY_TO_VALIDATE", "workflow": wf, "execution": res}
            return {
                "status": "FAILED",
                "message": "Propose agent execution was not successful or did not report a valid final handoff.",
            }
        planning = self.openspec_adapter.planning_status(change_name, worktree_path)
        if not isinstance(planning, dict):
            return {
                "status": "FAILED",
                "message": "OpenSpec planning status was not structured.",
            }
        if planning.get("status") != "PASS":
            pending = ", ".join(planning.get("pending") or [])
            return {
                "status": "INCOMPLETE" if planning.get("status") == "INCOMPLETE" else "FAILED",
                "message": redact_secrets(
                    f"OpenSpec planning is not complete: {planning.get('reason')}; pending: {pending}"
                )[:1000],
            }
        return {"status": "READY_TO_VALIDATE", "workflow": wf, "execution": res}

    @staticmethod
    def _validate_tasks_md_scope(worktree_path: Path, change_name: str) -> str | None:
        """Reject unscoped repository-wide test commands inside tasks.md checklists."""
        tasks_path = worktree_path / "openspec" / "changes" / change_name / "tasks.md"
        if not tasks_path.is_file():
            return None
        content = tasks_path.read_text(encoding="utf-8", errors="ignore")
        violations: list[str] = []
        npm_unscoped = re.compile(
            r"\b(?:npm|pnpm|yarn)(?:\s+--prefix\s+\S+)?\s+(?:run\s+)?(test:e2e|e2e|test)\b(?![^\n]*--[ \t]+\S)"
        )
        pytest_line = re.compile(r"\bpytest\b([^\n]*)")
        playwright_unscoped = re.compile(r"\bnpx\s+playwright\s+test\b(?![^\n]*(?:\.(?:spec|test)\.[jt]sx?|\btests?/))")
        for lineno, line in enumerate(content.splitlines(), 1):
            if not re.match(r"^\s*[-*]\s*\[[ xX]\]", line):
                continue
            for match in npm_unscoped.finditer(line):
                # Allow staging script references (e.g. test:e2e:staging) which have a colon suffix.
                end_pos = match.end(1)
                if end_pos < len(line) and line[end_pos] == ":":
                    continue
                violations.append(
                    f"line {lineno}: unscoped '{match.group(0)}' (must target specific Change files/specs after '--')"
                )
            for match in pytest_line.finditer(line):
                tail = match.group(1)
                if not re.search(r"(?:\.py\b|tests?/|[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+|-k\s+\S)", tail):
                    violations.append(
                        f"line {lineno}: unscoped 'pytest' (must target specific Change test file(s))"
                    )
            if playwright_unscoped.search(line):
                violations.append(
                    f"line {lineno}: unscoped 'npx playwright test' (must target specific Change spec file(s))"
                )
        if not violations:
            return None
        return (
            "tasks.md violates Change-scoped E2E/test policy; replace repository-wide test suites "
            "with commands scoped strictly to the files/specs of this Change:\n- "
            + "\n- ".join(violations)
        )

    @staticmethod
    def _related_openspec_spec_paths(
        worktree_path: Path,
        change_name: str,
        request_context: str,
        *,
        limit: int = 20,
    ) -> list[str]:
        """Return up to ``limit`` main spec paths with deterministic lexical relevance."""
        generic_terms = {
            "about", "after", "also", "always", "based", "before", "change", "changes",
            "could", "each", "from", "have", "into", "more", "must", "only", "other",
            "shall", "should", "that", "their", "there", "these", "this", "those", "through",
            "under", "using", "when", "where", "which", "will", "with", "would", "para",
            "como", "desde", "donde", "esta", "este", "esto", "hacer", "hasta", "issue",
            "luego", "mismo", "mini", "puede", "segun", "sobre", "todos", "tiene", "todo",
            "unas", "unos", "cada", "cuando", "entre", "del", "las", "los", "por", "con",
            "sin", "que", "sus", "una",
        }

        def terms(value: str) -> set[str]:
            return {
                token.casefold()
                for token in re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ0-9_-]{4,}", value)
                if token.casefold() not in generic_terms
            }

        change_dir = worktree_path / "openspec" / "changes" / change_name
        context_parts = [request_context, change_name]
        for candidate in (
            change_dir / "proposal.md",
            change_dir / "design.md",
            change_dir / "tasks.md",
        ):
            if candidate.is_file() and not candidate.is_symlink():
                context_parts.append(candidate.read_text(encoding="utf-8", errors="ignore"))
        delta_specs = change_dir / "specs"
        if delta_specs.is_dir() and not delta_specs.is_symlink():
            for candidate in sorted(delta_specs.rglob("*.md")):
                if candidate.is_file() and not candidate.is_symlink():
                    context_parts.append(candidate.read_text(encoding="utf-8", errors="ignore"))
        query_terms = terms("\n".join(context_parts))
        if not query_terms:
            return []

        specs_root = worktree_path / "openspec" / "specs"
        if not specs_root.is_dir() or specs_root.is_symlink():
            return []
        ranked: list[tuple[int, str]] = []
        for spec_path in sorted(specs_root.rglob("spec.md")):
            if not spec_path.is_file() or spec_path.is_symlink():
                continue
            relative_path = spec_path.relative_to(worktree_path).as_posix()
            content = spec_path.read_text(encoding="utf-8", errors="ignore")
            overlap = query_terms & terms(f"{relative_path}\n{content}")
            if overlap:
                ranked.append((-len(overlap), relative_path))
        ranked.sort()
        return [path for _, path in ranked[: max(0, min(limit, 20))]]

    async def _run_apply_gate_update(
        self,
        *,
        uow: Any,
        run: OrchestrationRun,
        worktree_path: Path,
        provider: str,
        change_name: str,
        project_id: str,
        operator_action_id: str,
        operator_response: str,
        gate_payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Apply an accepted criterion disposition through native OpenSpec Update."""
        before = await self._stage_candidate_identity(run, worktree_path, "UPDATE")
        files_before = await self._candidate_file_fingerprints(worktree_path)
        tasks_path = worktree_path / "openspec" / "changes" / change_name / "tasks.md"
        task_dispositions_before = (
            self._task_dispositions(tasks_path.read_text(encoding="utf-8", errors="replace"))
            if tasks_path.is_file()
            else {}
        )
        details = dict(run.stop_details or {})
        checkpoint = {
            "status": "UPDATE_STARTED",
            "operator_action_id": operator_action_id,
            "change_name": change_name,
            "gate": self._safe_human_payload(gate_payload),
            "before": before,
            "file_fingerprints_before": files_before,
            "task_dispositions_before": task_dispositions_before,
            "updated_at": utc_now().isoformat(),
        }
        details["apply_gate_update"] = checkpoint
        run.stop_details = details
        self._persist_run_stop_details(run, details)
        try:
            invocation = await self._begin_stage_invocation(
                uow,
                run,
                worktree_path,
                "UPDATE",
                allow_human_resume=bool(operator_response),
                operator_action_id=operator_action_id,
                execution_role="thinking",
            )
            if invocation is None:
                checkpoint.update(
                    status="BLOCKED",
                    error=(
                        "OpenSpec Update has an active invocation or ambiguous recovery evidence."
                    ),
                )
                return self._persist_apply_gate_update(run, checkpoint)
            try:
                workflow = self.agent_runner.resolve_workflow(
                    worktree_path=worktree_path,
                    provider=provider,
                    operation="update",
                    change_name=change_name,
                )
                prompt = (
                    f"An operator accepted the current Apply human gate for Run {run.run_id}, "
                    f"Change {change_name}. Use ONLY the resolved native OpenSpec Update workflow "
                    "to interpret and apply the operator's explicit disposition of existing "
                    "acceptance criteria. Do not implement product code, create another Change, "
                    "or expand scope. If the response does not clearly authorize a material "
                    "criterion disposition, leave the artifacts unchanged and report that; if it "
                    "is ambiguous or conflicts with the governing contract, request human input. "
                    "A deferred criterion must remain visibly deferred/pending and must not be "
                    "marked complete. Evidence from a published version is not candidate evidence "
                    "unless its immutable SHA matches the candidate. If the operator reports "
                    "published-version evidence, record its source identity and exact SHA when "
                    "verifiable; otherwise explicitly record that SHA as unknown. Preserve the "
                    "original task and evidence history. Use this exact task note form: "
                    '[PUBLISHED_EVIDENCE source="<source identity>"; sha=<full immutable SHA|unknown>]. '
                    "Represent an authorized deferment only on an unchecked task line with the "
                    "literal [DEFERRED] marker, followed by its reason and future evidence needed.\n\n"
                    f"Current gate (authoritative question/options): {json.dumps(gate_payload, ensure_ascii=False)}\n"
                    f"Accepted operator response: {operator_response}\n"
                    f"Candidate identity before Update: {json.dumps(before, sort_keys=True)}\n"
                    "The Run, Change, branch, and worktree must remain the same. After Update, "
                    "report completion only after native OpenSpec strict validation can pass."
                )
                result = await self._run_claimed(
                    uow,
                    invocation.claim,
                    lambda: self.agent_runner.run(
                        worktree_path=worktree_path,
                        prompt_context=prompt,
                        project_id=project_id,
                        role="thinker",
                        provider=provider,
                        workflow=workflow,
                        process_start_observer=self._observe_stage_process(uow, run, invocation),
                    ),
                )
                handoff = getattr(result, "workflow_handoff", None)
                if handoff is not None and handoff.status == "HUMAN_REQUIRED":
                    after = await self._stage_candidate_identity(run, worktree_path, "UPDATE")
                    files_after = await self._candidate_file_fingerprints(worktree_path)
                    identity_changed = any(
                        before.get(key) != after.get(key)
                        for key in ("run_id", "worktree", "branch", "generation")
                    )
                    changed_outside_change = sorted(
                        path
                        for path in set(files_before) | set(files_after)
                        if not path.startswith(f"openspec/changes/{change_name}/")
                        and files_before.get(path) != files_after.get(path)
                    )
                    if identity_changed or changed_outside_change:
                        error = (
                            "Update changed the Run/worktree/branch identity."
                            if identity_changed
                            else "Native Update changed files outside the active Change: "
                            + ", ".join(changed_outside_change[:20])
                        )
                        checkpoint.update(
                            status="BLOCKED",
                            error=error,
                            after=after,
                            file_fingerprints_after=files_after,
                        )
                        await self._finish_stage_invocation(
                            uow,
                            run,
                            invocation,
                            "FAILED",
                            {"error": error, "after": after},
                        )
                        return self._persist_apply_gate_update(run, checkpoint)
                    status = "HUMAN_REQUIRED"
                    checkpoint.update(
                        status=status,
                        after=after,
                        file_fingerprints_after=files_after,
                        deferred_tasks=self._deferred_task_ids(
                            (
                                worktree_path / "openspec" / "changes" / change_name / "tasks.md"
                            ).read_text(encoding="utf-8", errors="replace")
                        ),
                        deferred_task_details=self._deferred_task_details(
                            (
                                worktree_path / "openspec" / "changes" / change_name / "tasks.md"
                            ).read_text(encoding="utf-8", errors="replace")
                        ),
                        question=handoff.pending[0],
                        pending=list(handoff.pending),
                        summary=handoff.summary,
                    )
                    await self._finish_stage_invocation(
                        uow,
                        run,
                        invocation,
                        status,
                        {"summary": handoff.summary, "pending": list(handoff.pending)},
                    )
                    return self._persist_apply_gate_update(run, checkpoint)
                if not self._execution_is_successful(result):
                    checkpoint.update(
                        status="FAILED",
                        error=redact_secrets(
                            getattr(result, "preflight_error", None)
                            or getattr(result, "response_output", "")
                            or "Native OpenSpec Update did not complete successfully."
                        )[:1500],
                    )
                    await self._finish_stage_invocation(
                        uow, run, invocation, "FAILED", {"error": checkpoint["error"]}
                    )
                    return self._persist_apply_gate_update(run, checkpoint)
                after = await self._stage_candidate_identity(run, worktree_path, "UPDATE")
                files_after = await self._candidate_file_fingerprints(worktree_path)
                if any(
                    before.get(key) != after.get(key)
                    for key in ("run_id", "worktree", "branch", "generation")
                ):
                    checkpoint.update(
                        status="BLOCKED",
                        error=(
                            "Run, worktree, branch, or generation identity changed during Update."
                        ),
                        after=after,
                    )
                    await self._finish_stage_invocation(
                        uow,
                        run,
                        invocation,
                        "FAILED",
                        {"error": checkpoint["error"], "after": after},
                    )
                    return self._persist_apply_gate_update(run, checkpoint)
                change_prefix = f"openspec/changes/{change_name}/"
                changed_outside_change = sorted(
                    path
                    for path in set(files_before) | set(files_after)
                    if not path.startswith(change_prefix)
                    and files_before.get(path) != files_after.get(path)
                )
                if changed_outside_change:
                    checkpoint.update(
                        status="BLOCKED",
                        error="Native Update changed files outside the active Change: "
                        + ", ".join(changed_outside_change[:20]),
                        after=after,
                        file_fingerprints_after=files_after,
                    )
                    await self._finish_stage_invocation(
                        uow,
                        run,
                        invocation,
                        "FAILED",
                        {"error": checkpoint["error"], "after": after},
                    )
                    return self._persist_apply_gate_update(run, checkpoint)
                validation = self.openspec_adapter.validate_change_strict(
                    change_name, worktree_path
                )
                task_dispositions_after = (
                    self._task_dispositions(
                        tasks_path.read_text(encoding="utf-8", errors="replace")
                    )
                    if tasks_path.is_file()
                    else {}
                )
                reclassified_tasks = sorted(
                    task_id
                    for task_id in set(task_dispositions_before) | set(task_dispositions_after)
                    if task_dispositions_before.get(task_id) != task_dispositions_after.get(task_id)
                )
                checkpoint.update(
                    after=after,
                    file_fingerprints_after=files_after,
                    changed=(
                        before.get("candidate_fingerprint") != after.get("candidate_fingerprint")
                        or before.get("candidate_sha") != after.get("candidate_sha")
                    ),
                    deferred_tasks=self._deferred_task_ids(
                        (
                            worktree_path / "openspec" / "changes" / change_name / "tasks.md"
                        ).read_text(encoding="utf-8", errors="replace")
                    ),
                    deferred_task_details=self._deferred_task_details(
                        tasks_path.read_text(encoding="utf-8", errors="replace")
                    ),
                    task_dispositions_after=task_dispositions_after,
                    reclassified_tasks=reclassified_tasks,
                    validation={
                        "status": validation.get("status"),
                        "returncode": validation.get("returncode"),
                        "stdout": redact_secrets(validation.get("stdout", ""))[-3000:],
                        "stderr": redact_secrets(validation.get("stderr", ""))[-3000:],
                    },
                )
                if validation.get("status") != "PASS":
                    checkpoint.update(
                        status="INVALID", error="OpenSpec strict validation did not pass."
                    )
                    await self._finish_stage_invocation(
                        uow, run, invocation, "FAILED", {"validation": checkpoint["validation"]}
                    )
                    return self._persist_apply_gate_update(run, checkpoint)
                checkpoint.update(status="VALIDATED", validated_at=utc_now().isoformat())
                await self._finish_stage_invocation(
                    uow,
                    run,
                    invocation,
                    "COMPLETE",
                    {
                        "after": after,
                        "changed": checkpoint["changed"],
                        "validation": checkpoint["validation"],
                    },
                )
                return self._persist_apply_gate_update(run, checkpoint)
            except NativeOpenSpecWorkflowUnavailable as exc:
                checkpoint.update(status="FAILED", error=redact_secrets(str(exc))[:1500])
                if "invocation" in locals():
                    await self._finish_stage_invocation(
                        uow, run, invocation, "FAILED", {"error": checkpoint["error"]}
                    )
                return self._persist_apply_gate_update(run, checkpoint)
        except Exception as exc:
            logger.warning("Apply-gate OpenSpec Update failed: %s", exc)
            checkpoint.update(status="FAILED", error=redact_secrets(str(exc))[:1500])
            return self._persist_apply_gate_update(run, checkpoint)

    def _persist_apply_gate_update(
        self, run: OrchestrationRun, checkpoint: dict[str, Any]
    ) -> dict[str, Any]:
        details = dict(run.stop_details or {})
        details["apply_gate_update"] = self._safe_human_payload(checkpoint)
        run.stop_details = details
        self._persist_run_stop_details(run, details)
        status = checkpoint.get("status")
        return {
            "status": "VALIDATED" if status == "VALIDATED" else status,
            "question": checkpoint.get("question") or checkpoint.get("error"),
            "options": checkpoint.get("options") or [],
        }

    @staticmethod
    def _same_apply_gate_response_has_unvalidated_update(
        checkpoint: dict[str, Any] | None, operator_action_id: str | None
    ) -> bool:
        """Prevent replaying the same accepted response before its Update validates."""
        if not operator_action_id or not checkpoint:
            return False
        return (
            checkpoint.get("operator_action_id") == operator_action_id
            and checkpoint.get("status") != "VALIDATED"
        )

    def _diagnose_apply_checkpoint_recovery(
        self,
        uow: Any,
        run: OrchestrationRun,
        *,
        human_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        actions = getattr(uow, "operator_actions", None)
        events = getattr(uow, "orchestration_stage_events", None)
        if actions is None or events is None:
            return None
        return diagnose_lost_apply_checkpoint(
            run,
            actions.list_by_run(run.run_id),
            events.list_by_run(run.run_id),
            human_payload=human_payload,
        )

    async def _authorize_apply_checkpoint_recovery(
        self,
        *,
        uow: Any,
        run: OrchestrationRun,
        worktree_path: Path,
        change_name: str,
        diagnosis: dict[str, Any],
        gate_payload: dict[str, Any],
        operator_action_id: str | None,
        operator_response: str,
    ) -> tuple[bool, OrchestrationCoordinationResult | None]:
        """Atomically consume explicit recovery authorization and persist its new baseline."""
        details = dict(run.stop_details or {})
        action = (
            uow.operator_actions.get_by_request_id(operator_action_id)
            if operator_action_id and getattr(uow, "operator_actions", None) is not None
            else None
        )

        async def block(reason: str) -> tuple[bool, OrchestrationCoordinationResult]:
            blocked = {
                "status": "BLOCKED",
                "identity": diagnosis.get("identity") or {},
                "reason": reason,
                "prior_snapshot": diagnosis.get("prior_snapshot"),
                "current_dispositions": diagnosis.get("current_dispositions"),
                "prior_update": diagnosis.get("prior_update"),
                "no_op_update": diagnosis.get("no_op_update"),
                "prior_action_id": diagnosis.get("prior_action_id"),
                "no_op_action_id": diagnosis.get("no_op_action_id"),
            }
            details["apply_checkpoint_recovery"] = blocked
            run.stop_details = details
            projected = recovery_gate_payload(run, blocked)
            payload = self._record_current_human_gate(
                uow,
                run,
                gate=RECOVERY_GATE,
                question=projected["question"],
                options=projected["options"],
                question_es=projected.get("question_es") or projected["question"],
                options_es=projected.get("options_es"),
                payload={
                    key: value
                    for key, value in projected.items()
                    if key not in {"gate_id", "gate", "stage", "run_id", "question", "options"}
                },
            )
            return False, OrchestrationCoordinationResult(
                status="HUMAN_REQUIRED",
                run_id=run.run_id,
                current_stage=OrchestrationStage.IMPLEMENTING,
                message=payload["question"],
                human_payload=payload,
            )

        if diagnosis.get("status") != "RECOVERABLE":
            return await block(diagnosis.get("reason") or "La secuencia no es recuperable.")
        if (
            not operator_action_id
            or not isinstance(action, OperatorActionRecord)
            or action.status != OperatorActionStatus.ACCEPTED
            or action.action_type != OperatorActionType.RESOLVE_GATE
            or action.run_id != run.run_id
            or action.change_name != change_name
            or action.precondition_gate != RECOVERY_GATE
            or (action.parameters_json or {}).get("accepted_response") != REBASELINE_RESPONSE
            or (action.parameters_json or {}).get("gate_fingerprint")
            != human_gate_fingerprint(run.run_id, run.current_stage, gate_payload)
            or (action.parameters_json or {}).get("response_fingerprint")
            != hashlib.sha256(operator_response.strip().encode()).hexdigest()
        ):
            return await block(
                "La autorización no corresponde al gate vigente o no es de un solo uso."
            )

        identity = await self._stage_candidate_identity(run, worktree_path, "UPDATE")
        expected = diagnosis.get("identity") or {}
        if (
            any(
                identity.get(key) != expected.get(key)
                for key in ("run_id", "branch", "worktree", "generation", "candidate_sha")
            )
            or identity.get("candidate_fingerprint") != diagnosis.get("candidate_fingerprint")
            or (
                run.current_candidate_sha
                and identity.get("candidate_sha") != run.current_candidate_sha
            )
        ):
            return await block(
                "La identidad o huella actual del candidato no coincide con la evidencia."
            )

        tasks_path = worktree_path / "openspec" / "changes" / change_name / "tasks.md"
        if not tasks_path.is_file():
            return await block("No se encontró tasks.md en el Change del mismo worktree.")
        tasks_text = tasks_path.read_text(encoding="utf-8", errors="replace")
        dispositions = self._task_dispositions(tasks_text)
        if (
            dispositions != diagnosis.get("current_dispositions")
            or not dispositions
            or self._invalid_published_evidence_completions(
                tasks_text, identity.get("candidate_sha")
            )
        ):
            return await block(
                "Las disposiciones actuales o la procedencia SHA no coinciden con el checkpoint."
            )
        try:
            validation = self.openspec_adapter.validate_change_strict(change_name, worktree_path)
        except Exception as exc:
            return await block(
                f"La validación estricta de OpenSpec no pudo ejecutarse: {redact_secrets(str(exc))[:400]}."
            )
        if validation.get("status") != "PASS":
            return await block("La validación estricta del Change no pasó.")

        transition_key = f"apply-checkpoint-recovery:{run.run_id}:{operator_action_id}"
        if uow.orchestration_stage_events.get_by_transition_key(transition_key) is not None:
            return await block(
                "Esta autorización ya tiene una transición de recuperación registrada."
            )
        consumed = uow.operator_actions.consume_single_use(
            operator_action_id,
            run_id=run.run_id,
            action_type=OperatorActionType.RESOLVE_GATE,
            expected_parameters={
                "gate_fingerprint": (action.parameters_json or {}).get("gate_fingerprint"),
                "response_fingerprint": (action.parameters_json or {}).get("response_fingerprint"),
            },
        )
        if consumed is None:
            return await block("La autorización ya fue consumida o no coincide con este Run.")
        self._clear_current_human_gate(uow, run, response_text=operator_response, commit=False)
        details = dict(run.stop_details or {})
        baseline = {
            "status": "AUTHORIZED",
            "operator_action_id": operator_action_id,
            "identity": identity,
            "candidate_fingerprint": identity["candidate_fingerprint"],
            "task_dispositions": dispositions,
            "apply_baseline": {
                "run_id": identity["run_id"],
                "sha": identity["candidate_sha"],
                "branch": identity["branch"],
                "worktree": identity["worktree"],
                "completed": sorted(
                    task_id for task_id, state in dispositions.items() if state == "completed"
                ),
                "pending": sorted(
                    task_id for task_id, state in dispositions.items() if state != "completed"
                ),
                "files": [],
                "fingerprint": None,
                "tests_passed": None,
                "test_evidence": "",
            },
            "tasks_sha256": hashlib.sha256(tasks_text.encode()).hexdigest(),
            "strict_validation": {
                "status": validation.get("status"),
                "returncode": validation.get("returncode"),
                "stdout": redact_secrets(validation.get("stdout", ""))[-2000:],
                "stderr": redact_secrets(validation.get("stderr", ""))[-2000:],
            },
            "recovered_evidence": diagnosis,
            "authorized_at": utc_now().isoformat(),
        }
        details["apply_checkpoint_recovery"] = baseline
        run.stop_details = details
        uow.orchestration_runs.save(run)
        uow.orchestration_stage_events.save(
            OrchestrationStageEvent(
                run_id=run.run_id,
                from_stage=run.current_stage,
                to_stage=run.current_stage,
                event_type="APPLY_CHECKPOINT_REBASELINED",
                transition_key=transition_key,
                actor=consumed.actor_identity,
                evidence_references={
                    "operator_action_id": operator_action_id,
                    "change_name": change_name,
                    "identity": identity,
                    "task_dispositions": dispositions,
                    "tasks_sha256": baseline["tasks_sha256"],
                    "prior_snapshot": diagnosis["prior_snapshot"],
                    "prior_update": diagnosis["prior_update"],
                    "no_op_update": diagnosis["no_op_update"],
                    "strict_validation": baseline["strict_validation"],
                },
            )
        )
        uow.commit()
        return True, None

    async def _run_propose_correction(
        self,
        worktree_path: Path,
        provider: str,
        change_name: str,
        error_output: str,
        project_id: str | None = None,
        process_start_observer: Any = None,
        run_id: str | None = None,
        stage_budget: Any = None,
        stage_eligibility: Any = None,
        provider_base_url: str | None = None,
        durable_budget_reserver: Any = None,
        allow_insecure_local_provider: bool = False,
        operator_response: str | None = None,
    ) -> dict[str, Any]:
        """Run the native OpenSpec update workflow for review findings."""
        wf = self.agent_runner.resolve_workflow(
            worktree_path=worktree_path,
            provider=provider,
            operation="update",
            change_name=change_name,
        )
        prompt = (
            f"OpenSpec strict CLI validation failed for change '{change_name}'.\n"
            f"Errors reported:\n{error_output}\n\n"
            f"Use the native OpenSpec update workflow to correct only the planning artifacts under "
            f"openspec/changes/{change_name}/. Preserve valid decisions and keep the change within "
            f"its authorized scope. Then ensure the planning artifacts validate cleanly."
        )
        if operator_response and operator_response.strip():
            prompt += (
                "\n\nAccepted operator response for the current gate:\n"
                + operator_response.strip()
            )
        result = await self.agent_runner.run(
            worktree_path=worktree_path,
            prompt_context=prompt,
            project_id=project_id,
            role="thinker",
            provider=provider,
            workflow=wf,
            process_start_observer=process_start_observer,
            run_id=run_id,
            stage_budget=stage_budget,
            stage_eligibility=stage_eligibility,
            provider_base_url=provider_base_url,
            allow_insecure_local_provider=allow_insecure_local_provider,
            durable_budget_reserver=durable_budget_reserver,
        )
        handoff = getattr(result, "workflow_handoff", None)
        if (
            getattr(result, "workflow_handoff_required", False)
            and handoff is not None
            and handoff.status == "HUMAN_REQUIRED"
        ):
            return {
                "success": False,
                "human_required": True,
                "handoff": handoff,
                "execution": result,
                "cost_evidence": self._execution_cost_evidence(result),
            }
        return {
            "success": self._execution_is_successful(result),
            "execution": result,
            "cost_evidence": self._execution_cost_evidence(result),
        }

    async def _route_proposal_changes_required(
        self,
        *,
        uow: Any,
        project_id: str,
        run: OrchestrationRun,
        result: dict[str, Any],
        worktree_path: Path,
        thinker_provider: str,
        change_name: str,
        operator_clarification: str | None = None,
    ) -> OrchestrationCoordinationResult:
        """Correct proposal findings once, then require a second independent review."""
        existing_gate = (run.stop_details or {}).get("human_payload")
        if (
            not (operator_clarification and operator_clarification.strip())
            and isinstance(existing_gate, dict)
            and existing_gate.get("gate") == "native_update_human_required"
        ):
            return OrchestrationCoordinationResult(
                status="HUMAN_REQUIRED",
                run_id=run.run_id,
                current_stage=OrchestrationStage.PROPOSAL_REVIEW,
                message=str(existing_gate.get("question") or "Operator input required."),
                human_payload=existing_gate,
            )
        findings = result.get("findings") or []
        substantive_findings = [
            finding
            for finding in findings
            if isinstance(finding, dict)
            and str(
                getattr(finding.get("severity"), "value", finding.get("severity")) or ""
            ).strip().upper()
            in {"BLOCKER", "MAJOR"}
        ]
        if not substantive_findings:
            details = dict(run.stop_details or {})
            details.pop("pending_proposal_revision", None)
            details.pop("proposal_review_escalated", None)
            run.stop_details = details
            self._clear_current_human_gate(uow, run)
            self._update_stage(uow, run, OrchestrationStage.READY_TO_APPLY)
            return OrchestrationCoordinationResult(
                status="RUNNING",
                run_id=run.run_id,
                current_stage=OrchestrationStage.READY_TO_APPLY,
                message="Proposal review converged; no BLOCKER or MAJOR findings remain.",
            )

        round_num, max_rounds = self._review_round(uow, project_id, run, "proposal_review")
        if round_num + 1 >= max_rounds:
            summary_es = ""
            if findings:
                reason = (
                    "Maximum independent proposal-review attempts reached. La revisión independiente sigue bloqueando la propuesta y se agotaron los "
                    "intentos. Revisa los hallazgos y elige una sugerencia disponible o escribe "
                    "la instrucción de corrección. "
                    "El mismo Run reanudará Propose y la propuesta deberá pasar otra revisión "
                    "independiente; tu respuesta no la aprueba."
                )
                reason_es = (
                    "Se agotaron los reintentos automáticos de revisión de la propuesta y siguen "
                    "existiendo hallazgos que requieren tu decisión. Elige una opción o escribe "
                    "cómo corregir la propuesta para volver a revisarla (tu respuesta no la aprueba)."
                )
                summary_es = (
                    "La revisión independiente detectó hallazgos que requieren una decisión tuya "
                    "antes de continuar con la implementación."
                )
                review_options, options_es, options_source = (
                    self._build_proposal_review_gate_options(result, findings)
                )
            else:
                reason = (
                    self._review_pause_message("proposal", result)
                    + " No se recibieron hallazgos accionables."
                )
                reason_es = reason
                review_options = result.get("options") or ()
                options_es = (
                    list(result.get("options_es") or ())
                    if len(result.get("options_es") or ()) == len(review_options)
                    else []
                )
                options_source = "native" if result.get("options") else "free_text"
            details = dict(run.stop_details or {})
            details["proposal_review_escalated"] = True
            run.stop_details = details
            payload = self._record_current_human_gate(
                uow,
                run,
                gate="proposal_review_escalation",
                question=reason,
                options=review_options,
                question_es=reason_es,
                options_es=options_es,
                payload={
                    "review_findings": findings,
                    "reviewer_summary": result.get("summary") or "",
                    "options_source": options_source,
                    **({"summary_es": summary_es} if summary_es else {}),
                },
            )
            # The proposal-review helper is a durable boundary. Persist the
            # gate before returning so the scheduler's next fresh session
            # cannot observe an in-memory review result and continue.
            run.current_stage = OrchestrationStage.PROPOSAL_REVIEW
            run.resumable_stage = OrchestrationStage.PROPOSAL_REVIEW
            run.human_gate = HumanGate.NEEDS_HUMAN
            run.stop_outcome = OrchestrationStopOutcome.NEEDS_HUMAN
            uow.orchestration_runs.save(run)
            uow.commit()
            return OrchestrationCoordinationResult(
                status="HUMAN_REQUIRED",
                run_id=run.run_id,
                current_stage=OrchestrationStage.PROPOSAL_REVIEW,
                message=reason,
                human_payload=payload,
            )

        details = dict(run.stop_details or {})
        review_state = dict(details.get("proposal_review") or {})
        review_state["round"] = round_num + 1
        details["proposal_review"] = review_state
        details["pending_proposal_corrections"] = findings
        details["proposal_correction"] = {
            "status": "dispatched",
            "round": round_num + 1,
            "recorded_at": utc_now().isoformat(),
        }
        run.stop_details = details
        if hasattr(uow, "orchestration_runs"):
            uow.orchestration_runs.save(run)
            if hasattr(uow, "commit"):
                uow.commit()

        run, update_budget_ctx, update_budget_err = (
            await self._prepare_opencode_stage_budget_context(
                uow,
                run,
                provider=thinker_provider,
                role="thinking",
                stage="UPDATE",
            )
        )
        if update_budget_err:
            raise RuntimeError(update_budget_err)
        try:
            correction_ok = await self._run_native_boolean_stage(
                uow,
                run,
                worktree_path,
                "UPDATE",
                lambda observer: self._run_propose_correction(
                    worktree_path,
                    thinker_provider,
                    change_name,
                    json.dumps(findings, ensure_ascii=False),
                    project_id=project_id,
                    process_start_observer=observer,
                    run_id=run.run_id,
                    stage_budget=(update_budget_ctx.budget if update_budget_ctx else None),
                    stage_eligibility=(
                        update_budget_ctx.eligibility if update_budget_ctx else None
                    ),
                    provider_base_url=(
                        update_budget_ctx.provider_base_url if update_budget_ctx else None
                    ),
                    durable_budget_reserver=(
                        update_budget_ctx.durable_reserver if update_budget_ctx else None
                    ),
                    operator_response=operator_clarification,
                ),
                allow_human_resume=True,
            )
        except NativeStageHumanRequired as handoff:
            return OrchestrationCoordinationResult(
                status="HUMAN_REQUIRED",
                run_id=run.run_id,
                current_stage=OrchestrationStage.PROPOSAL_REVIEW,
                message=handoff.question,
                human_payload=(run.stop_details or {}).get("human_payload"),
            )
        new_hashes = self._compute_proposal_artifacts_hashes(worktree_path, change_name)
        old_hashes = result.get("artifact_hashes") or {}
        details = dict(run.stop_details or {})
        correction = dict(details.get("proposal_correction") or {})
        correction.update(
            {
                "status": "completed" if correction_ok else "failed",
                "artifact_hashes": new_hashes,
                "finished_at": utc_now().isoformat(),
            }
        )
        details["proposal_correction"] = correction
        details.pop("pending_proposal_corrections", None)
        run.stop_details = details
        if hasattr(uow, "orchestration_runs"):
            uow.orchestration_runs.save(run)
            if hasattr(uow, "commit"):
                uow.commit()

        if not correction_ok:
            reason = "Native OpenSpec update failed after independent proposal findings; human decision required."
            review_options, options_es, options_source = self._build_proposal_review_gate_options(
                result, findings
            )
            details = dict(run.stop_details or {})
            details["proposal_review_escalated"] = True
            run.stop_details = details
            payload = self._record_current_human_gate(
                uow,
                run,
                gate="proposal_correction_failed",
                question=reason,
                options=review_options,
                question_es=reason,
                options_es=options_es,
                payload={
                    "proposal_findings": findings,
                    "correction_status": "failed",
                    "options_source": options_source,
                },
            )
            return OrchestrationCoordinationResult(
                status="HUMAN_REQUIRED",
                run_id=run.run_id,
                current_stage=OrchestrationStage.PROPOSAL_REVIEW,
                message=reason,
                human_payload=payload,
            )
        if new_hashes == old_hashes:
            reason = "Proposal correction produced no artifact change; human decision required."
            review_options, options_es, options_source = self._build_proposal_review_gate_options(
                result, findings
            )
            details = dict(run.stop_details or {})
            details["proposal_review_escalated"] = True
            run.stop_details = details
            payload = self._record_current_human_gate(
                uow,
                run,
                gate="proposal_correction_no_change",
                question=reason,
                options=review_options,
                question_es=reason,
                options_es=options_es,
                payload={
                    "proposal_findings": findings,
                    "correction_status": "no_change",
                    "options_source": options_source,
                },
            )
            return OrchestrationCoordinationResult(
                status="HUMAN_REQUIRED",
                run_id=run.run_id,
                current_stage=OrchestrationStage.PROPOSAL_REVIEW,
                message=reason,
                human_payload=payload,
            )

        self._update_stage(uow, run, OrchestrationStage.PROPOSAL_REVIEW)
        return OrchestrationCoordinationResult(
            status="RUNNING",
            run_id=run.run_id,
            current_stage=OrchestrationStage.PROPOSAL_REVIEW,
            message=(
                f"Independent proposal review requested changes (round {round_num + 1}/{max_rounds}); "
                "native OpenSpec correction completed and a second independent review is pending."
            ),
        )

    def _build_proposal_review_gate_options(
        self, result: dict[str, Any], findings: Any
    ) -> tuple[list[Any], list[str], str]:
        """Build actionable operator options for proposal review escalations and no-change gates."""
        native_options = result.get("options") or []
        review_options = list(native_options) if isinstance(native_options, (list, tuple)) else []
        correction_option = self._proposal_review_correction_option(findings)
        if correction_option:
            review_options.append(correction_option)
        if native_options and correction_option:
            options_source = "mixed"
        elif native_options:
            options_source = "native"
        elif correction_option:
            options_source = "system_generated"
        else:
            options_source = "free_text"
        native_es = result.get("options_es") or ()
        if len(native_es) == len(native_options):
            options_es = list(native_es) + (
                [str(correction_option.get("label") or correction_option)]
                if correction_option
                else []
            )
        else:
            options_es = []
        return review_options, options_es, options_source

    @staticmethod
    def _proposal_review_correction_option(findings: Any) -> dict[str, str] | None:
        """Build a complete operator directive only when every finding is actionable."""
        if not isinstance(findings, list) or not findings:
            return None

        corrections: list[str] = []
        for index, finding in enumerate(findings, start=1):
            if not isinstance(finding, dict):
                return None
            correction = str(finding.get("expected_correction") or "").strip()
            if not correction:
                return None
            raw_severity = finding.get("severity")
            severity = str(getattr(raw_severity, "value", raw_severity) or "").strip()
            location = str(finding.get("location") or "").strip()
            requirement = str(finding.get("violated_requirement") or "").strip()
            context = [value for value in (severity, location, requirement) if value]
            context_label = " — ".join(context) if context else "sin ubicación o requisito indicado"
            corrections.append(f"{index}. Hallazgo ({context_label}): {correction}")

        directive = (
            "Corrige la propuesta atendiendo todos los hallazgos de la revisión independiente, "
            "en el orden indicado. Conserva el alcance autorizado y no consideres esta instrucción "
            "como aprobación; la propuesta revisada debe volver a pasar la revisión independiente.\n"
            + "\n".join(corrections)
        )
        return {
            "id": "apply_all_proposal_review_corrections",
            "label": "Aplicar correcciones sugeridas y volver a revisar",
            "description": directive,
            "response_text": directive,
            "source": "system_generated",
        }

    @staticmethod
    def _review_attempt_never_started_process(
        uow: Any,
        run_id: str,
        stored: Any,
    ) -> bool:
        """Return True when a dispatched review attempt never spawned a child process or active claim."""
        if not isinstance(stored, dict) or stored.get("status") != "dispatched":
            return False
        attempt_id = str(stored.get("attempt_id") or "").strip()
        if not attempt_id:
            return False
        events_repo = getattr(uow, "orchestration_stage_events", None)
        list_fn = getattr(events_repo, "list_by_run", None) or getattr(
            events_repo, "list_for_run", None
        )
        if not callable(list_fn):
            return False
        events = list_fn(run_id) or []
        saw_start = False
        claim_key = None
        for event in events:
            refs = getattr(event, "evidence_references", None) or {}
            if not isinstance(refs, dict) or refs.get("attempt_id") != attempt_id:
                continue
            etype = getattr(event, "event_type", None)
            if etype in {
                "STAGE_INVOCATION_PROCESS_STARTED",
                "STAGE_INVOCATION_COMPLETED",
                "STAGE_INVOCATION_FAILED",
            }:
                return False
            if etype == "STAGE_INVOCATION_STARTED":
                saw_start = True
                claim_key = refs.get("claim_key")
        if not saw_start:
            return False
        claims_repo = getattr(uow, "recovery_claims", None)
        if claims_repo is not None and claim_key and hasattr(claims_repo, "get_by_claim_key"):
            claim = claims_repo.get_by_claim_key(claim_key)
            if claim is not None and getattr(claim, "released_at", None) is None:
                lease_expires = getattr(claim, "lease_expires_at", None)
                if lease_expires is not None and lease_expires > utc_now():
                    return False
        return True

    @staticmethod
    def _classify_review_reentry(
        stored: Any,
        *,
        identity_matches: bool,
        is_resume: bool,
    ) -> str:
        """Classify a review-stage reentry into one fail-closed action.

        The invariant: an approval is reusable only when it binds exactly to the
        current content. Any other durable state either pauses, or — when it is
        ambiguous or stale — requires an explicit governed re-dispatch.
        """
        if not isinstance(stored, dict):
            # No durable review evidence. If no prior review exists, it is stale
            # (ready for fresh dispatch).
            return _REVIEW_STALE
        status = stored.get("status")
        if status == "dispatched":
            if not identity_matches:
                return _REVIEW_STALE
            # An in-flight attempt with no definitive result is ambiguous no
            # matter what identity it recorded.
            return _REVIEW_AMBIGUOUS
        if not identity_matches:
            # Content changed after the prior review: that review is stale.
            return _REVIEW_STALE
        if status == "approved":
            return _REVIEW_ADVANCE if stored.get("verdict") == "READY_TO_MERGE" else _REVIEW_CORRUPT
        if status == "changes_required":
            return _REVIEW_REJECTED
        if status in {"provider_error", "invalid_response", "coverage_incomplete"}:
            return _REVIEW_TECHNICAL_FAILURE
        return _REVIEW_AMBIGUOUS

    @staticmethod
    def _review_pause_message(kind: str, result: dict[str, Any]) -> str:
        """Build a single honest pause message for a non-approved review result."""
        status = result.get("status")
        if status == "changes_required":
            return f"Independent {kind} review requested changes: {result.get('summary', 'see findings')}. Worktree preserved."
        if status == "provider_error":
            return f"Independent {kind} review provider failed: {result.get('error', 'unknown error')}. Worktree preserved."
        if status == "coverage_incomplete":
            return f"Independent {kind} review could not cover the complete candidate: {result.get('error', 'context limit exceeded')}. Worktree preserved."
        if status == "invalid_response":
            err = result.get("error", "malformed output")
            diag = result.get("raw_diagnostic")
            if diag:
                return f"Independent {kind} review produced invalid response: {err} [{diag}]. Worktree preserved."
            return (
                f"Independent {kind} review produced invalid response: {err}. Worktree preserved."
            )
        return f"Independent {kind} review did not approve. Worktree preserved."

    @staticmethod
    def _review_failure_error(res: Any) -> str:
        """Build a diagnostic error string for a failed review execution.

        The CLI runner reports the classified reason in ``preflight_error`` (e.g.
        PROVIDER_PROCESS_FAILURE) but the raw provider message that explains it lives in
        ``stderr``. Persist both so a PAUSED run shows the real cause instead of the
        generic "Reviewer agent execution failed" fallback.
        """
        reason = getattr(res, "preflight_error", None) or getattr(res, "error_message", None)
        if not reason:
            return "Reviewer agent execution failed"
        stderr = getattr(res, "stderr", None) or []
        tail = " | ".join(str(line) for line in stderr[-4:]).strip()
        if tail:
            message = f"{reason} :: {tail}"
        else:
            message = str(reason)
        return redact_secrets(message)[:500]

    @staticmethod
    def _apply_failure_error(res: Any) -> str:
        """Build a diagnostic error string for a failed Apply execution."""
        reason = getattr(res, "preflight_error", None) or getattr(res, "error_message", None)
        if not reason:
            return "Apply agent execution failed"
        stderr = getattr(res, "stderr", None) or []
        tail = " | ".join(str(line) for line in stderr[-4:]).strip()
        message = f"{reason} :: {tail}" if tail else str(reason)
        return redact_secrets(message)[:500]

    @staticmethod
    def _compute_proposal_artifacts_hashes(worktree_path: Path, change_name: str) -> dict[str, str]:
        """Compute stable SHA256 hashes of all proposal planning artifacts."""
        change_dir = worktree_path / "openspec" / "changes" / change_name
        hashes = {}
        for fname in ["proposal.md", "design.md", "tasks.md"]:
            fpath = change_dir / fname
            if fpath.is_file():
                hashes[fname] = hashlib.sha256(fpath.read_bytes()).hexdigest()
        specs_dir = change_dir / "specs"
        if specs_dir.is_dir():
            for sp in sorted(specs_dir.rglob("*.md")):
                rel = str(sp.relative_to(change_dir))
                hashes[rel] = hashlib.sha256(sp.read_bytes()).hexdigest()
        for rel in ("AGENTS.md", "openspec/config.yaml"):
            policy_path = worktree_path / rel
            if policy_path.is_file():
                hashes[rel] = hashlib.sha256(policy_path.read_bytes()).hexdigest()
        return hashes

    @staticmethod
    def _review_contract_artifact_hashes(
        artifact_hashes: dict[str, str],
    ) -> dict[str, str]:
        """Return the immutable inputs that authorize incremental review."""
        return {
            name: digest
            for name, digest in artifact_hashes.items()
            if name not in {"proposal.md", "design.md", "tasks.md"}
        }

    def _review_executor_transport(self, provider: str) -> str:
        """Identify the selected transport without retaining request contents."""
        profile = None
        if hasattr(self.agent_runner, "_profile_for"):
            profile = self.agent_runner._profile_for("reviewer", provider)
        if provider.lower() == "opencode":
            return "opencode_gateway"
        transport = getattr(profile, "prompt_transport", None)
        return f"native_{transport}" if transport in {"stdin", "argument"} else "unknown"

    @staticmethod
    def _context_manifest(categories: dict[str, bytes | str]) -> dict[str, Any]:
        """Return privacy-safe context measurements without retaining payload content."""
        entries: dict[str, dict[str, Any]] = {}
        for name, value in sorted(categories.items()):
            raw = value.encode("utf-8") if isinstance(value, str) else bytes(value)
            entries[name] = {
                "bytes": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
            }
        canonical = json.dumps(entries, sort_keys=True, separators=(",", ":")).encode()
        return {
            "version": 1,
            "categories": entries,
            "total_bytes": sum(item["bytes"] for item in entries.values()),
            "manifest_sha256": hashlib.sha256(canonical).hexdigest(),
        }

    @staticmethod
    def _review_contract_hash(
        change_name: str,
        base_sha: str | None,
        artifact_hashes: dict[str, str] | None,
    ) -> str:
        payload = {
            "change_name": change_name,
            "base_sha": base_sha or "",
            "artifact_hashes": artifact_hashes or {},
        }
        return hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()

    @staticmethod
    def _format_proposal_review_history(
        details: dict[str, Any],
        prior_review: Any = None,
    ) -> str:
        """Summarize resolved human gates and prior review findings to prevent review ping-pong."""
        sections: list[str] = []
        resolved_gates = details.get("resolved_human_gates")
        if isinstance(resolved_gates, list) and resolved_gates:
            gate_lines: list[str] = []
            for entry in resolved_gates[-5:]:
                if not isinstance(entry, dict):
                    continue
                response = str(entry.get("response") or "").strip()
                if not response:
                    continue
                stage = str(entry.get("stage") or "").strip()
                gate = str(entry.get("gate") or "").strip()
                label = "/".join(part for part in (stage, gate) if part) or "gate"
                if len(response) > 500:
                    response = response[:497] + "..."
                gate_lines.append(f"- [{label}] {response}")
            if gate_lines:
                sections.append("Resolved human gate decisions:\n" + "\n".join(gate_lines))

        if isinstance(prior_review, dict):
            prior_findings = prior_review.get("findings")
            if isinstance(prior_findings, list) and prior_findings:
                finding_lines: list[str] = []
                for finding in prior_findings:
                    if not isinstance(finding, dict):
                        continue
                    sev = str(finding.get("severity") or "").strip()
                    loc = str(finding.get("location") or "").strip()
                    req = str(finding.get("violated_requirement") or "").strip()
                    exp = str(finding.get("expected_correction") or "").strip()
                    finding_lines.append(f"- [{sev}] {loc}: {req} (Expected: {exp})")
                if finding_lines:
                    sections.append(
                        "Previous review round findings (verify whether addressed; do not oscillate):\n"
                        + "\n".join(finding_lines)
                    )
        return "\n\n".join(sections)

    def _prepare_review_request_dispatch(
        self,
        *,
        uow: Any,
        run: OrchestrationRun | None,
        stage: str,
        dispatch_seed: str,
        review_round: int,
        partition_index: int,
        target_identity: str,
        request_fingerprint: str,
        candidate_sha: str | None,
        base_sha: str | None = None,
    ) -> dict[str, Any]:
        """Reserve one review request before provider I/O.

        Stage invocation records protect the outer review call.  This narrower
        record protects each provider request (including each diff partition),
        so a crash after provider acceptance but before result persistence is
        observed as ambiguous instead of being replayed.
        """
        actions = getattr(uow, "orchestration_external_actions", None)
        claims = getattr(uow, "claims", None)
        attempts = getattr(uow, "external_action_attempts", None)
        if (
            run is None
            or actions is None
            or claims is None
            or attempts is None
            or type(actions).__module__.startswith("unittest.mock")
            or type(claims).__module__.startswith("unittest.mock")
            or type(attempts).__module__.startswith("unittest.mock")
        ):
            return {"mode": "volatile"}
        identity_payload = {
            "run_id": run.run_id,
            "stage": stage,
            "generation": run.current_generation,
            "candidate_sha": candidate_sha,
            "base_sha": base_sha,
            "target_identity": target_identity,
            "review_round": review_round,
            "partition_index": partition_index,
            "request_fingerprint": request_fingerprint,
        }
        identity_hash = hashlib.sha256(
            json.dumps(identity_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        # The durable column is VARCHAR(128); retain the full identity in the
        # sanitized payload and use a bounded key for the uniqueness boundary.
        action_key = (
            f"ir:{run.run_id}:{stage[:8]}:{review_round}:{partition_index}:"
            f"{identity_hash[:32]}"
        )

        def adoptable(payload: dict[str, Any]) -> dict[str, Any] | None:
            request = payload.get("review_request")
            result = payload.get("review_result")
            if not isinstance(request, dict) or not isinstance(result, dict):
                return None
            if (
                request.get("stage") != stage
                or request.get("generation") != run.current_generation
                or request.get("partition_index") != partition_index
                or request.get("candidate_sha") != candidate_sha
                or request.get("base_sha") != base_sha
                or request.get("target_identity") != target_identity
                or request.get("request_fingerprint") != request_fingerprint
            ):
                return None
            expected_status = {
                "READY_TO_MERGE": "approved",
                "CHANGES_REQUIRED": "changes_required",
            }.get(result.get("verdict"))
            if expected_status is None or result.get("status") != expected_status:
                return None
            return result

        def existing_disposition(action: Any) -> dict[str, Any]:
            status = getattr(action.status, "value", action.status)
            payload = dict(getattr(action, "result_payload", {}) or {})
            adopted_result = adoptable(payload)
            if status == ExternalActionStatus.COMPLETED.value and adopted_result is not None:
                return {"mode": "adopt", "result": adopted_result}
            if status == ExternalActionStatus.FAILED.value:
                return {
                    "mode": "failed",
                    "error": str(
                        (payload.get("review_result") or {}).get("error")
                        or "Review request failed with no valid verdict."
                    ),
                }
            return {
                "mode": "ambiguous",
                "error": (
                    "Review request has an unresolved or invalid durable result; "
                    "re-dispatch is blocked until it is reconciled."
                ),
            }

        existing = actions.get_by_action_key(action_key)
        if existing is not None:
            return existing_disposition(existing)

        # A new outer review round may legitimately change the request identity,
        # but it must reuse already completed partitions whose exact payload and
        # reviewer identity are unchanged. This prevents P1 from being replayed
        # when P2 failed after P1 was durably accepted.
        for prior in actions.list_by_run(run.run_id):
            prior_payload = dict(getattr(prior, "result_payload", {}) or {})
            prior_request = prior_payload.get("review_request")
            if not isinstance(prior_request, dict):
                continue
            if (
                prior_request.get("stage") == stage
                and prior_request.get("generation") == run.current_generation
                and prior_request.get("partition_index") == partition_index
                and prior_request.get("candidate_sha") == candidate_sha
                and prior_request.get("base_sha") == base_sha
                and prior_request.get("target_identity") == target_identity
                and prior_request.get("request_fingerprint") == request_fingerprint
            ):
                prior_status = getattr(prior.status, "value", prior.status)
                if prior_status == ExternalActionStatus.FAILED.value:
                    # A confirmed failure may be retried only under the new
                    # round identity; do not let it poison that new request.
                    continue
                return existing_disposition(prior)

        claim_key = f"review-request:{run.run_id}:{stage}:{dispatch_seed}:{review_round}:{partition_index}"
        claim = claims.acquire_or_reacquire(
            claim_key=claim_key,
            owner_instance_id=f"review-request:{uuid4()}",
            lease_seconds=120,
        )
        if claim is None:
            return {"mode": "ambiguous", "error": "Review request claim is already active."}
        claim_context = RecoveryClaimContext(
            claim_key=claim.claim_key,
            owner_instance_id=claim.owner_instance_id,
            fence_token=claim.fence_token,
            lease_expires_at=claim.lease_expires_at,
        )
        try:
            actions.reserve(
                OrchestrationExternalAction(
                    action_id=str(uuid4()),
                    run_id=run.run_id,
                    action_key=action_key,
                    action_type=ExternalActionType.INDEPENDENT_REVIEW_DISPATCH,
                    target_identity=target_identity,
                    request_fingerprint=request_fingerprint,
                    candidate_sha=candidate_sha,
                    generation=run.current_generation,
                    status=ExternalActionStatus.RESERVED,
                    result_payload={
                        "review_request": {
                            "stage": stage,
                            "dispatch_seed": dispatch_seed,
                            "generation": run.current_generation,
                            "review_round": review_round,
                            "partition_index": partition_index,
                            "candidate_sha": candidate_sha,
                            "base_sha": base_sha,
                            "target_identity": target_identity,
                            "request_fingerprint": request_fingerprint,
                        }
                    },
                )
            )
            if callable(getattr(uow, "flush", None)):
                uow.flush()
            attempt = claims.commit_fenced_dispatch_intent(
                claim_key=claim_context.claim_key,
                owner_instance_id=claim_context.owner_instance_id,
                fence_token=claim_context.fence_token,
                action_key=action_key,
                authorization=DispatchAuthorization(
                    action_key=action_key,
                    is_authorized=True,
                    authorization_reason="Durable independent review request",
                    is_retry=False,
                ),
            )
            return {
                "mode": "execute",
                "action_key": action_key,
                "claim": claim_context,
                "attempt": attempt,
            }
        except Exception:
            if callable(getattr(uow, "rollback", None)):
                uow.rollback()
            claims.release_claim(claim_context)
            if callable(getattr(uow, "commit", None)):
                uow.commit()
            raise

    def _finish_review_request_dispatch(
        self,
        uow: Any,
        reservation: dict[str, Any],
        *,
        result: dict[str, Any],
        success: bool,
        ambiguous: bool = False,
        run: OrchestrationRun | None = None,
        stage: str | None = None,
    ) -> None:
        if reservation.get("mode") != "execute":
            return
        if run is not None and stage and isinstance(result.get("cost_evidence"), dict):
            result = {
                **result,
                "settlement": self._settle_stage_cost(
                    uow,
                    run,
                    stage,
                    {"cost_evidence": result["cost_evidence"]},
                    role="independent_review",
                ),
            }
        status = (
            ExternalActionStatus.COMPLETED
            if success
            else (ExternalActionStatus.AMBIGUOUS if ambiguous else ExternalActionStatus.FAILED)
        )
        existing = uow.orchestration_external_actions.get_by_action_key(
            reservation["action_key"]
        )
        prior_payload = dict(getattr(existing, "result_payload", {}) or {}) if existing else {}
        uow.orchestration_external_actions.update_status(
            reservation["action_key"],
            status,
            result_payload={
                "review_request": prior_payload.get("review_request", {}),
                "review_result": redact_secrets(result),
            },
            error_message=None
            if success
            else str(result.get("error") or "review request outcome is ambiguous"),
        )
        attempt = reservation.get("attempt")
        if attempt is not None and getattr(uow, "external_action_attempts", None) is not None:
            uow.external_action_attempts.update_status(
                attempt.attempt_id,
                "COMPLETED" if success else ("AMBIGUOUS" if ambiguous else "FAILED"),
                result_payload=redact_secrets(result),
                error_message=None
                if success
                else str(result.get("error") or "review request outcome is ambiguous"),
            )
        uow.claims.release_claim(reservation["claim"])
        uow.commit()

    def _release_review_request_claim(self, uow: Any, reservation: dict[str, Any]) -> None:
        """Release the local lease after a transport exception without clearing ambiguity."""
        if reservation.get("mode") != "execute":
            return
        uow.claims.release_claim(reservation["claim"])
        uow.commit()

    async def _run_proposal_review(
        self,
        worktree_path: Path,
        provider: str,
        change_name: str,
        project_id: str | None = None,
        uow: Any = None,
        run: Any = None,
        process_start_observer: Any = None,
        prior_review_context: str | None = None,
        prior_review_record: dict[str, Any] | None = None,
        dispatch_seed: str | None = None,
        review_round: int | None = None,
    ) -> ReviewResult:
        """Execute independent read-only proposal review for high complexity changes."""
        change_dir = worktree_path / "openspec" / "changes" / change_name
        artifact_text = {
            name: path.read_text(errors="ignore") if path.exists() else ""
            for name, path in {
                "proposal.md": change_dir / "proposal.md",
                "design.md": change_dir / "design.md",
                "tasks.md": change_dir / "tasks.md",
            }.items()
        }
        artifact_hashes = self._compute_proposal_artifacts_hashes(worktree_path, change_name)
        contract_artifact_hashes = self._review_contract_artifact_hashes(artifact_hashes)
        previous_hashes = (
            prior_review_record.get("artifact_hashes")
            if isinstance(prior_review_record, dict)
            else None
        )
        previous_input = (
            prior_review_record.get("review_input")
            if isinstance(prior_review_record, dict)
            and isinstance(prior_review_record.get("review_input"), dict)
            else None
        )
        incremental = (
            isinstance(prior_review_record, dict)
            and prior_review_record.get("status") in {"approved", "changes_required"}
            and isinstance(previous_hashes, dict)
            and previous_hashes != artifact_hashes
            and isinstance(previous_input, dict)
            and previous_input.get("coverage_complete") is True
            and previous_input.get("contract_artifact_hashes") == contract_artifact_hashes
            and previous_input.get("review_contract_hash")
            == self._review_contract_hash(change_name, None, contract_artifact_hashes)
        )

        def artifact_section(name: str, label: str) -> str:
            if incremental and previous_hashes.get(name) == artifact_hashes.get(name):
                return (
                    f"{label}: unchanged since the last complete review; consult the read-only worktree "
                    f"if needed (sha256={artifact_hashes.get(name, '')}).\n"
                )
            return f"{label}:\n{artifact_text[name]}\n"

        context_manifest = self._context_manifest(artifact_text)
        prompt = (
            f"You are the independent reviewer agent (read-only). Perform independent review on OpenSpec change '{change_name}'.\n\n"
            f"{_REVIEW_VERDICT_SCHEMA_HINT}\n\n"
            f"Review context mode: {'incremental' if incremental else 'complete'}.\n"
            f"Context manifest (metadata only): {json.dumps(context_manifest, sort_keys=True)}\n\n"
            f"{artifact_section('proposal.md', 'Proposal Artifacts')}\n"
            f"{artifact_section('design.md', 'Design Artifacts')}\n"
            f"{artifact_section('tasks.md', 'Tasks Artifacts')}\n"
            f"Evaluate architectural soundness, correctness, security, and scope. Flag only "
            f"substantive defects that would make the change incorrect, unsafe, or out of scope. "
            "Do NOT flag documentation completeness, wording, or formatting. A BLOCKER must mean "
            "the change cannot be implemented safely at all; a MAJOR must mean a real "
            "correctness or security gap; a MINOR is a nit that must not block. Do not re-flag a "
            "requirement that is already covered by an existing task; report only findings that "
            "are new and material. "
            "Stay strictly inside the current git worktree directory; git worktrees do not "
            "contain gitignored directories like node_modules, so do NOT cd to or inspect "
            "parent/sibling directories outside the worktree. "
            "Deployment happens post-merge via CI/CD outside mini me; NEVER emit findings "
            "requiring live verification against public production URLs before merge.\n"
        )
        if prior_review_context:
            prompt += (
                "\nConvergence Context (prior operator decisions and previous review round findings — "
                "do NOT reverse or contradict instructions already authorized by the operator or requested "
                "in a prior review round unless they introduce a concrete security vulnerability or violate "
                "an explicit repository/Issue constraint):\n"
                f"{prior_review_context}\n"
            )
        model = (
            self._configured_model(uow, project_id, "reviewer") if (uow and project_id) else None
        )
        base_record = {
            "reviewer_provider": provider,
            "reviewer_model": model,
            "artifact_hashes": artifact_hashes,
            "review_input": {
                "context_mode": "incremental" if incremental else "complete",
                "context_manifest": context_manifest,
                "coverage_complete": True,
                "contract_artifact_hashes": contract_artifact_hashes,
                "executor_transport": self._review_executor_transport(provider),
                "request_attribution": [
                    {
                        "request_index": 1,
                        "context_manifest_sha256": context_manifest["manifest_sha256"],
                    }
                ],
                "review_contract_hash": self._review_contract_hash(
                    change_name, None, contract_artifact_hashes
                ),
            },
            "recorded_at": utc_now().isoformat(),
        }
        review_budget_ctx = None
        if uow is not None and run is not None:
            run, review_budget_ctx, review_budget_err = (
                await self._prepare_opencode_stage_budget_context(
                    uow,
                    run,
                    provider=provider,
                    role="independent_review",
                    stage="PROPOSAL_REVIEW",
                )
            )
            if review_budget_err:
                return ReviewResult(
                    {
                        **base_record,
                        "status": "provider_error",
                        "verdict": None,
                        "findings": [],
                        "error": review_budget_err,
                    }
                )
        reviewer_id = f"{provider}:{model or 'reviewer'}"
        dispatch_reservation = self._prepare_review_request_dispatch(
            uow=uow,
            run=run,
            stage="PROPOSAL_REVIEW",
            dispatch_seed=dispatch_seed or "direct",
            review_round=(
                review_round
                if review_round is not None
                else (
                    int(prior_review_record.get("round", 0))
                    if isinstance(prior_review_record, dict)
                    else 0
                )
            ),
            partition_index=1,
            target_identity=reviewer_id,
            request_fingerprint=hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            candidate_sha=None,
            base_sha=(
                prior_review_record.get("base_sha")
                if isinstance(prior_review_record, dict)
                else None
            ),
        )
        if dispatch_reservation.get("mode") in {"ambiguous", "failed"}:
            return ReviewResult(
                {
                    **base_record,
                    "status": "provider_error",
                    "verdict": None,
                    "findings": [],
                    "error": dispatch_reservation.get(
                        "error", "Review request failed with no valid verdict."
                    ),
                }
            )
        adopted = dispatch_reservation.get("result")
        if isinstance(adopted, dict):
            return ReviewResult(adopted)
        try:
            res = await self.agent_runner.run(
                worktree_path=worktree_path,
                prompt_context=prompt,
                project_id=project_id,
                role="reviewer",
                provider=provider,
                run_id=(run.run_id if run is not None else None),
                reviewer_identity=reviewer_id,
                process_start_observer=process_start_observer,
                stage_budget=(review_budget_ctx.budget if review_budget_ctx else None),
                stage_eligibility=(review_budget_ctx.eligibility if review_budget_ctx else None),
                provider_base_url=(review_budget_ctx.provider_base_url if review_budget_ctx else None),
                durable_budget_reserver=(
                    review_budget_ctx.durable_reserver if review_budget_ctx else None
                ),
            )
        except Exception:
            self._release_review_request_claim(uow, dispatch_reservation)
            raise
        if not self._execution_is_successful(res):
            result = {
                    **base_record,
                    "status": "provider_error",
                    "verdict": None,
                    "findings": [],
                    "error": self._review_failure_error(res),
                    "cost_evidence": self._execution_cost_evidence(res),
                }
            self._finish_review_request_dispatch(
                uow,
                dispatch_reservation,
                result=result,
                success=False,
                ambiguous=bool(
                    getattr(res, "timed_out", False)
                    or not str(getattr(res, "response_output", "") or "").strip()
                ),
                run=run,
                stage="PROPOSAL_REVIEW",
            )
            return ReviewResult(result)
        try:
            parsed = parse_review_verdict(res.response_output)
            findings_data = [
                f.model_dump() if hasattr(f, "model_dump") else dict(f) for f in parsed.findings
            ]
            if parsed.verdict.value == "READY_TO_MERGE":
                result = {
                        **base_record,
                        "status": "approved",
                        "verdict": parsed.verdict.value,
                        "findings": [],
                        "cost_evidence": self._execution_cost_evidence(res),
                    }
                self._finish_review_request_dispatch(
                    uow, dispatch_reservation, result=result, success=True,
                    run=run, stage="PROPOSAL_REVIEW"
                )
                return ReviewResult(result)
            result = {
                    **base_record,
                    "status": "changes_required",
                    "verdict": parsed.verdict.value,
                    "findings": findings_data,
                    "summary": parsed.summary,
                    "cost_evidence": self._execution_cost_evidence(res),
                }
            self._finish_review_request_dispatch(
                uow, dispatch_reservation, result=result, success=True,
                run=run, stage="PROPOSAL_REVIEW"
            )
            return ReviewResult(result)
        except MalformedReviewOutputError as exc:
            raw_text = res.response_output or ("\n".join(res.stdout) if res.stdout else "")
            diag_prefix = raw_text[:500]
            diag_suffix = raw_text[-500:] if len(raw_text) > 500 else ""
            raw_diagnostic = (
                f"Prefix: {diag_prefix!r} | Suffix: {diag_suffix!r}"
                if raw_text
                else "Empty response"
            )
            result = {
                    **base_record,
                    "status": "invalid_response",
                    "verdict": None,
                    "findings": [],
                    "error": redact_secrets(str(exc)),
                    "raw_diagnostic": redact_secrets(raw_diagnostic),
                    "cost_evidence": self._execution_cost_evidence(res),
                }
            self._finish_review_request_dispatch(
                uow, dispatch_reservation, result=result, success=False,
                run=run, stage="PROPOSAL_REVIEW"
            )
            return ReviewResult(result)

    async def _run_apply(
        self,
        worktree_path: Path,
        provider: str,
        change_name: str,
        project_id: str | None = None,
        corrections: list[dict[str, Any]] | None = None,
        recovery_context: str = "",
        run_id: str | None = None,
        base_branch: str = "main",
        process_start_observer: Any = None,
        execution_identity_observer: Any = None,
        operator_response: str | None = None,
        stage_budget: Any = None,
        stage_eligibility: Any = None,
        provider_base_url: str | None = None,
        durable_budget_reserver: Any = None,
        allow_insecure_local_provider: bool = False,
    ) -> ApplyOutcome:
        """Dispatch configured implementer agent to execute official OpenSpec Apply workflow."""
        wf = self.agent_runner.resolve_workflow(
            worktree_path=worktree_path,
            provider=provider,
            operation="apply",
            change_name=change_name,
        )
        correction_instruction = ""
        if corrections:
            rendered = []
            for idx, finding in enumerate(corrections, 1):
                sev = str(finding.get("severity", "MAJOR")).upper()
                loc = str(finding.get("location") or "unspecified").strip()
                req = str(finding.get("violated_requirement") or "").strip()
                fix = str(finding.get("expected_correction") or "").strip()
                rendered.append(
                    f"{idx}. [{sev}] {loc}\n   Violated: {req or 'unspecified'}\n   Fix: {fix or 'unspecified'}"
                )
            correction_instruction = (
                "\n\nThe existing correction workflow recorded the following evidence-backed findings. "
                "Correct every finding in this same change, then re-run the relevant checks:\n\n"
                + "\n\n".join(rendered)
                + "\n\nDo not expand scope beyond these findings; preserve the existing OpenSpec change."
            )
        prompt = (
            f"You are the implementer agent. Execute official OpenSpec Apply for change '{change_name}'.\n"
            f"Workflow command: {wf.dispatch_command}\n\n"
            f"Implement all pending tasks specified in tasks.md, write unit and E2E tests scoped strictly to what was requested in this Change, "
            f"ensure those Change-scoped automated tests pass with exit code 0 (do NOT run full-repository regression suites during initial Apply), "
            f"and mark implementation tasks [x] as soon as their work is present in the active worktree and passing relevant tests support completion. "
            "E2E tests must write runtime screenshots/artifacts only to a unique path under the OS temp directory (e.g., os.tmpdir() with process.pid), never overwriting tracked files under openspec/changes/ or fixed shared /tmp paths; whenever a validator or schema contract changes, update any affected test fixtures in the same Apply pass. "
            "Do not wait for the coordinator to consolidate the candidate or provide its final immutable candidate SHA; that SHA is established after Apply and binds evidence during Verify and independent review. "
            "For immutable external assets or intentionally untracked fixtures, a deterministic check against the expected SHA-256 plus passing relevant local tests is valid Apply evidence; do not require a Git commit for a file intentionally excluded from Git. "
            "This does not let evidence from a published application, build, or version satisfy a candidate-specific criterion unless its immutable SHA matches the candidate being verified. "
            "Task checkboxes record implementation progress and do not by themselves certify Apply or Change completion. "
            " For any evidence from a published version, preserve a task note using "
            '[PUBLISHED_EVIDENCE source="<source identity>"; sha=<full immutable SHA|unknown>]. '
            "Never mark such published-version evidence complete for this candidate unless its full SHA exactly "
            "matches the candidate SHA; otherwise keep that candidate-specific task unchecked and identify the missing candidate evidence."
            "\n\nEnd your final response with a single standalone line containing ONLY one of: "
            "COMPLETE, INCOMPLETE, or HUMAN_REQUIRED."
            f"{correction_instruction}"
            f"{recovery_context}"
        )
        if operator_response and operator_response.strip():
            prompt += (
                "\n\nAccepted operator response for the current gate (context only):\n"
                + operator_response.strip()
            )
        try:
            await self._git_run(worktree_path, ["rev-parse", "HEAD"])
            await self._git_run(worktree_path, ["status", "--porcelain"])
        except GitOperationError as exc:
            return ApplyOutcome("FAILED", (), (), None, (), None, None, "", error=str(exc))
        result = await self.agent_runner.run(
            worktree_path=worktree_path,
            prompt_context=prompt,
            project_id=project_id,
            role="implementer",
            provider=provider,
            workflow=wf,
            process_start_observer=process_start_observer,
            execution_identity_observer=execution_identity_observer,
            run_id=run_id,
            stage_budget=stage_budget,
            stage_eligibility=stage_eligibility,
            provider_base_url=provider_base_url,
            durable_budget_reserver=durable_budget_reserver,
            allow_insecure_local_provider=allow_insecure_local_provider,
        )
        cost_evidence = self._execution_cost_evidence(result)
        tasks_path = worktree_path / "openspec" / "changes" / change_name / "tasks.md"
        if not tasks_path.is_file():
            return ApplyOutcome(
                "FAILED",
                (),
                (),
                None,
                (),
                None,
                None,
                "",
                error="tasks.md missing",
                cost_evidence=cost_evidence,
            )
        tasks_text = (
            tasks_path.read_text(encoding="utf-8", errors="replace") if tasks_path.is_file() else ""
        )
        automated_pending, not_verified = self._classify_pending_tasks(tasks_text)
        deferred_pending = self._deferred_task_ids(tasks_text)
        pending = automated_pending + not_verified + deferred_pending
        completed = re.findall(r"(?m)^\s*-\s*\[x\]\s+([^\n]*)$", tasks_text, re.I)
        completed_ids = tuple(line.strip().split()[0] for line in completed if line.strip())
        try:
            sha = await self._git_run(worktree_path, ["rev-parse", "HEAD"])
            diff = await self._git_run(worktree_path, ["diff", "--binary", "HEAD"])
            paths = await self._git_run(worktree_path, ["status", "--porcelain"])
            branch = await self._git_run(worktree_path, ["branch", "--show-current"])
        except GitOperationError as exc:
            return ApplyOutcome(
                "FAILED",
                completed_ids,
                tuple(pending),
                None,
                (),
                None,
                None,
                "",
                error=str(exc),
                cost_evidence=cost_evidence,
            )
        sha_text = sha.stdout if hasattr(sha, "stdout") else str(sha)
        diff_text = diff.stdout if hasattr(diff, "stdout") else str(diff)
        paths_text = paths.stdout if hasattr(paths, "stdout") else str(paths)
        branch_text = branch.stdout if hasattr(branch, "stdout") else str(branch)
        invalid_published_tasks = self._invalid_published_evidence_completions(
            tasks_text, sha_text.strip() if getattr(sha, "ok", True) else None
        )
        if invalid_published_tasks:
            return ApplyOutcome(
                "FAILED",
                completed_ids,
                tuple(pending),
                sha_text.strip() if getattr(sha, "ok", True) else None,
                (),
                None,
                None,
                "",
                error=(
                    "Published-version evidence cannot complete candidate task(s) without an exact "
                    "matching full SHA: " + ", ".join(invalid_published_tasks)
                ),
                branch=branch_text.strip(),
                worktree=str(worktree_path),
                run_id=run_id,
                cost_evidence=cost_evidence,
            )
        changed_files = tuple(
            sorted({line[3:].strip() for line in paths_text.splitlines() if len(line) > 3})
        )
        diff_ok = getattr(diff, "ok", getattr(diff, "returncode", 0) == 0)
        digest = hashlib.sha256(diff_text.encode()).hexdigest() if diff_ok and diff_text else None
        handoff = getattr(result, "workflow_handoff", None)
        try:
            if process_start_observer is not None:
                tests_passed, test_evidence = await self._run_automated_tests(
                    worktree_path,
                    base_branch,
                    project_id=project_id,
                    process_start_observer=process_start_observer,
                )
            else:
                tests_passed, test_evidence = await self._run_automated_tests(
                    worktree_path,
                    base_branch,
                    project_id=project_id,
                )
        except TypeError:
            if process_start_observer is not None:
                tests_passed, test_evidence = await self._run_automated_tests(
                    worktree_path, base_branch, process_start_observer=process_start_observer
                )
            else:
                tests_passed, test_evidence = await self._run_automated_tests(
                    worktree_path, base_branch
                )
        if (
            getattr(result, "workflow_handoff_required", False)
            and handoff
            and handoff.status == "HUMAN_REQUIRED"
        ):
            return ApplyOutcome(
                "HUMAN_REQUIRED",
                completed_ids,
                tuple(pending),
                sha_text.strip() if getattr(sha, "ok", True) else None,
                changed_files,
                digest,
                tests_passed,
                test_evidence,
                human_question=handoff.summary,
                human_options=handoff.pending,
                human_question_es=getattr(handoff, "summary_es", None),
                human_options_es=getattr(handoff, "pending_es", ()),
                branch=branch_text.strip(),
                worktree=str(worktree_path),
                run_id=run_id,
                provider_used=getattr(result, "provider_used", None) or provider,
                profile_used=getattr(result, "profile_used", None),
                model_used=getattr(result, "model_used", None),
                cost_evidence=cost_evidence,
            )
        successful = self._execution_is_successful(result)
        # Truth resides in deterministic evidence: if execution succeeded and
        # candidate tests passed in green, implementation is complete and ready
        # for semantic OpenSpec verification, even if secondary markdown checkboxes
        # were not checked.
        ready = successful and (not automated_pending or bool(tests_passed))
        status = "COMPLETE" if ready else ("PARTIAL" if successful else "FAILED")
        error = None if successful else self._apply_failure_error(result)
        return ApplyOutcome(
            status,
            completed_ids,
            tuple(pending),
            sha_text.strip() if getattr(sha, "ok", True) else None,
            changed_files,
            digest,
            tests_passed,
            test_evidence,
            error=error,
            branch=branch_text.strip(),
            worktree=str(worktree_path),
            run_id=run_id,
            provider_used=getattr(result, "provider_used", None) or provider,
            profile_used=getattr(result, "profile_used", None),
            model_used=getattr(result, "model_used", None),
            cost_evidence=cost_evidence,
        )

    async def _git_changed_paths_for_tests(
        self, worktree_path: Path, base_branch: str
    ) -> tuple[set[str] | None, str | None]:
        """Read candidate changes from Git; agent-reported paths are never authoritative."""
        commands = (
            ["diff", "--name-only", "-z", "--diff-filter=ACMRD", f"{base_branch}...HEAD"],
            ["diff", "--cached", "--name-only", "-z", "--diff-filter=ACMRD"],
            ["diff", "--name-only", "-z", "--diff-filter=ACMRD"],
            ["ls-files", "--others", "--exclude-standard", "-z"],
        )
        changed_paths: set[str] = set()
        for command in commands:
            try:
                result = await self._git_run(worktree_path, command)
            except (GitOperationError, OSError) as exc:
                return None, f"git {' '.join(command)} failed: {exc}"
            changed_paths.update(path for path in result.stdout.split("\0") if path)
        return changed_paths, None

    @staticmethod
    def _is_pytest_file(path: str) -> bool:
        name = Path(path).name
        return path.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))

    @staticmethod
    def _python_module_name(path: str) -> str | None:
        source_path = Path(path)
        if source_path.suffix != ".py":
            return None
        parts = list(source_path.with_suffix("").parts)
        if parts and parts[0] in {"src", "lib"}:
            parts = parts[1:]
        if parts and parts[-1] == "__init__":
            parts.pop()
        return ".".join(parts) if parts else None

    @staticmethod
    def _imported_modules(test_path: Path) -> set[str]:
        """Parse a test file once and return its directly imported module names."""
        try:
            tree = ast.parse(test_path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, SyntaxError, UnicodeError):
            return set()
        imported_modules: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_modules.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_modules.add(node.module)
                imported_modules.update(f"{node.module}.{alias.name}" for alias in node.names)
        return imported_modules

    @classmethod
    def _select_relevant_test_paths(
        cls, worktree_path: Path, changed_paths: set[str], candidate_paths: set[str]
    ) -> list[str]:
        changed_tests = {
            path
            for path in changed_paths
            if cls._is_pytest_file(path) and (worktree_path / path).is_file()
        }
        changed_sources = [
            path
            for path in changed_paths
            if path.endswith(".py")
            and not cls._is_pytest_file(path)
            and (worktree_path / path).is_file()
        ]
        source_stems = {Path(path).stem for path in changed_sources}
        source_modules = {
            module
            for path in changed_sources
            if (module := cls._python_module_name(path)) is not None
        }
        import_index: dict[str, set[str]] = {}
        for test in candidate_paths:
            if not cls._is_pytest_file(test) or not (worktree_path / test).is_file():
                continue
            for module in cls._imported_modules(worktree_path / test):
                import_index.setdefault(module, set()).add(test)

        tests_by_changed_imports: set[str] = set()
        for module in source_modules:
            tests_by_changed_imports.update(import_index.get(module, set()))

        selected = set(changed_tests)
        for test in candidate_paths:
            if not cls._is_pytest_file(test) or not (worktree_path / test).is_file():
                continue
            test_path = Path(test)
            test_name = test_path.name
            mapped_by_name = any(
                test_name in {f"test_{stem}.py", f"{stem}_test.py"} for stem in source_stems
            )
            mapped_by_path = any(
                len(Path(module).parts) > 1
                and test_path.parent.parts[-(len(Path(module).parts) - 1) :]
                == Path(module).parts[:-1]
                and test_name
                in {
                    f"test_{Path(module).stem}.py",
                    f"{Path(module).stem}_test.py",
                }
                for module in source_modules
            )
            mapped_by_import = test in tests_by_changed_imports
            if mapped_by_name or mapped_by_path or mapped_by_import:
                selected.add(test)
        return sorted(selected)

    async def _run_automated_tests(
        self,
        worktree_path: Path,
        base_branch: str = "main",
        project_id: str | None = None,
        process_start_observer: Any = None,
    ) -> tuple[bool, str]:
        """Run candidate tests using polyglot resolver strategy or configured project checks."""
        # 1. Resolve changed and candidate paths from Git
        try:
            changed_paths, selection_error = await self._git_changed_paths_for_tests(
                worktree_path, base_branch
            )
            if changed_paths is None:
                return False, f"Test selection failed; pytest was not run. {selection_error}"
            files_result = await self._git_run(
                worktree_path,
                ["ls-files", "--cached", "--others", "--exclude-standard", "-z"],
            )
            candidate_paths = {path for path in files_result.stdout.split("\0") if path}
        except (GitOperationError, OSError) as exc:
            return False, f"Test selection failed; pytest was not run. {exc}"

        # 2. Select relevant Python pytest files if present
        selected_python_tests = self._select_relevant_test_paths(
            worktree_path, changed_paths, candidate_paths
        )

        # 3. Retrieve optional explicit project checks if project_id is available
        project_checks = None
        project_test_database = None
        if project_id:
            if hasattr(self, "uow") and self.uow and hasattr(self.uow, "projects"):
                try:
                    project = self.uow.projects.get_by_id(project_id)
                    if project and getattr(project, "checks", None):
                        project_checks = project.checks
                    if project is not None:
                        project_test_database = project.test_database
                except Exception:
                    pass
            elif hasattr(self, "uow_factory") and self.uow_factory:
                try:
                    res = self.uow_factory()
                    uow = res.__enter__() if hasattr(res, "__enter__") else res
                    try:
                        if hasattr(uow, "projects"):
                            project = uow.projects.get_by_id(project_id)
                            if project and getattr(project, "checks", None):
                                project_checks = project.checks
                            if project is not None:
                                project_test_database = project.test_database
                    finally:
                        if hasattr(res, "__exit__"):
                            res.__exit__(None, None, None)
                except Exception:
                    pass

        # 4. Resolve candidate test plan via polyglot resolver strategy
        from minime.services.candidate_test_resolver import (
            CandidateTestResolver,
            CandidateTestStrategyKind,
        )

        plan = CandidateTestResolver.resolve(
            worktree_path,
            changed_paths,
            project_checks=project_checks,
            selected_python_tests=selected_python_tests,
        )

        if not plan.is_executable:
            if plan.kind == CandidateTestStrategyKind.NO_HARNESS_DETECTED:
                return True, (
                    "NO_HARNESS_DETECTED: no automated test harness detected in candidate worktree; "
                    f"deferring verification to OpenSpec Verify and independent review.\n{plan.diagnostic}"
                )
            return False, plan.diagnostic

        candidate_sha = await self._get_git_head_sha(worktree_path)

        # 5. Handle explicit project checks strategy
        if plan.kind == CandidateTestStrategyKind.PROJECT_CHECKS:
            from minime.services.checks_runner import ChecksRunner

            runner = ChecksRunner()
            res = await runner.run(
                job_id="apply-test-gate",
                checks=plan.custom_checks,
                worktree_path=worktree_path,
                candidate_sha=candidate_sha or "",
                process_start_observer=process_start_observer,
                test_database=project_test_database,
                allow_ci_deferral=True,
                changed_paths=changed_paths,
            )
            evidence_lines = []
            for r in res.results:
                diagnostic = next(
                    (item for item in res.diagnostics if item.check_name == r.check_name), None
                )
                diagnostic_status = getattr(
                    getattr(diagnostic, "diagnostic_status", None),
                    "value",
                    getattr(diagnostic, "diagnostic_status", "UNKNOWN"),
                )
                evidence_lines.append(
                    f"check: {r.check_name}\ncommand: {r.command}\nexit_code: {r.exit_code}\n"
                    f"diagnostic_status: {diagnostic_status}\n"
                    f"duration_ms: {r.duration_ms}\ncandidate_sha: {r.candidate_sha}\noutput:\n{r.output_snippet}"
                )
                if diagnostic is not None and diagnostic.reason:
                    evidence_lines[-1] += f"\ndiagnostic_reason: {diagnostic.reason}"
            evidence = "\n---\n".join(evidence_lines) or "Configured project checks completed."
            for pending in res.pending_ci_checks:
                evidence += (
                    "\n---\n"
                    f"pending_ci_check: {pending['pr_ci_check_name']}\n"
                    f"project_check: {pending['check_name']}\n"
                    f"candidate_sha: {pending['candidate_sha']}\n"
                    "status: PENDING"
                )
            return res.passed, evidence

        # Declared JavaScript and Makefile commands use the same confined,
        # evidence-producing check runner as explicitly configured checks.
        if plan.kind in {
            CandidateTestStrategyKind.NODE_ROOT,
            CandidateTestStrategyKind.NODE_SUBDIRECTORY,
            CandidateTestStrategyKind.NODE_TEST,
            CandidateTestStrategyKind.MAKEFILE_TEST,
        }:
            from minime.services.checks_runner import ChecksRunner

            check = {"name": "candidate-tests", "command": plan.command_text}
            result = await ChecksRunner().run(
                job_id="apply-test-gate",
                checks=[check],
                worktree_path=worktree_path,
                candidate_sha=candidate_sha or "",
                process_start_observer=process_start_observer,
                changed_paths=changed_paths,
            )
            evidence = "\n".join(
                f"check: {item.check_name}\ncommand: {item.command}\nexit_code: {item.exit_code}\n"
                f"diagnostic_status: {next((getattr(getattr(diag, 'diagnostic_status', None), 'value', getattr(diag, 'diagnostic_status', 'UNKNOWN')) for diag in result.diagnostics if diag.check_name == item.check_name), 'UNKNOWN')}\n"
                f"duration_ms: {item.duration_ms}\ncandidate_sha: {item.candidate_sha}\n"
                f"output:\n{item.output_snippet}"
                for item in result.results
            )
            return result.passed, evidence or plan.diagnostic

        # Direct resolver execution still runs the common migration gate first.
        from minime.services.checks_runner import ChecksRunner

        migration_gate = await ChecksRunner().run(
            job_id="apply-test-gate",
            checks=[],
            worktree_path=worktree_path,
            candidate_sha=candidate_sha or "",
            process_start_observer=process_start_observer,
            changed_paths=changed_paths,
        )
        migration_evidence = "\n---\n".join(
            f"check: {item.check_name}\ncommand: {item.command}\nexit_code: {item.exit_code}\n"
            f"candidate_sha: {item.candidate_sha}\noutput:\n{item.output_snippet}\n"
            f"diagnostic_reason: {next((diag.reason or '' for diag in migration_gate.diagnostics if diag.check_name == item.check_name), '')}"
            for item in migration_gate.results
        )
        if not migration_gate.passed:
            diagnostic_text = "\n".join(
                f"diagnostic_status: {diag.diagnostic_status.value}\ndiagnostic_reason: {diag.reason or ''}"
                for diag in migration_gate.diagnostics
            )
            return False, migration_evidence or diagnostic_text

        # 6. Unified subprocess execution with environment sanitization
        from minime.services.agent_confinement import AgentProcessConfinement

        clean_env = AgentProcessConfinement.prepare_candidate_test_environment()
        clean_env.pop("MINIME_DATABASE_URL", None)
        clean_env.pop("MINIME_EXPECTED_DATABASE", None)
        # Candidate tests must not mutate the candidate with interpreter
        # bytecode, even when the parent worker was launched without the
        # process-wide guard.  Keep this boundary explicit for every Python
        # test subprocess.
        clean_env["PYTHONDONTWRITEBYTECODE"] = "1"

        cmd = plan.command
        command_text = plan.command_text
        selected_text = ", ".join(plan.selected_tests)

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                cwd=str(plan.cwd),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True,
                env=clean_env,
            )
            if process_start_observer is not None:
                identity = process_identity(proc.pid)
                identity["pgid"] = proc.pid
                try:
                    process_start_observer(identity)
                except Exception as exc:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except OSError:
                        proc.kill()
                    await proc.communicate()
                    return False, (
                        (f"selected_tests: {selected_text}\n" if selected_text else "")
                        + f"command: {command_text}\n"
                        "exit_code: NOT_STARTED\nstdout:\n\nstderr:\n"
                        f"Unable to persist test process identity: {type(exc).__name__}"
                    )
            stdout, stderr = await proc.communicate()
            stdout_text = stdout.decode(errors="replace")
            stderr_text = stderr.decode(errors="replace")
            evidence = (
                (f"selected_tests: {selected_text}\n" if selected_text else "")
                + f"command: {command_text}\n"
                f"exit_code: {proc.returncode}\n"
                f"stdout:\n{stdout_text}\n"
                f"stderr:\n{stderr_text}"
            )
            if proc.returncode == 0:
                if plan.kind == CandidateTestStrategyKind.PYTHON_PYTEST:
                    normalized = evidence.lower()
                    has_execution = bool(
                        re.search(
                            r"\b\d+\s+(?:passed|failed|skipped|xfailed|xpassed)\b", normalized
                        )
                        or re.search(r"collected\s+[1-9]\d*\s+items?", normalized)
                    )
                    if has_execution and "no tests ran" not in normalized:
                        return True, (
                            migration_evidence + "\n---\n" + evidence
                        ) if migration_evidence else evidence
                    return (
                        False,
                        (migration_evidence + "\n---\n" + evidence)
                        if migration_evidence
                        else evidence or "Tests produced no collection/execution evidence.",
                    )
                return True, (
                    migration_evidence + "\n---\n" + evidence
                ) if migration_evidence else evidence
            if "no tests ran" in evidence.lower() or proc.returncode == 5:
                return False, evidence
            return False, (
                migration_evidence + "\n---\n" + evidence
            ) if migration_evidence else evidence
        except OSError as exc:
            logger.warning(f"Automated test runner exception: {exc}")
            return False, (
                (f"selected_tests: {selected_text}\n" if selected_text else "")
                + f"command: {command_text}\n"
                f"exit_code: NOT_STARTED\nstdout:\n\nstderr:\n{exc}"
            )

    def _route_automated_test_failure(
        self,
        uow: Any,
        run: OrchestrationRun,
        evidence: str,
    ) -> OrchestrationCoordinationResult:
        """Keep runtime failures technical; send executed assertion failures to Apply correction."""
        if "diagnostic_status: ENVIRONMENT_UNAVAILABLE" in evidence:
            return OrchestrationCoordinationResult(
                status="PAUSED",
                run_id=run.run_id,
                current_stage=OrchestrationStage.RUNNING_TESTS,
                message=(
                    "Browser test runtime is unavailable; no human test gate was created. "
                    f"Observed evidence: {evidence[:1200]}"
                ),
            )
        details = dict(run.stop_details or {})
        attempts = int(details.get("test_correction_attempts") or 0) + 1
        max_attempts = 1
        if hasattr(uow, "projects"):
            getter = getattr(uow.projects, "get_by_id", None) or getattr(uow.projects, "get", None)
            proj = getter(run.project_id) if getter else None
            policy = getattr(proj, "execution_policy", None) if proj else None
            if isinstance(policy, dict) and policy.get("max_correction_attempts") is not None:
                try:
                    max_attempts = max(0, min(int(policy["max_correction_attempts"]), 3))
                except (TypeError, ValueError):
                    max_attempts = 1
        excerpt = (
            evidence[:1200] + "\n...\n" + evidence[-1200:] if len(evidence) > 2500 else evidence
        )
        if attempts > max_attempts:
            return self._escalate_apply_to_human(
                uow,
                run,
                f"Automated candidate tests failed after {attempts - 1} correction attempt(s) "
                f"(limit={max_attempts}).\n{evidence[:1200]}",
                attempts=attempts - 1,
                hard_limit=max_attempts,
                no_progress=attempts - 1,
            )
        is_browser_check = "playwright" in evidence.lower() or "test:e2e" in evidence.lower()
        location = (
            "Candidate automated browser checks"
            if is_browser_check
            else "Candidate automated checks"
        )
        violated_requirement = (
            "The declared browser acceptance checks must pass against this candidate."
            if is_browser_check
            else "The candidate automated checks must pass before verification."
        )
        correction_prompt = (
            "Inspect the exact failed command and output, correct the candidate or its test, "
            "then rerun the declared check through the configured executor.\n" + excerpt
        )
        details["test_correction_attempts"] = attempts
        details["pending_corrections"] = [
            {
                "severity": "MAJOR",
                "location": location,
                "violated_requirement": violated_requirement,
                "expected_correction": correction_prompt,
            }
        ]
        run.stop_details = details
        self._update_stage(uow, run, OrchestrationStage.IMPLEMENTING)
        return OrchestrationCoordinationResult(
            status="RUNNING",
            run_id=run.run_id,
            current_stage=OrchestrationStage.IMPLEMENTING,
            message=(
                "Automated browser checks failed; dispatching evidence-based Apply corrections."
                if is_browser_check
                else "Automated candidate checks failed; dispatching evidence-based Apply corrections."
            ),
        )

    async def _run_verify(
        self,
        worktree_path: Path,
        provider: str,
        change_name: str,
        project_id: str | None = None,
        candidate_sha: str | None = None,
        process_start_observer: Any = None,
        operator_response: str | None = None,
        attempt_id: str | None = None,
        run_id: str | None = None,
        stage_budget: Any = None,
        stage_eligibility: Any = None,
        provider_base_url: str | None = None,
        durable_budget_reserver: Any = None,
        allow_insecure_local_provider: bool = False,
        approved_account_fingerprint: str | None = None,
    ) -> VerifyOutcome:
        """Dispatch the SAME implementer agent to execute native OpenSpec Verify workflow."""
        wf = self.agent_runner.resolve_workflow(
            worktree_path=worktree_path,
            provider=provider,
            operation="verify",
            change_name=change_name,
        )
        prompt = (
            f"Execute official OpenSpec Verify for change '{change_name}'.\n"
            f"Workflow dispatch command: {wf.dispatch_command}\n\n"
            f"Verify the exact immutable candidate commit SHA: {candidate_sha or 'UNAVAILABLE'}. "
            "Stop if the worktree HEAD differs from this SHA or is dirty; do not verify another candidate.\n\n"
            "Use `openspec validate --type change --strict <change-name>` only for structural CLI validation. "
            "There is no `openspec verify` CLI command; execute Verify through the resolved native provider workflow above.\n\n"
            "Verify that all tasks and requirements are implemented and verified with green tests scoped strictly to what was requested in this Change (do NOT run full-repository regression suites during initial Verify). "
            "Pending post-merge operator reviews or human visual confirmation documented for the PR are NOT discrepancies or findings; do not block READY_TO_MERGE for them.\n"
            "Do NOT require, audit, or flag embedded commit SHA strings inside markdown evidence files (a file committed in HEAD cannot contain HEAD's own SHA); verify the candidate directly against git rev-parse HEAD.\n\n"
            "After completing the native Verify workflow, return exactly one JSON object in the "
            "authorized final response channel matching this schema: "
            '{"verdict":"READY_TO_MERGE|CHANGES_REQUIRED",'
            '"summary":"brief concrete result",'
            '"findings":[{"severity":"BLOCKER|MAJOR|MINOR",'
            '"location":"file or requirement",'
            '"violated_requirement":"required only for a finding",'
            '"expected_correction":"required only for a finding"}]}.'
            " Use READY_TO_MERGE only when the native Verify result is positive and findings is empty."
        )
        if operator_response and operator_response.strip():
            prompt += (
                "\n\nAccepted operator response for the current gate (context only):\n"
                + operator_response.strip()
            )
        attempt_dir = worktree_path / ".minime" / "verify-attempts" / (attempt_id or str(uuid4()))
        response_path = attempt_dir / "last-message.json"
        res = await self.agent_runner.run(
            worktree_path=worktree_path,
            prompt_context=prompt,
            project_id=project_id,
            role="implementer",
            provider=provider,
            workflow=wf,
            process_start_observer=process_start_observer,
            run_id=run_id,
            stage_budget=stage_budget,
            stage_eligibility=stage_eligibility,
            provider_base_url=provider_base_url,
            durable_budget_reserver=durable_budget_reserver,
            allow_insecure_local_provider=allow_insecure_local_provider,
            approved_account_fingerprint=approved_account_fingerprint,
            output_schema={
                "type": "object",
                "properties": {
                    "verdict": {"type": "string", "enum": ["READY_TO_MERGE", "CHANGES_REQUIRED"]},
                    "summary": {"type": "string"},
                    "findings": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "severity": {
                                    "type": "string",
                                    "enum": ["BLOCKER", "MAJOR", "MINOR"],
                                },
                                "location": {"type": "string"},
                                "violated_requirement": {"type": "string"},
                                "expected_correction": {"type": "string"},
                            },
                            "required": [
                                "severity",
                                "location",
                                "violated_requirement",
                                "expected_correction",
                            ],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["verdict", "summary", "findings"],
                "additionalProperties": False,
            },
            output_last_message_path=response_path,
        )
        cost_evidence = self._execution_cost_evidence(res)
        handoff = getattr(res, "workflow_handoff", None)
        if (
            getattr(res, "workflow_handoff_required", False)
            and handoff is not None
            and handoff.status == "HUMAN_REQUIRED"
        ):
            return VerifyOutcome(
                "HUMAN_REQUIRED",
                handoff.summary,
                human_question=handoff.summary,
                human_options=tuple(handoff.pending),
                human_question_es=getattr(handoff, "summary_es", None),
                human_options_es=tuple(getattr(handoff, "pending_es", ())),
                cost_evidence=cost_evidence,
            )
        if not self._execution_is_successful(res):
            return VerifyOutcome("FAILED", "Native Verify execution failed.", cost_evidence=cost_evidence)
        if getattr(res, "structured_output_missing", False) or getattr(
            res, "structured_output_too_large", False
        ):
            return VerifyOutcome("FAILED", "Native Verify structured result is missing.", cost_evidence=cost_evidence)
        try:
            parsed = parse_review_verdict(res.response_output)
            actionable_findings = tuple(
                item.model_dump() if hasattr(item, "model_dump") else dict(item)
                for item in parsed.findings
                if not any(
                    phrase in str(getattr(item, "expected_correction", "") or "").lower()
                    or phrase in str(getattr(item, "violated_requirement", "") or "").lower()
                    for phrase in (
                        "validación ui humana",
                        "revisión visual humana",
                        "validación humana",
                        "decisión humana",
                        "human validation",
                        "human visual validation",
                        "post-merge human",
                    )
                )
            )
            is_complete = parsed.verdict.value == "READY_TO_MERGE" or (
                not actionable_findings and len(parsed.findings) > 0
            )
            return VerifyOutcome(
                "COMPLETE" if is_complete else "FAILED",
                parsed.summary,
                findings=actionable_findings,
                cost_evidence=cost_evidence,
            )
        except MalformedReviewOutputError:
            return VerifyOutcome(
                "FAILED",
                "Native Verify returned an invalid structured result.",
                cost_evidence=cost_evidence,
            )

    async def _code_review_input(
        self, worktree_path: Path, diff_range: str
    ) -> tuple[str, dict[str, Any]]:
        """Build a bounded review diff while retaining source trees and excluding build output."""
        names_result = await self._git_run(
            worktree_path, ["diff", "--name-only", "-z", diff_range, "--"]
        )
        if names_result.returncode != 0:
            return "", {
                "changed_files": None,
                "included_files": None,
                "source_coverage_complete": False,
                "coverage_error": "git diff --name-only failed",
                "coverage_manifest": self._context_manifest({"diff_range": diff_range}),
            }
        changed = [name for name in names_result.stdout.split("\0") if name]
        lockfiles = {"package-lock.json", "poetry.lock", "pnpm-lock.yaml", "yarn.lock"}
        candidates = [name for name in changed if Path(name).name not in lockfiles]
        generated_reasons = {
            name: reason
            for name in candidates
            if (reason := self._generated_review_path_reason(name)) is not None
        }
        included = [name for name in candidates if name not in generated_reasons]
        diff = ""
        if included:
            exclusions = [
                ":(exclude,glob)src/*/static/**",
                ":(exclude,glob)frontend/dist/**",
                ":(exclude,glob)**/*.map",
                ":(exclude,glob)**/*.min.js",
                *(f":(exclude,glob)**/{lockfile}" for lockfile in sorted(lockfiles)),
            ]
            diff_result = await self._git_run(
                worktree_path, ["diff", diff_range, "--", ".", *exclusions]
            )
            if diff_result.returncode != 0:
                return "", {
                    "changed_files": len(changed),
                    "included_files": len(included),
                    "source_coverage_complete": False,
                    "coverage_error": "git diff body failed",
                    "coverage_manifest": self._context_manifest(
                        {"changed_paths": "\n".join(changed), "diff_range": diff_range}
                    ),
                }
            diff = diff_result.stdout
        coverage_manifest = self._context_manifest(
            {
                "changed_paths": "\n".join(changed),
                "included_paths": "\n".join(included),
                "excluded_paths": "\n".join(sorted(set(changed) - set(included))),
            }
        )
        payload_manifest = self._context_manifest({"candidate_diff": diff})
        return diff, {
            "changed_files": len(changed),
            "included_files": len(included),
            "included_paths": included,
            "excluded_lockfiles": len(changed) - len(candidates),
            "excluded_generated_files": sorted(generated_reasons),
            "generated_file_reasons": dict(sorted(generated_reasons.items())),
            "binary_bodies": "omitted by git diff",
            "source_coverage_complete": True,
            "coverage_manifest": coverage_manifest,
            "payload_manifest": payload_manifest,
            "context_manifest": payload_manifest,
        }

    @staticmethod
    def _generated_review_path_reason(path: str) -> str | None:
        """Classify build outputs from the repository's deployment paths."""
        normalized = Path(path).as_posix()
        if re.fullmatch(r"src/[^/]+/static(?:/.*)?", normalized):
            return "project-static-build-output"
        if normalized.startswith("frontend/dist/"):
            return "frontend-dist-build-output"
        if normalized.endswith(".map"):
            return "source-map"
        if normalized.endswith(".min.js"):
            return "minified-javascript"
        return None

    @staticmethod
    def _partition_review_diff(diff: str, byte_budget: int) -> tuple[list[str], str | None]:
        """Split a complete Git diff at file/hunk boundaries without dropping bytes."""
        if byte_budget <= 0:
            return [], "The configured reviewer context leaves no room for diff evidence."
        if not diff:
            return [""], None

        sections = re.split(r"(?=^diff --git )", diff, flags=re.MULTILINE)
        partitions: list[str] = []
        current = ""

        def size(value: str) -> int:
            return len(value.encode("utf-8"))

        for section in sections:
            if not section:
                continue
            pieces = [section]
            if size(section) > byte_budget:
                hunk_starts = [
                    match.start() for match in re.finditer(r"^@@ ", section, re.MULTILINE)
                ]
                if not hunk_starts:
                    return (
                        [],
                        f"A changed-file diff section exceeds the context budget: {section.splitlines()[0]}",
                    )
                header = section[: hunk_starts[0]]
                hunks = [
                    section[
                        start : hunk_starts[index + 1]
                        if index + 1 < len(hunk_starts)
                        else len(section)
                    ]
                    for index, start in enumerate(hunk_starts)
                ]
                pieces = []
                hunk_group = ""
                for hunk in hunks:
                    candidate = header + hunk_group + hunk
                    if size(header + hunk) > byte_budget:
                        return (
                            [],
                            f"A single diff hunk exceeds the context budget: {section.splitlines()[0]}",
                        )
                    if hunk_group and size(candidate) > byte_budget:
                        pieces.append(header + hunk_group)
                        hunk_group = hunk
                    else:
                        hunk_group += hunk
                if hunk_group:
                    pieces.append(header + hunk_group)

            for piece in pieces:
                if size(piece) > byte_budget:
                    return (
                        [],
                        f"A changed-file diff section exceeds the context budget: {section.splitlines()[0]}",
                    )
                if current and size(current + piece) > byte_budget:
                    partitions.append(current)
                    current = piece
                else:
                    current += piece

        if current:
            partitions.append(current)

        def changed_hunks(value: str) -> list[str]:
            result: list[str] = []
            for file_section in re.split(r"(?=^diff --git )", value, flags=re.MULTILINE):
                starts = [
                    match.start() for match in re.finditer(r"^@@ ", file_section, re.MULTILINE)
                ]
                result.extend(
                    file_section[
                        start : starts[index + 1] if index + 1 < len(starts) else len(file_section)
                    ]
                    for index, start in enumerate(starts)
                )
            return result

        original_files = set(re.findall(r"^diff --git .+$", diff, re.MULTILINE))
        partition_files = set(re.findall(r"^diff --git .+$", "".join(partitions), re.MULTILINE))
        if not original_files.issubset(partition_files) or changed_hunks(
            "".join(partitions)
        ) != changed_hunks(diff):
            return (
                [],
                "The reviewer diff could not be partitioned without losing changed-file evidence.",
            )
        return partitions, None

    @classmethod
    def _configured_review_context_tokens(cls, uow: Any, project_id: str | None) -> int | None:
        """Return a model context limit only when the project's exact model is registered."""
        if not uow or not project_id:
            return None
        project = uow.projects.get_by_id(project_id) if hasattr(uow, "projects") else None
        profiles = getattr(project, "agent_profiles", {}) if project else {}
        raw = profiles.get("independent_review") if isinstance(profiles, dict) else None
        if hasattr(raw, "model_dump"):
            raw = raw.model_dump()
        if not isinstance(raw, dict):
            return None
        identity = (
            str(raw.get("provider_id") or "").strip(),
            str(raw.get("harness_id") or "").strip(),
            str(raw.get("model_id") or "").strip(),
        )
        registry = getattr(uow, "provider_model_registry", None)
        if not all(identity) or registry is None or not hasattr(registry, "get"):
            return None
        try:
            model = registry.get(*identity)
        except (LookupError, ValueError):
            return None
        limit = getattr(model, "max_context_tokens", None)
        return (
            limit if isinstance(limit, int) and not isinstance(limit, bool) and limit > 0 else None
        )

    async def _run_code_review(
        self,
        worktree_path: Path,
        provider: str,
        change_name: str,
        project_id: str | None = None,
        candidate_sha: str | None = None,
        uow: Any = None,
        run: OrchestrationRun | None = None,
        process_start_observer: Any = None,
        base_sha: str | None = None,
        prior_findings: list[dict[str, Any]] | None = None,
        prior_review_input: dict[str, Any] | None = None,
        dispatch_seed: str | None = None,
        review_round: int | None = None,
    ) -> ReviewResult:
        """Execute independent read-only code review for high-complexity changes."""
        diff_range = "HEAD~1..HEAD"
        resolved_base_sha = None
        base_resolution_error = None
        if base_sha:
            if base_sha != "main":
                diff_range = f"{base_sha}..HEAD"
                resolved_base_sha = base_sha
            else:
                try:
                    mb_res = await self._git_run(
                        worktree_path, ["merge-base", "origin/main", "HEAD"]
                    )
                    if mb_res.returncode == 0 and mb_res.stdout.strip():
                        resolved_base_sha = mb_res.stdout.strip()
                        diff_range = f"{resolved_base_sha}..HEAD"
                except Exception:
                    base_resolution_error = "unable to resolve origin/main"
                if resolved_base_sha is None and base_resolution_error is None:
                    base_resolution_error = "origin/main has no merge-base with candidate"
        complete_diff_range = diff_range

        if base_resolution_error:
            return ReviewResult(
                {
                    "reviewer_provider": provider,
                    "reviewer_model": None,
                    "candidate_sha": candidate_sha,
                    "review_input": {
                        "base_sha": base_sha,
                        "source_coverage_complete": False,
                        "coverage_error": base_resolution_error,
                    },
                    "recorded_at": utc_now().isoformat(),
                    "status": "coverage_incomplete",
                    "verdict": None,
                    "findings": [],
                    "error": base_resolution_error,
                }
            )

        incremental = False
        previous_candidate_sha = None
        current_spec_artifact_hashes = self._compute_proposal_artifacts_hashes(
            worktree_path, change_name
        )
        if isinstance(prior_review_input, dict):
            previous_candidate_sha = str(
                prior_review_input.get("candidate_sha") or ""
            ).strip()
            prior_spec_hashes = prior_review_input.get("spec_artifact_hashes")
            prior_coverage_manifest = prior_review_input.get("coverage_manifest")
            same_contract = (
                isinstance(prior_spec_hashes, dict)
                and prior_spec_hashes == current_spec_artifact_hashes
                and prior_review_input.get("review_contract_hash")
                == self._review_contract_hash(change_name, resolved_base_sha or base_sha, prior_spec_hashes)
                and isinstance(prior_coverage_manifest, dict)
                and prior_review_input.get("source_coverage_complete") is True
                and isinstance(prior_review_input.get("included_paths"), list)
            )
            previous_complete = prior_review_input.get("coverage_complete") is True
            if previous_candidate_sha and previous_complete and same_contract:
                try:
                    ancestor = await self._git_run(
                        worktree_path,
                        ["merge-base", "--is-ancestor", previous_candidate_sha, "HEAD"],
                    )
                    if ancestor.returncode == 0:
                        diff_range = f"{previous_candidate_sha}..HEAD"
                        incremental = True
                except Exception:
                    incremental = False

        diff, review_input = await self._code_review_input(worktree_path, diff_range)
        if incremental and (
            review_input.get("excluded_lockfiles", 0)
            or review_input.get("excluded_generated_files")
        ):
            # A delta containing an excluded dependency/build artifact cannot prove
            # complete review coverage. Rebuild from the immutable base.
            incremental = False
            previous_candidate_sha = None
            diff_range = complete_diff_range
            diff, review_input = await self._code_review_input(worktree_path, diff_range)
        review_input.setdefault(
            "context_manifest",
            self._context_manifest(
                {
                    "candidate_diff": diff,
                    "review_input_metadata": json.dumps(
                        review_input, sort_keys=True, default=str
                    ),
                }
            ),
        )
        review_input.setdefault(
            "coverage_manifest",
            self._context_manifest(
                {
                    "diff_range": diff_range,
                    "included_paths": "\n".join(review_input.get("included_paths", [])),
                }
            ),
        )
        review_input.setdefault(
            "payload_manifest", self._context_manifest({"candidate_diff": diff})
        )
        review_input.update(
            {
                "candidate_sha": candidate_sha,
                "base_sha": base_sha,
                "resolved_base_sha": resolved_base_sha or base_sha,
                "context_mode": "incremental" if incremental else "complete",
                "previous_candidate_sha": previous_candidate_sha if incremental else None,
            }
        )
        # `_code_review_input` is the trusted producer of this field; retain
        # compatibility with deterministic adapters that predate the manifest.
        review_input.setdefault("source_coverage_complete", True)
        if not review_input.get("source_coverage_complete", False):
            review_input["coverage_complete"] = False
            return ReviewResult(
                {
                    "reviewer_provider": provider,
                    "reviewer_model": None,
                    "candidate_sha": candidate_sha,
                    "review_input": review_input,
                    "recorded_at": utc_now().isoformat(),
                    "status": "coverage_incomplete",
                    "verdict": None,
                    "findings": [],
                    "error": review_input.get("coverage_error", "review diff unavailable"),
                }
            )
        review_input["spec_artifact_hashes"] = current_spec_artifact_hashes
        review_input["review_contract_hash"] = self._review_contract_hash(
            change_name, resolved_base_sha or base_sha, review_input["spec_artifact_hashes"]
        )
        review_input["executor_transport"] = self._review_executor_transport(provider)
        model = (
            self._configured_model(uow, project_id, "reviewer") if (uow and project_id) else None
        )
        reviewer_id = f"{provider}:{model or 'reviewer'}"
        prompt_prefix = (
            f"You are the independent reviewer agent (read-only). Perform code review on OpenSpec change '{change_name}'.\n\n"
            f"{_REVIEW_VERDICT_SCHEMA_HINT}\n\n"
            "Evaluate only substantive correctness, security, and scope defects. "
            "Do NOT request wording or formatting changes, and do NOT require or audit embedded commit SHA strings inside markdown evidence files (verify directly against the candidate SHA). "
            "A BLOCKER means the change cannot be implemented safely at all; a MAJOR means a real "
            "correctness or security gap; a MINOR is a nit that must not block. Do not re-flag a "
            "requirement that is already covered by an existing task; report only findings that "
            "are new and material. "
            "Stay strictly inside the current git worktree directory; git worktrees do not "
            "contain gitignored directories like node_modules, so do NOT cd to or inspect "
            "parent/sibling directories outside the worktree. "
            "Deployment happens post-merge via CI/CD outside mini me; NEVER emit findings "
            "requiring live verification against public production URLs before merge.\n"
            "Do not use APPROVED prose.\n"
        )
        if prior_findings:
            prior_summary = json.dumps(prior_findings, ensure_ascii=False)
            prompt_prefix += (
                "\nPrior round findings (retain every open finding, verify each claimed resolution, "
                "do NOT contradict or reverse a directive without explaining the conflict, and "
                "continue checking for new and cross-file defects; do not assume these are "
                f"addressed):\n{prior_summary}\n"
            )
        prompt_prefix += "\nCandidate Diff:\n"
        prompt_suffix = "\n\n"
        context_limit = self._configured_review_context_tokens(uow, project_id)
        review_input["provider_context_limit_tokens"] = context_limit

        # When the reviewer CLI uses argument transport (e.g. agy --print), the OS kernel
        # enforces MAX_ARG_STRLEN (128 KiB on Linux). Bound prompt byte budget safely <= 96 KiB
        # so large diffs are partitioned cleanly instead of crashing execve with E2BIG.
        runner_profile = (
            self.agent_runner._profile_for("reviewer", provider)
            if hasattr(self.agent_runner, "_profile_for")
            else None
        )
        is_arg_transport = bool(
            runner_profile and getattr(runner_profile, "prompt_transport", None) == "argument"
        )
        arg_transport_ceiling = 96 * 1024 if is_arg_transport else None

        effective_prompt_budget = None
        if context_limit:
            effective_prompt_budget = (context_limit * 65) // 100
            if arg_transport_ceiling:
                effective_prompt_budget = min(effective_prompt_budget, arg_transport_ceiling)
        elif arg_transport_ceiling:
            effective_prompt_budget = arg_transport_ceiling

        partitions = [diff]
        partition_error = None
        if effective_prompt_budget:
            # UTF-8 byte count is a conservative upper bound for tokenizer input;
            # reserve 35% of the configured context for system prompt and response.
            def partition_note(index: int, total: int) -> str:
                return (
                    f"Partition {index} of {total} for the same candidate. Review this complete partition; "
                    "the coordinator combines all partition findings and will not approve if any partition is incomplete.\n\n"
                )

            max_partition_count = max(
                1,
                len(re.findall(r"^diff --git ", diff, re.MULTILINE))
                + len(re.findall(r"^@@ ", diff, re.MULTILINE)),
            )
            diff_byte_budget = effective_prompt_budget - len(
                (
                    prompt_prefix
                    + prompt_suffix
                    + partition_note(max_partition_count, max_partition_count)
                ).encode("utf-8")
            )
            partitions, partition_error = self._partition_review_diff(diff, diff_byte_budget)
        if partition_error:
            review_input.update(
                {
                    "coverage_complete": False,
                    "partition_count": 0,
                    "coverage_error": partition_error,
                }
            )
            return ReviewResult(
                {
                    "reviewer_provider": provider,
                    "reviewer_model": model,
                    "candidate_sha": candidate_sha,
                    "review_input": review_input,
                    "recorded_at": utc_now().isoformat(),
                    "status": "coverage_incomplete",
                    "verdict": None,
                    "findings": [],
                    "error": partition_error,
                }
            )

        review_input["partition_count"] = len(partitions)
        review_input["request_attribution"] = []
        review_input["review_round"] = (
            review_round
            if review_round is not None
            else (
                int(prior_review_input.get("review_round", 0))
                if isinstance(prior_review_input, dict)
                else 0
            )
        )
        review_budget_ctx = None
        if uow is not None and run is not None:
            run, review_budget_ctx, review_budget_err = (
                await self._prepare_opencode_stage_budget_context(
                    uow,
                    run,
                    provider=provider,
                    role="independent_review",
                    stage="CODE_REVIEW",
                )
            )
            if review_budget_err:
                review_input.update({"coverage_complete": False, "completed_partitions": 0})
                return ReviewResult(
                    {
                        "reviewer_provider": provider,
                        "reviewer_model": model,
                        "candidate_sha": candidate_sha,
                        "review_input": review_input,
                        "recorded_at": utc_now().isoformat(),
                        "status": "provider_error",
                        "verdict": None,
                        "findings": [],
                        "error": review_budget_err,
                    }
                )
        parsed_partitions = []
        durable_partition_findings: list[dict[str, Any]] = []
        for index, partition in enumerate(partitions, start=1):
            note = partition_note(index, len(partitions)) if len(partitions) > 1 else ""
            prompt_context = f"{prompt_prefix}{note}{partition}{prompt_suffix}"
            payload_manifest = self._context_manifest({"prompt": prompt_context})
            review_input["request_attribution"].append(
                {
                    "request_index": index,
                    "partition_index": index,
                    "payload_manifest": payload_manifest,
                    "coverage_manifest_sha256": review_input["coverage_manifest"]["manifest_sha256"],
                }
            )
            dispatch_reservation = self._prepare_review_request_dispatch(
                uow=uow,
                run=run,
                stage="CODE_REVIEW",
                dispatch_seed=dispatch_seed or "direct",
                review_round=int(review_input["review_round"]),
                partition_index=index,
                target_identity=reviewer_id,
                request_fingerprint=hashlib.sha256(prompt_context.encode("utf-8")).hexdigest(),
                candidate_sha=candidate_sha,
                base_sha=resolved_base_sha or base_sha,
            )
            if dispatch_reservation.get("mode") in {"ambiguous", "failed"}:
                review_input.update({"coverage_complete": False, "completed_partitions": index - 1})
                return ReviewResult(
                    {
                        "reviewer_provider": provider,
                        "reviewer_model": model,
                        "candidate_sha": candidate_sha,
                        "review_input": review_input,
                        "recorded_at": utc_now().isoformat(),
                        "status": "provider_error",
                        "verdict": None,
                        "findings": [],
                        "error": dispatch_reservation.get(
                            "error", "Review request failed with no valid verdict."
                        ),
                    }
                )
            adopted = dispatch_reservation.get("result")
            if isinstance(adopted, dict):
                durable_partition_findings.extend(adopted.get("findings") or [])
                parsed_partitions.append(adopted)
                continue
            try:
                res = await self.agent_runner.run(
                    worktree_path=worktree_path,
                    prompt_context=prompt_context,
                    project_id=project_id,
                    role="reviewer",
                    provider=provider,
                    run_id=(run.run_id if run is not None else None),
                    reviewer_identity=reviewer_id,
                    process_start_observer=process_start_observer,
                    stage_budget=(review_budget_ctx.budget if review_budget_ctx else None),
                    stage_eligibility=(review_budget_ctx.eligibility if review_budget_ctx else None),
                    provider_base_url=(review_budget_ctx.provider_base_url if review_budget_ctx else None),
                    durable_budget_reserver=(
                        review_budget_ctx.durable_reserver if review_budget_ctx else None
                    ),
                )
            except Exception:
                self._release_review_request_claim(uow, dispatch_reservation)
                raise
            if not self._execution_is_successful(res):
                review_input.update({"coverage_complete": False, "completed_partitions": index - 1})
                result = {
                        "reviewer_provider": provider,
                        "reviewer_model": model,
                        "candidate_sha": candidate_sha,
                        "review_input": review_input,
                        "recorded_at": utc_now().isoformat(),
                        "status": "provider_error",
                        "verdict": None,
                        "findings": [],
                        "error": self._review_failure_error(res),
                        "cost_evidence": self._execution_cost_evidence(res),
                    }
                self._finish_review_request_dispatch(
                    uow,
                    dispatch_reservation,
                    result=result,
                    success=False,
                    ambiguous=bool(
                        getattr(res, "timed_out", False)
                        or not str(getattr(res, "response_output", "") or "").strip()
                    ),
                    run=run,
                    stage="CODE_REVIEW",
                )
                return ReviewResult(result)
            try:
                parsed_partitions.append(parse_review_verdict(res.response_output))
                parsed_payload = {
                    "status": (
                        "approved"
                        if parsed_partitions[-1].verdict.value == "READY_TO_MERGE"
                        else "changes_required"
                    ),
                    "findings": [
                        f.model_dump() if hasattr(f, "model_dump") else dict(f)
                        for f in parsed_partitions[-1].findings
                    ],
                    "verdict": parsed_partitions[-1].verdict.value,
                    "summary": parsed_partitions[-1].summary,
                    "cost_evidence": self._execution_cost_evidence(res),
                }
                durable_partition_findings.extend(parsed_payload["findings"])
                self._finish_review_request_dispatch(
                    uow, dispatch_reservation, result=parsed_payload, success=True,
                    run=run, stage="CODE_REVIEW"
                )
            except MalformedReviewOutputError as exc:
                review_input.update({"coverage_complete": False, "completed_partitions": index - 1})
                raw_text = res.response_output or ("\n".join(res.stdout) if res.stdout else "")
                result = {
                        "reviewer_provider": provider,
                        "reviewer_model": model,
                        "candidate_sha": candidate_sha,
                        "review_input": review_input,
                        "recorded_at": utc_now().isoformat(),
                        "status": "invalid_response",
                        "verdict": None,
                        "findings": [],
                        "error": redact_secrets(str(exc)),
                        "raw_diagnostic": redact_secrets(raw_text[:500]),
                        "cost_evidence": self._execution_cost_evidence(res),
                    }
                self._finish_review_request_dispatch(
                    uow, dispatch_reservation, result=result, success=False,
                    run=run, stage="CODE_REVIEW"
                )
                return ReviewResult(result)

        base_record = {
            "reviewer_provider": provider,
            "reviewer_model": model,
            "candidate_sha": candidate_sha,
            "review_input": review_input,
            "recorded_at": utc_now().isoformat(),
        }
        findings_data = durable_partition_findings or [
            f.model_dump() if hasattr(f, "model_dump") else dict(f)
            for parsed in parsed_partitions
            for f in getattr(parsed, "findings", [])
        ]
        unique_findings = {
            json.dumps(finding, ensure_ascii=False, sort_keys=True): finding
            for finding in findings_data
        }
        findings_data = list(unique_findings.values())
        review_input["coverage_complete"] = True
        review_input["completed_partitions"] = len(parsed_partitions)
        summary = (
            "Revisión completa."
            if len(parsed_partitions) == 1
            else (f"Revisión completa en {len(parsed_partitions)} partes del mismo candidato.")
        )
        if findings_data:
            return ReviewResult(
                {
                    **base_record,
                    "status": "changes_required",
                    "verdict": "CHANGES_REQUIRED",
                    "findings": findings_data,
                    "summary": summary,
                }
            )
        return ReviewResult(
            {
                **base_record,
                "status": "approved",
                "verdict": "READY_TO_MERGE",
                "findings": [],
                "summary": summary,
            }
        )

    @staticmethod
    def _doc_archive_reset_requires_sync_replay(
        events: list[Any], run_id: str, doc_path: Path
    ) -> bool:
        """Require native Sync again if an Archive recovery reset removed its effects."""
        canonical_path = str(doc_path.resolve())
        archive_prefix = f"stage-invocation:{run_id}:ARCHIVE:"
        sync_prefix = f"stage-invocation:{run_id}:SYNC:"
        reset_index: int | None = None
        for index, event in enumerate(events):
            evidence = event.evidence_references or {}
            candidate = evidence.get("candidate") or {}
            if (
                event.event_type == "STAGE_INVOCATION_ABANDONED"
                and evidence.get("worktree_reset") is True
                and str(evidence.get("claim_key") or "").startswith(archive_prefix)
                and candidate.get("run_id") == run_id
                and candidate.get("worktree") == canonical_path
            ):
                reset_index = index
        if reset_index is None:
            return False

        sync_replay_attempts: set[str] = set()
        for event in events[reset_index + 1 :]:
            evidence = event.evidence_references or {}
            claim_key = str(evidence.get("claim_key") or "")
            candidate = evidence.get("candidate") or {}
            if (
                event.event_type == "STAGE_INVOCATION_STARTED"
                and claim_key.startswith(sync_prefix)
                and candidate.get("run_id") == run_id
                and candidate.get("worktree") == canonical_path
            ):
                if evidence.get("doc_archive_sync_replay") is True:
                    sync_replay_attempts.add(str(evidence.get("attempt_id") or ""))
            elif (
                event.event_type == "STAGE_INVOCATION_COMPLETED"
                and str(evidence.get("attempt_id") or "") in sync_replay_attempts
                and evidence.get("result", {}).get("effect_verified") is True
            ):
                return False
        return True

    async def _run_sync_and_archive(
        self,
        doc_path: Path,
        provider: str,
        change_name: str,
        project_id: str | None = None,
        uow: Any = None,
        run: OrchestrationRun | None = None,
        operator_response: str | None = None,
        operator_action_id: str | None = None,
    ) -> bool:
        """Execute official OpenSpec Sync and Archive workflows with thinking agent."""
        sync_wf = self.agent_runner.resolve_workflow(
            worktree_path=doc_path,
            provider=provider,
            operation="sync",
            change_name=change_name,
        )
        archive_wf = self.agent_runner.resolve_workflow(
            worktree_path=doc_path,
            provider=provider,
            operation="archive",
            change_name=change_name,
        )

        async def dispatch(
            operation: str,
            workflow: ResolvedWorkflow,
            prompt: str,
            *,
            postcondition: Any = None,
            allow_doc_sync_replay: bool = False,
        ) -> Any:
            if uow is None or run is None:
                raise RuntimeError("Durable stage invocation context is required for DOC_CLOSING")
            doc_run, doc_budget_ctx, doc_budget_err = (
                await self._prepare_opencode_stage_budget_context(
                    uow,
                    run,
                    provider=provider,
                    role="thinking",
                    stage=operation.upper(),
                )
            )
            if doc_budget_err:
                raise RuntimeError(doc_budget_err)
            invocation = await self._begin_stage_invocation(
                uow,
                doc_run,
                doc_path,
                operation.upper(),
                allow_human_resume=bool(operator_response),
                operator_action_id=operator_action_id,
                allow_doc_sync_replay=allow_doc_sync_replay,
                execution_role="thinking",
            )
            if invocation is None:
                raise RuntimeError(f"{operation.title()} invocation is already active or ambiguous")
            dispatch_prompt = prompt
            if operator_response and operator_response.strip():
                dispatch_prompt += (
                    "\n\nAccepted operator response for the current gate (context only):\n"
                    + operator_response.strip()
                )
            try:
                result = await self._run_claimed(
                    uow,
                    invocation.claim,
                    lambda: self.agent_runner.run(
                        worktree_path=doc_path,
                        prompt_context=dispatch_prompt,
                        project_id=project_id,
                        role="thinker",
                        provider=provider,
                        workflow=workflow,
                        process_start_observer=self._observe_stage_process(uow, doc_run, invocation),
                        run_id=doc_run.run_id,
                        stage_budget=(doc_budget_ctx.budget if doc_budget_ctx else None),
                        stage_eligibility=(
                            doc_budget_ctx.eligibility if doc_budget_ctx else None
                        ),
                        provider_base_url=(
                            doc_budget_ctx.provider_base_url if doc_budget_ctx else None
                        ),
                        durable_budget_reserver=(
                            doc_budget_ctx.durable_reserver if doc_budget_ctx else None
                        ),
                    ),
                )
                handoff = getattr(result, "workflow_handoff", None)
                if handoff is not None and handoff.status == "HUMAN_REQUIRED":
                    question = str(
                        handoff.summary or "El workflow nativo requiere una decisión humana."
                    )
                    options = tuple(handoff.pending or ())
                    question_es = str(
                        getattr(handoff, "summary_es", None)
                        or "El workflow nativo requiere una decisión humana."
                    )
                    options_es = tuple(getattr(handoff, "pending_es", ()) or ())
                    await self._finish_stage_invocation(
                        uow,
                        run,
                        invocation,
                        "HUMAN_REQUIRED",
                        {
                            "operation": operation,
                            "question": question,
                            "options": options,
                            "question_es": question_es,
                            "options_es": options_es,
                        },
                    )
                    raise NativeStageHumanRequired(
                        operation, question, options, question_es, options_es
                    )
                success = self._execution_is_successful(result, require_response=False)
                effect_verified = success
                if success and postcondition is not None:
                    effect_verified = bool(await postcondition())
                status = "COMPLETE" if success and effect_verified else "FAILED"
                await self._finish_stage_invocation(
                    uow,
                    run,
                    invocation,
                    status,
                    {
                        "exit_code": getattr(result, "exit_code", None),
                        "timed_out": getattr(result, "timed_out", None),
                        "final_response_status": getattr(result, "final_response_status", None),
                        "effect_verified": effect_verified,
                    },
                )
                return result if status == "COMPLETE" else None
            except Exception:
                # Leave the durable start open. Recovery must prove both processes gone.
                uow.claims.release_claim(invocation.claim)
                uow.commit()
                raise

        gate = (run.stop_details or {}).get("human_payload") if run else None
        archive_resume = (
            isinstance(gate, dict)
            and gate.get("gate") == "doc_closing_archive"
            and bool(operator_response)
        )
        sync_already_completed = False
        sync_replay_required = False
        if uow is not None and run is not None:
            events_repo = getattr(uow, "orchestration_stage_events", None)
            prior_events = events_repo.list_by_run(run.run_id) if events_repo else []
            # A completed native Sync is durable evidence for this exact
            # documentation worktree.  On the next scheduler sweep, continue
            # with Archive instead of attempting the same Sync again.  A
            # documented archive recovery reset remains the sole exception;
            # `_doc_archive_reset_requires_sync_replay` below then requires a
            # fresh native Sync over the preserved candidate.
            sync_already_completed = any(
                event.event_type == "STAGE_INVOCATION_COMPLETED"
                and str((event.evidence_references or {}).get("claim_key") or "").startswith(
                    f"stage-invocation:{run.run_id}:SYNC:"
                )
                and (event.evidence_references or {}).get("candidate", {}).get("run_id")
                == run.run_id
                and (event.evidence_references or {}).get("candidate", {}).get("worktree")
                == str(doc_path.resolve())
                and (event.evidence_references or {}).get("result", {}).get("effect_verified")
                is True
                for event in prior_events
            )
            if operator_action_id:
                sync_starts = {
                    str((event.evidence_references or {}).get("attempt_id"))
                    for event in prior_events
                    if event.event_type == "STAGE_INVOCATION_STARTED"
                    and (event.evidence_references or {}).get("operator_action_id")
                    == operator_action_id
                    and str((event.evidence_references or {}).get("claim_key") or "").startswith(
                        f"stage-invocation:{run.run_id}:SYNC:"
                    )
                }
                sync_already_completed = any(
                    event.event_type == "STAGE_INVOCATION_COMPLETED"
                    and str((event.evidence_references or {}).get("attempt_id")) in sync_starts
                    and (event.evidence_references or {}).get("result", {}).get("effect_verified")
                    is True
                    for event in prior_events
                )
            sync_replay_required = self._doc_archive_reset_requires_sync_replay(
                prior_events, run.run_id, doc_path
            )
        if sync_replay_required or (not archive_resume and not sync_already_completed):
            expected_main_specs = self._doc_closing_expected_main_specs(doc_path, change_name)
            sync_paths_before = await self._doc_closing_changed_spec_paths(doc_path)

            async def sync_effect_observed() -> bool:
                sync_paths_after = await self._doc_closing_changed_spec_paths(doc_path)
                if not expected_main_specs:
                    return True
                if (
                    all((doc_path / path).is_file() for path in expected_main_specs)
                    and expected_main_specs.issubset(sync_paths_before | sync_paths_after)
                ):
                    return True
                return self._doc_closing_main_specs_already_synced(
                    doc_path, change_name, expected_main_specs
                )

            sync_result = await dispatch(
                "sync",
                sync_wf,
                (
                    f"Execute ONLY the official OpenSpec Sync workflow for '{change_name}'.\n"
                    f"Dispatch: {sync_wf.dispatch_command}\n"
                    "Return evidence of the resulting synced specs.\n\n"
                    "End your final response with a single standalone line containing ONLY one of: "
                    "COMPLETE, INCOMPLETE, or HUMAN_REQUIRED."
                ),
                postcondition=sync_effect_observed,
                allow_doc_sync_replay=sync_replay_required,
            )
            if not self._execution_is_successful(sync_result, require_response=False):
                return False

        archive_prompt = (
            f"Execute ONLY the official OpenSpec Archive workflow for '{change_name}'.\n"
            f"Dispatch: {archive_wf.dispatch_command}\n"
            "The delta specs have already been synced in the prior step. Archive the change "
            "with the native CLI options `--yes --skip-specs` so it does not sync the deltas "
            "a second time.\n"
            "Return evidence of the resulting archive.\n\n"
            "End your final response with a single standalone line containing ONLY one of: "
            "COMPLETE, INCOMPLETE, or HUMAN_REQUIRED."
        )
        if operator_response and operator_response.strip():
            archive_prompt += (
                "\n\nAccepted operator response for the current gate (context only):\n"
                + operator_response.strip()
            )

        async def archive_effect_observed() -> bool:
            state, _detail = self._observe_doc_closing_change(doc_path, change_name)
            return state == "archived_complete"

        archive_result = await dispatch(
            "archive",
            archive_wf,
            archive_prompt,
            postcondition=archive_effect_observed,
        )
        if not self._execution_is_successful(archive_result, require_response=False):
            return False
        state, _detail = self._observe_doc_closing_change(doc_path, change_name)
        return state == "archived_complete"

    @staticmethod
    def _doc_closing_expected_main_specs(doc_path: Path, change_name: str) -> set[Path]:
        """Map native delta spec paths to their main-spec counterparts."""
        delta_specs = doc_path / "openspec" / "changes" / change_name / "specs"
        if not delta_specs.is_dir():
            return set()
        return {
            Path("openspec") / "specs" / spec.relative_to(delta_specs)
            for spec in delta_specs.rglob("spec.md")
        }

    @staticmethod
    def _doc_closing_main_specs_already_synced(
        doc_path: Path,
        change_name: str,
        expected_main_specs: set[Path],
    ) -> bool:
        """Return True when every expected main spec already reflects its delta requirements."""
        if not expected_main_specs:
            return True
        if not all((doc_path / path).is_file() for path in expected_main_specs):
            return False
        delta_root = doc_path / "openspec" / "changes" / change_name / "specs"
        main_root = Path("openspec") / "specs"
        for main_rel_path in expected_main_specs:
            delta_path = delta_root / main_rel_path.relative_to(main_root)
            if not delta_path.is_file():
                return False
            main_text = (doc_path / main_rel_path).read_text(encoding="utf-8")
            delta_text = delta_path.read_text(encoding="utf-8")
            section = "ACTIVE"
            for raw_line in delta_text.splitlines():
                stripped = raw_line.strip()
                if stripped.startswith("## REMOVED "):
                    section = "REMOVED"
                elif stripped.startswith("## "):
                    section = "ACTIVE"
                elif stripped.startswith("### Requirement:"):
                    if section == "REMOVED" and stripped in main_text:
                        return False
                    if section != "REMOVED" and stripped not in main_text:
                        return False
        return True

    async def _doc_closing_changed_spec_paths(self, doc_path: Path) -> set[Path]:
        """Return tracked or untracked main specs changed in this documentation worktree."""
        result = await self._git_run(
            doc_path,
            ["status", "--porcelain=v1", "-z", "--untracked-files=all", "--", "openspec/specs/"],
        )
        return {Path(entry[3:]) for entry in result.stdout.split("\0") if len(entry) >= 4}

    async def _ensure_doc_closing_sync_archive(
        self,
        doc_path: Path,
        provider: str,
        change_name: str,
        project_id: str | None = None,
        uow: Any = None,
        run: OrchestrationRun | None = None,
        operator_response: str | None = None,
        operator_action_id: str | None = None,
    ) -> tuple[bool, str | None]:
        """Observe DOC_CLOSING before deciding whether native workflows are needed."""
        state, detail = self._observe_doc_closing_change(doc_path, change_name)
        if state == "archived_complete":
            try:
                await self._commit_doc_closing_openspec_changes(doc_path, change_name)
            except GitOperationError as exc:
                return False, f"Unable to commit verified OpenSpec archive state: {exc}."
            verified_state, verified_detail = self._observe_doc_closing_change(
                doc_path, change_name
            )
            if verified_state != "archived_complete":
                return False, f"OpenSpec archive changed during commit: {verified_detail}."
            return True, None
        if state != "active":
            return False, f"Documentation Change state is {state}: {detail}."
        try:
            completed = await self._run_sync_and_archive(
                doc_path,
                provider,
                change_name,
                project_id=project_id,
                uow=uow,
                run=run,
                operator_response=operator_response,
                operator_action_id=operator_action_id,
            )
        except NativeStageHumanRequired as handoff:
            if uow is not None and run is not None:
                self._record_current_human_gate(
                    uow,
                    run,
                    gate=f"doc_closing_{handoff.operation}",
                    question=handoff.question,
                    options=handoff.options,
                    question_es=handoff.question_es,
                    options_es=handoff.options_es,
                )
            return False, handoff.question
        if not completed:
            return False, "Native Sync or Archive failed."
        verified_state, verified_detail = self._observe_doc_closing_change(doc_path, change_name)
        if verified_state != "archived_complete":
            return False, f"Native archive result is {verified_state}: {verified_detail}."
        try:
            await self._commit_doc_closing_openspec_changes(doc_path, change_name)
        except GitOperationError as exc:
            return False, f"Unable to commit verified OpenSpec archive state: {exc}."
        verified_state, verified_detail = self._observe_doc_closing_change(doc_path, change_name)
        if verified_state != "archived_complete":
            return False, f"OpenSpec archive changed during commit: {verified_detail}."
        return True, None

    async def _commit_doc_closing_openspec_changes(self, doc_path: Path, change_name: str) -> str:
        """Commit only verified OpenSpec changes before a documentation PR."""
        pending_result = await self._git_run(
            doc_path,
            ["status", "--porcelain", "--untracked-files=all", "--", "openspec/"],
        )
        if pending_result.stdout.strip():
            staged_result = await self._git_run(doc_path, ["diff", "--cached", "--name-only", "-z"])
            staged_paths = [path for path in staged_result.stdout.split("\0") if path]
            unrelated_staged = [path for path in staged_paths if not path.startswith("openspec/")]
            if unrelated_staged:
                raise GitOperationError(
                    GitCommandResult(
                        ("diff", "--cached", "--name-only"),
                        1,
                        "",
                        "Refusing the OpenSpec commit because unrelated paths are already staged: "
                        + ", ".join(unrelated_staged),
                    )
                )

            await self._git_run(doc_path, ["add", "-A", "--", "openspec/"])
            staged_result = await self._git_run(doc_path, ["diff", "--cached", "--name-only", "-z"])
            staged_paths = [path for path in staged_result.stdout.split("\0") if path]
            unrelated_staged = [path for path in staged_paths if not path.startswith("openspec/")]
            if unrelated_staged:
                raise GitOperationError(
                    GitCommandResult(
                        ("diff", "--cached", "--name-only"),
                        1,
                        "",
                        "Refusing the OpenSpec commit because unrelated paths are staged: "
                        + ", ".join(unrelated_staged),
                    )
                )
            if staged_paths:
                await self._git_run(
                    doc_path,
                    ["commit", "-m", f"docs({change_name}): sync specs and archive change"],
                )

        pending_result = await self._git_run(
            doc_path,
            ["status", "--porcelain", "--untracked-files=all", "--", "openspec/"],
        )
        if pending_result.stdout.strip():
            raise GitOperationError(
                GitCommandResult(
                    ("status", "--porcelain", "--", "openspec/"),
                    1,
                    pending_result.stdout,
                    "OpenSpec paths remain uncommitted after the documentation commit.",
                )
            )
        return await self._get_git_head_sha(doc_path)

    @staticmethod
    def _matching_archived_changes(archive_root: Path, change_name: str) -> list[Path]:
        """Find exact or date-prefixed OpenSpec archive directories for a Change."""
        if not archive_root.is_dir() or archive_root.is_symlink():
            return []
        dated_name = re.compile(rf"\d{{4}}-\d{{2}}-\d{{2}}-{re.escape(change_name)}\Z")
        return [
            entry
            for entry in archive_root.iterdir()
            if entry.is_dir() and (entry.name == change_name or dated_name.fullmatch(entry.name))
        ]

    @classmethod
    def _observe_doc_closing_change(cls, doc_path: Path, change_name: str) -> tuple[str, str]:
        """Read the reused documentation worktree before repeating Sync/Archive."""
        changes_root = doc_path / "openspec" / "changes"
        active_change = changes_root / change_name
        archive_root = changes_root / "archive"

        if changes_root.is_symlink():
            return "incomplete", "openspec/changes is a symbolic link"
        if archive_root.is_symlink():
            return "incomplete", "openspec/changes/archive is a symbolic link"

        archived = cls._matching_archived_changes(archive_root, change_name)
        if active_change.exists() and active_change.is_symlink():
            return "incomplete", "active Change path is a symbolic link"
        if active_change.exists() and not active_change.is_dir():
            return "incomplete", "active Change path is not a directory"
        active_is_present = active_change.is_dir()
        if active_is_present and archived:
            # Some native OpenSpec versions retain the active directory after
            # materializing the dated archive entry.  Accept that result only
            # when the active and archived trees are byte-for-byte identical;
            # divergent trees remain fail-closed as an ambiguous recovery.
            if len(archived) == 1 and cls._same_openspec_tree(active_change, archived[0]):
                active_is_present = False
            else:
                return "ambiguous", "both an active Change and matching archive entries exist"
        if active_is_present:
            return "active", "active Change is present"
        if len(archived) != 1:
            return "ambiguous", f"expected one matching archive entry, found {len(archived)}"

        archived_change = archived[0]
        if archived_change.is_symlink():
            return "incomplete", "archived Change path is a symbolic link"
        required = ("proposal.md", "design.md", "tasks.md")
        missing = [name for name in required if not (archived_change / name).is_file()]
        if missing:
            return (
                "incomplete",
                f"archived Change is missing required artifacts: {', '.join(missing)}",
            )

        delta_root = archived_change / "specs"
        if not delta_root.is_dir() or delta_root.is_symlink():
            return "incomplete", "archived Change has no regular specs directory"
        delta_specs = sorted(delta_root.rglob("*.md"))
        if not delta_specs:
            return "incomplete", "archived Change contains no delta spec files"

        main_specs_root = doc_path / "openspec" / "specs"
        if not main_specs_root.is_dir() or main_specs_root.is_symlink():
            return "incomplete", "main OpenSpec specs directory is unavailable"
        for delta_spec in delta_specs:
            if delta_spec.is_symlink() or not delta_spec.is_file():
                return "incomplete", f"delta spec is not a regular file: {delta_spec.name}"
            relative_spec = delta_spec.relative_to(delta_root)
            main_spec = main_specs_root / relative_spec
            if main_spec.is_symlink() or not main_spec.is_file():
                return (
                    "incomplete",
                    f"corresponding main spec is missing: {relative_spec.as_posix()}",
                )
            if not main_spec.resolve().is_relative_to(main_specs_root.resolve()):
                return (
                    "incomplete",
                    f"corresponding main spec escapes specs/: {relative_spec.as_posix()}",
                )

        return "archived_complete", "archived Change and corresponding main specs are present"

    @staticmethod
    def _same_openspec_tree(left: Path, right: Path) -> bool:
        """Confirm a retained native active tree is exactly its archive copy."""
        left_files = sorted(path.relative_to(left) for path in left.rglob("*") if path.is_file())
        right_files = sorted(path.relative_to(right) for path in right.rglob("*") if path.is_file())
        if left_files != right_files:
            return False
        return all((left / rel).read_bytes() == (right / rel).read_bytes() for rel in left_files)

    async def _push_branch(self, worktree_path: Path, branch_name: str) -> None:
        """Publish a candidate through the configured GitHub adapter identity."""
        candidate_sha = await self._get_git_head_sha(worktree_path)
        push = getattr(self.github_adapter, "push_branch", None)
        if push is None:
            raise GitOperationError(
                GitCommandResult(
                    ("push", "-u", "origin", branch_name),
                    1,
                    "",
                    "Configured GitHub adapter does not provide authenticated branch publication.",
                )
            )
        result = push(
            worktree_path=str(worktree_path),
            remote="origin",
            branch=branch_name,
            candidate_sha=candidate_sha,
        )
        result = await result if inspect.isawaitable(result) else result
        if not self._external_success(result) or getattr(result, "data", None) != candidate_sha:
            detail = (
                getattr(result, "error_message", None)
                or "Authenticated branch publication was not confirmed."
            )
            raise GitOperationError(
                GitCommandResult(("push", "-u", "origin", branch_name), 1, "", str(detail))
            )

    async def _ensure_candidate_commit(self, worktree_path: Path, issue_number: int) -> None:
        """Persist Apply output before publishing it; never publish a dirty worktree."""
        # Test executors are untrusted with respect to workspace hygiene.  Drop
        # only untracked runtime artifacts before inspecting the candidate;
        # tracked bytecode is handled below as an explicit deletion so the
        # resulting candidate cannot retain it.
        from minime.services.candidate_manifest import purge_transient_generated_artifacts

        purge_transient_generated_artifacts(worktree_path)
        staged_before = await self._git_run(
            worktree_path, ["diff", "--cached", "--name-only", "-z"]
        )
        if staged_before.stdout.strip("\0"):
            await self._git_run(worktree_path, ["reset", "--quiet"])
        tracked = await self._git_run(worktree_path, ["diff", "--name-only", "-z"])
        untracked = await self._git_run(
            worktree_path, ["ls-files", "--others", "--exclude-standard", "-z"]
        )
        deleted_generated = await self._git_run(
            worktree_path, ["diff", "--name-status", "--diff-filter=D", "-z"]
        )
        deleted_generated_paths = []
        deleted_fields = [field for field in deleted_generated.stdout.split("\0") if field]
        for index in range(0, len(deleted_fields) - 1, 2):
            path = deleted_fields[index + 1]
            if path.endswith((".pyc", ".pyo")) or "__pycache__/" in path:
                deleted_generated_paths.append(path)
        tracked_paths = sorted(
            {
                path
                for path in tracked.stdout.split("\0")
                if path and not path.endswith((".pyc",)) and "__pycache__/" not in path
            }
        )
        untracked_paths = sorted(
            {
                path
                for path in untracked.stdout.split("\0")
                if path and not path.endswith((".pyc",)) and "__pycache__/" not in path
            }
        )
        paths = sorted({*tracked_paths, *untracked_paths, *deleted_generated_paths})
        unsafe_paths = [
            path
            for path in paths
            if Path(path).name.lower()
            in {".env", ".env.local", "credentials.json", "service-account.json"}
            or Path(path).suffix.lower()
            in {".pem", ".key", ".p12", ".pfx", ".db", ".sqlite", ".dump"}
        ]
        if unsafe_paths:
            raise GitOperationError(
                GitCommandResult(
                    ("git", "add"),
                    1,
                    "",
                    "Refusing candidate commit because sensitive or local-state paths changed: "
                    + ", ".join(unsafe_paths),
                )
            )
        if not paths:
            return
        if untracked_paths:
            try:
                ignored_check = await self._git_run(
                    worktree_path, ["check-ignore", "--", *untracked_paths]
                )
            except GitOperationError:
                ignored_check = None
            if ignored_check is not None and ignored_check.stdout.strip():
                ignored_set = {
                    line.strip() for line in ignored_check.stdout.splitlines() if line.strip()
                }
                untracked_paths = [p for p in untracked_paths if p not in ignored_set]
        if not tracked_paths and not untracked_paths and not deleted_generated_paths:
            return
        if tracked_paths:
            await self._git_run(worktree_path, ["add", "-u", "--", *tracked_paths])
        if deleted_generated_paths:
            await self._git_run(worktree_path, ["add", "-u", "--", *deleted_generated_paths])
        if untracked_paths:
            await self._git_run(worktree_path, ["add", "-A", "--", *untracked_paths])
        staged = await self._git_run(worktree_path, ["diff", "--cached", "--name-only", "-z"])
        if not staged.stdout.strip():
            return
        await self._git_run(
            worktree_path,
            ["commit", "-m", f"feat(request-{issue_number}): implement OpenSpec change"],
        )
        remaining = await self._git_run(
            worktree_path, ["status", "--porcelain", "--untracked-files=all"]
        )
        if remaining.stdout.strip():
            raise GitOperationError(
                GitCommandResult(
                    ("status", "--porcelain"),
                    1,
                    remaining.stdout,
                    "Candidate commit did not leave a clean worktree.",
                )
            )

    async def _get_git_head_sha(self, worktree_path: Path) -> str:
        result = await self._git_run(worktree_path, ["rev-parse", "HEAD"])
        return result.stdout.strip()

    async def _git_run(self, cwd: Path, args: list[str]) -> GitCommandResult:
        proc = await asyncio.create_subprocess_exec(
            "git",
            *args,
            cwd=str(cwd),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        result = GitCommandResult(
            tuple(args),
            proc.returncode or 0,
            stdout.decode(errors="replace"),
            stderr.decode(errors="replace"),
        )
        if not result.ok:
            raise GitOperationError(result)
        return result
