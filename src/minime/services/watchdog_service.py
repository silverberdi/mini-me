"""Cheap, read-only stall observations for the existing scheduler loop."""

from __future__ import annotations

import json
import hashlib
import os
import re
import subprocess
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from minime.logging import redact_secrets
import logging
from minime.domain.enums import (
    HumanGate,
    OperatorActionStatus,
    OperatorActionType,
    OrchestrationStopOutcome,
)
from minime.domain.models import OperatorActionRecord, OrchestrationStageEvent

logger = logging.getLogger(__name__)
from minime.services.agent_confinement import process_identity_state
from minime.services.human_gate_projection import project_human_gate

PARTIAL_IMPLEMENTING_RECOVERY_GATE = "orphaned_implementing_partial_recovery"
RESUME_PARTIAL_IMPLEMENTATION = "AUTORIZO_REANUDAR_CONSERVANDO_CAMBIOS_PARCIALES"
HOLD_PARTIAL_IMPLEMENTATION = "CONSERVAR_WORKTREE_Y_MANTENER_RUN_DETENIDO"


def worktree_snapshot_identity(worktree_path: str | Path) -> dict[str, Any] | None:
    """Return a read-only identity for the current managed worktree contents."""
    path = Path(worktree_path)
    try:
        canonical = path.resolve(strict=True)
        commands = {
            "head": ["git", "rev-parse", "HEAD"],
            "branch": ["git", "branch", "--show-current"],
            "diff": ["git", "diff", "--binary", "HEAD"],
            "status": ["git", "status", "--porcelain", "--untracked-files=all"],
            "untracked": ["git", "ls-files", "--others", "--exclude-standard", "-z"],
        }
        values: dict[str, str] = {}
        for key, command in commands.items():
            result = subprocess.run(
                command,
                cwd=canonical,
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if result.returncode != 0:
                return None
            values[key] = result.stdout
        untracked_hashes: list[tuple[str, str]] = []
        for relative in sorted(item for item in values["untracked"].split("\0") if item):
            candidate = canonical / relative
            if candidate.is_symlink():
                content = os.readlink(candidate).encode()
            elif candidate.is_file():
                content = candidate.read_bytes()
            else:
                content = b""
            untracked_hashes.append((relative, hashlib.sha256(content).hexdigest()))
        fingerprint = hashlib.sha256(
            values["diff"].encode()
            + values["status"].encode()
            + json.dumps(untracked_hashes, sort_keys=True).encode()
        ).hexdigest()
        return {
            "worktree": str(canonical),
            "candidate_sha": values["head"].strip(),
            "branch": values["branch"].strip(),
            "fingerprint": fingerprint,
            "dirty": bool(values["status"].strip()),
        }
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _as_utc(value: Any) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def is_pr_conflicting(pr_data: dict[str, Any] | None) -> bool:
    """Return True when GitHub reports a PR merge conflict (CONFLICTING / DIRTY / mergeable=False)."""
    if not isinstance(pr_data, dict):
        return False
    mergeable = pr_data.get("mergeable")
    if mergeable is False:
        return True
    if isinstance(mergeable, str) and mergeable.strip().upper() == "CONFLICTING":
        return True
    mergeable_state = str(
        pr_data.get("mergeable_state") or pr_data.get("mergeStateStatus") or ""
    ).strip().upper()
    return mergeable_state == "DIRTY"


def is_pr_ready_for_merge_attempt(pr_data: dict[str, Any] | None) -> bool:
    """Return True when PR1 remote state is actionable (merged, clean to merge, or conflicting)."""
    if not isinstance(pr_data, dict):
        return False
    if bool(pr_data.get("is_merged") or pr_data.get("merged")):
        return True
    if is_pr_conflicting(pr_data):
        return True
    state = str(pr_data.get("state") or "").strip().lower()
    if state != "open" or bool(pr_data.get("is_draft")):
        return False
    mergeable_state = str(
        pr_data.get("mergeable_state") or pr_data.get("mergeStateStatus") or ""
    ).strip().upper()
    return pr_data.get("mergeable") is True and mergeable_state in {"CLEAN", "HAS_HOOKS"}


_FAILED_CI_CONCLUSIONS = frozenset({"failure", "timed_out", "action_required"})


def is_pr_ci_failing(pr_data: dict[str, Any] | None) -> bool:
    """Return True when PR remote state has at least one completed CI check with a failing conclusion."""
    if not isinstance(pr_data, dict):
        return False
    ci_checks = pr_data.get("ci_checks")
    observations = (
        ci_checks.values()
        if isinstance(ci_checks, dict)
        else ci_checks
        if isinstance(ci_checks, list)
        else ()
    )
    return any(
        isinstance(obs, dict)
        and str(obs.get("status") or "").strip().lower() == "completed"
        and str(obs.get("conclusion") or "").strip().lower() in _FAILED_CI_CONCLUSIONS
        for obs in observations
    )


def is_post_pr1_e2e_ready_to_advance(pr_data: dict[str, Any] | None) -> bool:
    """Return True when post-PR1 staging check has completed and coordinator can advance or handle failure."""
    if not isinstance(pr_data, dict):
        return False
    e2e = pr_data.get("post_pr1_e2e")
    return isinstance(e2e, dict) and str(e2e.get("status") or "").strip().lower() == "completed"


def is_post_pr1_e2e_pending(pr_data: dict[str, Any] | None) -> bool:
    """Return True when post-PR1 staging check is still running or queued on GitHub."""
    if not isinstance(pr_data, dict):
        return False
    e2e = pr_data.get("post_pr1_e2e")
    if not isinstance(e2e, dict):
        return False
    status = str(e2e.get("status") or "").strip().lower()
    return status in {"queued", "in_progress", "pending", "requested", "waiting"}


def _has_pending_required_ci_checks(ci_checks: Any) -> bool:
    """Support both list[dict] (coordinator) and dict[str, dict] (legacy/tests) formats."""
    if isinstance(ci_checks, dict):
        observations = ci_checks.values()
    elif isinstance(ci_checks, list):
        observations = ci_checks
    else:
        return False
    return any(
        isinstance(obs, dict) and obs.get("status") != "completed"
        for obs in observations
    )


def _resolve_git_pr_repo(uow: Any, project: Any, project_id: str) -> str | None:
    repo = (
        ((getattr(project, "provider_connections", None) or {}).get("git_pr") or {}).get(
            "repository_url"
        )
    )
    if repo:
        return repo
    for attr_name in (
        "project_bindings",
        "bindings",
        "project_managed_repository_bindings",
    ):
        repo_store = getattr(uow, attr_name, None)
        if repo_store is None or not callable(getattr(repo_store, "get_by_project_id", None)):
            continue
        binding = repo_store.get_by_project_id(project_id)
        repo = (
            getattr(binding, "git_pr_repository", None)
            or getattr(binding, "repository", None)
            or getattr(binding, "repository_url", None)
        )
        if repo:
            return repo
    return None


def fetch_pr1_state_for_watchdog(uow: Any, run: Any, adapter_registry: Any) -> dict[str, Any] | None:
    """Best-effort read of open PR1/PR2 mergeability or post-PR1 E2E check for Watchdog and scheduler."""
    stage = getattr(getattr(run, "current_stage", None), "value", getattr(run, "current_stage", None))
    details = getattr(run, "stop_details", None) or {}
    if adapter_registry is None:
        return None
    try:
        project = uow.projects.get_by_id(run.project_id) if getattr(uow, "projects", None) else None
        if project is None:
            return None
        repo = _resolve_git_pr_repo(uow, project, run.project_id)
        if stage == "POST_PR1_E2E_PENDING":
            merge_sha = str(details.get("pr1_merge_commit_sha") or "").strip()
            preview = getattr(project, "deployment_preview", None) or {}
            check_name = str(
                (preview.get("e2e_check_name") if isinstance(preview, dict) else None)
                or "e2e-staging"
            ).strip()
            if not merge_sha or not check_name:
                return None
            with adapter_registry.acquire(project, "git_pr") as adapter:
                getter = getattr(adapter, "get_check_run_status", None)
                if not callable(getter):
                    return None
                kwargs: dict[str, Any] = {"head_sha": merge_sha, "check_name": check_name}
                if repo:
                    kwargs["repository"] = repo
                res = getter(**kwargs)
                data = res.data if hasattr(res, "data") else res
                if not isinstance(data, dict):
                    return None
                return {"post_pr1_e2e": data}

        pr_number_by_stage = {
            "PR1_PENDING": details.get("pr1_number"),
            "PR2_PENDING": details.get("pr2_number"),
        }
        pr_number = pr_number_by_stage.get(stage)
        if not pr_number:
            return None
        with adapter_registry.acquire(project, "git_pr") as adapter:
            getter = getattr(adapter, "get_pull_request_details", None)
            if not callable(getter):
                return None
            kwargs: dict[str, Any] = {"pr_number": int(pr_number)}
            if repo:
                kwargs["repository"] = repo
            res = getter(**kwargs)
            data = res.data if hasattr(res, "data") else res
            if not isinstance(data, dict):
                return None
            head_sha = str(data.get("head_sha") or "").strip()
            list_checks = getattr(adapter, "list_check_runs", None)
            if (
                stage == "PR1_PENDING"
                and head_sha
                and not bool(data.get("is_merged") or data.get("merged"))
                and callable(list_checks)
            ):
                check_kwargs: dict[str, Any] = {"head_sha": head_sha}
                if repo:
                    check_kwargs["repository"] = repo
                try:
                    check_res = list_checks(**check_kwargs)
                    check_data = check_res.data if hasattr(check_res, "data") else check_res
                    if isinstance(check_data, list):
                        data = {**data, "ci_checks": check_data}
                except Exception:
                    pass
            return data
    except Exception:
        return None


class WatchdogObservationService:
    """Classify durable inactivity without changing orchestration state."""

    def observe(
        self,
        run: Any,
        events: list[Any],
        *,
        job_logs: list[Any] | None = None,
        threshold_minutes: int = 15,
        force: bool = False,
        now: datetime | None = None,
        pr_state: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        forced = force or threshold_minutes == 0
        if not getattr(run, "is_active", False):
            return None
        if not forced and getattr(run, "human_gate", None):
            return None
        now = _as_utc(now) or datetime.now(UTC)
        stage = getattr(getattr(run, "current_stage", None), "value", run.current_stage)
        terminal_types = {
            "STAGE_INVOCATION_COMPLETED",
            "STAGE_INVOCATION_HUMAN_REQUIRED",
            "STAGE_INVOCATION_FAILED",
            "STAGE_INVOCATION_ABANDONED",
        }
        starts: dict[str, Any] = {}
        process_events: dict[str, Any] = {}
        terminal: set[str] = set()
        for event in events:
            evidence = getattr(event, "evidence_references", {}) or {}
            attempt_id = str(evidence.get("attempt_id") or "")
            if event.event_type == "STAGE_INVOCATION_STARTED":
                candidate = evidence.get("candidate") or {}
                event_stage = getattr(getattr(event, "from_stage", None), "value", event.from_stage)
                if event_stage == stage or candidate.get("stage") == stage:
                    starts[attempt_id] = event
            elif event.event_type == "STAGE_INVOCATION_PROCESS_STARTED":
                process_events[attempt_id] = event
            elif event.event_type in terminal_types:
                terminal.add(attempt_id)

        pending = [
            (attempt, event)
            for attempt, event in starts.items()
            if attempt and attempt not in terminal
        ]
        process_state = "UNKNOWN"
        has_process_identity = False
        attempt_id = None
        started_at = None
        if len(pending) == 1:
            attempt_id, start_event = pending[0]
            started_at = _as_utc(start_event.evidence_references.get("started_at")) or _as_utc(
                start_event.created_at
            )
            process_event = process_events.get(attempt_id)
            identity = (
                (process_event.evidence_references or {}).get("process_identity")
                if process_event
                else None
            )
            if isinstance(identity, dict):
                process_state = process_identity_state(identity)
                has_process_identity = True
        current_stage_events = [
            event
            for event in events
            if getattr(
                getattr(event, "from_stage", None), "value", getattr(event, "from_stage", None)
            )
            == stage
            and _as_utc(event.created_at) is not None
        ]
        latest_stage_event = (
            max(current_stage_events, key=lambda event: _as_utc(event.created_at))
            if current_stage_events
            else None
        )
        if (
            latest_stage_event is not None
            and getattr(latest_stage_event, "event_type", None) == "STAGE_INVOCATION_FAILED"
        ):
            # A failed stage invocation followed only by repeated PAUSED scheduler
            # heartbeats on run.updated_at must age toward the inactivity threshold.
            activity_timestamps = [
                timestamp
                for timestamp in (_as_utc(event.created_at) for event in current_stage_events)
                if timestamp is not None
            ]
        else:
            activity_timestamps = [
                timestamp
                for timestamp in (
                    *(_as_utc(event.created_at) for event in events),
                    _as_utc(getattr(run, "updated_at", None)),
                )
                if timestamp is not None
            ]
        activity_timestamps.extend(
            timestamp
            for timestamp in (_as_utc(getattr(log, "timestamp", None)) for log in (job_logs or []))
            if timestamp is not None
        )
        last_activity = max(activity_timestamps, default=started_at or _as_utc(run.updated_at))
        elapsed = (now - last_activity).total_seconds() if last_activity else None
        orphaned_process = bool(pending and process_state == "GONE")
        if attempt_id is None and not pending:
            process_state = "NONE"
            proven_absent = True
        else:
            proven_absent = orphaned_process
        effective_threshold_minutes = (
            max(threshold_minutes, 10)
            if not forced and stage in {"PR1_PENDING", "PR2_PENDING"}
            else threshold_minutes
        )
        stale = forced or (
            elapsed is not None and elapsed >= max(1, effective_threshold_minutes) * 60
        )
        if pending and not has_process_identity and stale:
            # STAGE_INVOCATION_STARTED without any STAGE_INVOCATION_PROCESS_STARTED
            # past the inactivity threshold means launch stalled before spawning a PID.
            process_state = "NONE"
            proven_absent = True
        if not forced and stage in {"PR1_PENDING", "PR2_PENDING", "POST_PR1_E2E_PENDING"} and not (
            stage == "PR1_PENDING" and (is_pr_conflicting(pr_state) or is_pr_ci_failing(pr_state))
        ):
            ci_checks = (getattr(run, "stop_details", None) or {}).get("required_project_ci_checks")
            if _has_pending_required_ci_checks(ci_checks) or (
                stage == "POST_PR1_E2E_PENDING" and is_post_pr1_e2e_pending(pr_state)
            ):
                return None
        # A pending invocation is still in its initial transition until the
        # recorded child identity is proven gone.  Do not turn an ALIVE or
        # unavailable/unknown identity into a false no_recent_activity stall.
        if pending and not proven_absent:
            return None
        human_payload = self._current_human_payload(run)
        if forced and human_payload:
            return self.human_intervention_observation(
                run,
                stage,
                "El estado actual conserva un gate humano; el diagnóstico no puede autorizar un reintento.",
                {
                    "human_gate": human_payload,
                    "last_activity_at": last_activity.isoformat() if last_activity else None,
                },
                now,
            )
        recovery_hold = (getattr(run, "stop_details", None) or {}).get("recovery_hold")
        if isinstance(recovery_hold, dict):
            if not forced:
                return None
            return self._observation(
                run,
                stage,
                "recovery_hold",
                "OBSERVED",
                now,
                {
                    "recovery_hold": redact_secrets(recovery_hold),
                    "last_activity_at": last_activity.isoformat() if last_activity else None,
                    "child_process_state": process_state,
                    "attempt_id": attempt_id,
                },
                "El Run conserva un recovery_hold; se inspeccionó el estado actual sin saltar la autoridad de recovery.",
            )
        if not orphaned_process and not stale:
            return None
        if len(pending) > 1:
            result = self._observation(
                run,
                stage,
                "ambiguous_invocations",
                "AMBIGUOUS",
                now,
                {
                    "active_invocation_count": len(pending),
                    "last_activity_at": last_activity.isoformat() if last_activity else None,
                    "inactive_seconds": max(0, int(elapsed)) if elapsed is not None else None,
                    "threshold_minutes": max(1, threshold_minutes),
                    "event_count": len(events),
                    "job_log_count": len(job_logs or []),
                },
                "Hay más de una invocación sin cierre durable; no se puede atribuir la propiedad de forma segura.",
            )
            result["affected_component"] = self._component_for_stage(stage)
            return result
        stage_entered_at = max(
            (
                _as_utc(getattr(event, "created_at", None))
                for event in events
                if getattr(event, "to_stage", None) == stage
                and getattr(event, "event_type", None)
                in {"DISPATCH_WAITING", "DISPATCH_COMMITTED", "STAGE_INVOCATION_STARTED"}
                and _as_utc(getattr(event, "created_at", None)) is not None
            ),
            default=None,
        )
        failed_events = []
        for event in events:
            if getattr(event, "event_type", None) != "STAGE_INVOCATION_FAILED":
                continue
            failure_ref = getattr(event, "evidence_references", None) or {}
            cand_stage = (
                (failure_ref.get("candidate") or {}).get("stage")
                if isinstance(failure_ref, dict)
                else None
            )
            event_stage = getattr(event, "to_stage", None) or cand_stage
            if event_stage and event_stage != stage:
                continue
            event_ts = _as_utc(getattr(event, "created_at", None))
            if stage_entered_at is not None and event_ts is not None and event_ts < stage_entered_at:
                continue
            failed_events.append(event)
        last_failure_error = None
        if failed_events:
            latest_failure = max(
                failed_events,
                key=lambda event: (
                    _as_utc(getattr(event, "created_at", None)) or datetime.min.replace(tzinfo=UTC)
                ),
            )
            failure_ref = getattr(latest_failure, "evidence_references", None) or {}
            if isinstance(failure_ref, dict):
                result_block = failure_ref.get("result")
                if isinstance(result_block, dict) and result_block.get("error"):
                    last_failure_error = redact_secrets(str(result_block["error"]))[:1000]
        details = getattr(run, "stop_details", None) or {}
        run_context = {
            key: redact_secrets(details[key])
            for key in (
                "pending_corrections",
                "pr1_merge_commit_sha",
                "partial_implementation_recovery",
                "post_pr1_e2e_evidence",
                "required_project_ci_checks",
                "recovery_hold",
                "last_preflight_error",
            )
            if details.get(key)
        }
        evidence = {
            "last_activity_at": last_activity.isoformat() if last_activity else None,
            "observed_at": now.isoformat(),
            "inactive_seconds": max(0, int(elapsed)) if elapsed is not None else None,
            "threshold_minutes": max(1, threshold_minutes),
            "attempt_id": attempt_id,
            "child_process_state": process_state,
            "process_absence_proven": proven_absent,
            **({"last_failure_error": last_failure_error} if last_failure_error else {}),
            **({"run_context": run_context} if run_context else {}),
            "event_count": len(events),
            "job_log_count": len(job_logs or []),
        }
        pr1_conflict = (
            stage == "PR1_PENDING"
            and attempt_id is None
            and is_pr_conflicting(pr_state)
        )
        if pr1_conflict and isinstance(pr_state, dict):
            evidence["pr1_conflict"] = {
                "pr_number": pr_state.get("number") or details.get("pr1_number"),
                "mergeable": pr_state.get("mergeable"),
                "mergeable_state": pr_state.get("mergeable_state") or pr_state.get("mergeStateStatus"),
                "base_branch": pr_state.get("base_branch"),
                "head_branch": pr_state.get("head_branch"),
            }
        cause = (
            "pr1_merge_conflict"
            if pr1_conflict
            else "orphaned_stage_process"
            if orphaned_process
            else "no_recent_activity"
        )
        summary = (
            "PR1 presenta conflicto de fusión (CONFLICTING/DIRTY) en GitHub; debe devolverse automáticamente a IMPLEMENTING para resolver el conflicto."
            if pr1_conflict
            else "El proceso registrado para la invocación ya no existe; la recuperación debe pasar por el coordinador nativo."
            if orphaned_process
            else f"No se observó actividad durable durante {evidence['inactive_seconds']} segundos."
        )
        result = self._observation(run, stage, cause, "OBSERVED", now, evidence, summary)
        result["affected_component"] = self._component_for_stage(stage)
        if forced and cause == "no_recent_activity" and elapsed is not None and elapsed < 60:
            return self._observation(
                run,
                stage,
                "no_stall_observed",
                "CURRENT",
                now,
                evidence,
                "La inspección forzada observó actividad reciente; no se fabricó un bloqueo.",
            )
        return result

    @staticmethod
    def _current_human_payload(run: Any) -> dict[str, Any] | None:
        details = getattr(run, "stop_details", None) or {}
        payload = details.get("human_payload")
        if isinstance(payload, dict) and payload:
            return redact_secrets(payload)
        if getattr(run, "human_gate", None):
            return {"gate": str(getattr(run, "human_gate"))}
        return None

    @classmethod
    def human_intervention_observation(
        cls,
        run: Any,
        stage: str,
        reason: str,
        evidence: dict[str, Any],
        now: datetime | None = None,
    ) -> dict[str, Any]:
        result = cls._observation(
            run,
            stage,
            "human_intervention_required",
            "HUMAN_REQUIRED",
            _as_utc(now) or datetime.now(UTC),
            evidence,
            reason,
        )
        result["human_reason"] = redact_secrets(reason)
        result["action_result"] = {"status": "HUMAN_REQUIRED", "reason": redact_secrets(reason)}
        return result

    @staticmethod
    def is_semantic_recovery_blocked(
        observation_or_diagnosis: dict[str, Any] | None,
    ) -> tuple[bool, str | None]:
        """Single source of truth: block mechanical auto-recovery if semantic diagnosis failed or escalated."""
        if not isinstance(observation_or_diagnosis, dict):
            return False, None
        evidence = observation_or_diagnosis.get("evidence") or {}
        if not isinstance(evidence, dict):
            return False, None
        if str(evidence.get("semantic_model_status") or "").strip().upper() == "UNAVAILABLE":
            return (
                True,
                "El diagnóstico agéntico del Watchdog no estuvo disponible (UNAVAILABLE); se aplica fail-closed sin recuperación automática.",
            )
        semantic = evidence.get("semantic_structured")
        if isinstance(semantic, dict) and semantic.get("classification") in {
            "human_decision_required",
            "structural_improvement_required",
        }:
            return True, redact_secrets(
                str(
                    semantic.get("human_notice")
                    or semantic.get("why_it_is_happening")
                    or "El diagnóstico agéntico del Watchdog determinó que este bloqueo no es recuperable mecánicamente."
                )
            )[:500]
        return False, None

    @staticmethod
    def mechanical_recovery_eligibility(
        run: Any, observation: dict[str, Any]
    ) -> tuple[bool, str | None]:
        """Return a conservative decision; this method never changes durable state."""
        details = getattr(run, "stop_details", None) or {}
        stage = str(observation.get("stage") or "")
        if observation.get("status") != "OBSERVED":
            return False, "La inspección no confirmó un bloqueo mecánico recuperable."
        if observation.get("root_cause") and observation.get("root_cause") not in {
            "orphaned_stage_process",
            "no_recent_activity",
            "recovery_hold",
            "pr1_merge_conflict",
            "post_test_pycache_dirty",
        }:
            return False, "La causa observada no pertenece a un playbook de recuperación mecánica."
        if details.get("retry_exhausted") is True or details.get("recovery_exhausted") is True:
            return False, "El límite de reintentos de este Run ya fue agotado."
        if details.get("review_rejected") is True or details.get("unresolved_conflict") is True:
            return (
                False,
                "El Run conserva un rechazo sustantivo o un conflicto sin resolver; requiere decisión humana.",
            )
        blocked, block_reason = WatchdogObservationService.is_semantic_recovery_blocked(observation)
        if blocked:
            return False, block_reason
        if stage in {"CODE_REVIEW", "PROPOSAL_REVIEW"}:
            review = details.get("code_review") or details.get("proposal_review") or {}
            if review.get("verdict") in {
                "REJECTED",
                "CHANGES_REQUESTED",
                "SUBSTANTIVE_REJECTION",
            } or review.get("conflict"):
                return (
                    False,
                    "La revisión independiente rechazó sustantivamente el candidato; requiere corrección humana.",
                )
        return True, None

    def create_mechanical_recovery_action(
        self,
        uow: Any,
        run: Any,
        observation: dict[str, Any],
        *,
        actor_identity: str = "system:watchdog_autonomous",
    ) -> tuple[Any | None, str | None]:
        """Create an idempotent OperatorActionRecord for an eligible mechanical stall.

        Enforces strict attempt bounds (max 3 mechanical remediations per stage/incident).
        Fails closed to HUMAN_REQUIRED if limit is exhausted.
        """
        eligible, reason = self.mechanical_recovery_eligibility(run, observation)
        if not eligible:
            return None, reason

        action_repo = getattr(uow, "operator_actions", None)
        if action_repo is None:
            return None, "Operator action repository is unavailable."

        event_id = observation.get("event_identity") or ""
        prior_action = (
            action_repo.get_by_request_id(event_id)
            if event_id and callable(getattr(action_repo, "get_by_request_id", None))
            else None
        )
        if prior_action is not None:
            return prior_action, None

        # Check attempt bounds
        run_actions = (
            action_repo.list_by_run(run.run_id, limit=100)
            if callable(getattr(action_repo, "list_by_run", None))
            else []
        )
        target_stage = (
            str(observation.get("stage") or "")
            .strip()
            .lower()
            .replace("proposing", "propose")
            .replace("exploring", "explore")
        )
        same_identity_retries = [
            a
            for a in run_actions
            if getattr(a, "action_type", None) == OperatorActionType.RETRY
            and (getattr(a, "parameters_json", None) or {}).get("diagnosis_identity") == event_id
        ]
        stage_retries = [
            a
            for a in run_actions
            if getattr(a, "action_type", None) == OperatorActionType.RETRY
            and str((getattr(a, "parameters_json", None) or {}).get("stage") or "").strip().lower()
            == target_stage
        ]

        if len(same_identity_retries) >= 3 or len(stage_retries) >= 3:
            details = dict(getattr(run, "stop_details", None) or {})
            details["recovery_exhausted"] = True
            details["retry_exhausted"] = True
            run.stop_details = details
            if hasattr(uow, "orchestration_runs") and callable(
                getattr(uow.orchestration_runs, "save", None)
            ):
                uow.orchestration_runs.save(run)
            observation["status"] = "HUMAN_REQUIRED"
            observation["action"] = None
            observation["action_result"] = {
                "status": "EXHAUSTED",
                "reason": "El límite de reintentos mecánicos (3) fue alcanzado para esta etapa; requiere intervención humana.",
            }
            if hasattr(uow, "watchdog") and callable(getattr(uow.watchdog, "save_diagnosis", None)):
                uow.watchdog.save_diagnosis(observation)
            if hasattr(uow, "commit") and callable(getattr(uow, "commit", None)):
                uow.commit()
            return (
                None,
                "El límite de reintentos mecánicos (3) fue alcanzado para esta etapa; requiere intervención humana.",
            )

        summary_text = (
            "On-demand Watchdog accepted one mechanical retry."
            if "ondemand" in actor_identity
            else "Autonomous Watchdog accepted one mechanical retry."
        )
        details = dict(getattr(run, "stop_details", None) or {})
        gate = str((details.get("human_payload") or {}).get("gate") or "")
        semantic_structured = (observation.get("evidence") or {}).get("semantic_structured")
        raw_playbook = (
            str(semantic_structured.get("playbook") or "").strip().upper()
            if isinstance(semantic_structured, dict)
            else ""
        )
        playbook = raw_playbook if raw_playbook in {"A", "B", "C", "D", "E", "F"} else "none"
        parameters_json: dict[str, Any] = {
            "diagnosis_identity": event_id,
            "candidate_sha": run.current_candidate_sha,
            "candidate_generation": run.current_generation,
            "stage": target_stage,
            "playbook": playbook,
        }
        if isinstance(semantic_structured, dict) and semantic_structured.get("recommended_action"):
            parameters_json["remediation_context"] = redact_secrets(
                str(semantic_structured["recommended_action"])
            )[:500]
        action = OperatorActionRecord(
            action_request_id=event_id,
            project_id=run.project_id,
            change_name=run.change_name,
            run_id=run.run_id,
            job_id=run.active_job_id,
            action_type=OperatorActionType.RETRY,
            actor_identity=actor_identity,
            source_interface="watchdog",
            precondition_stage=str(observation.get("stage") or ""),
            precondition_gate=gate,
            status=OperatorActionStatus.ACCEPTED,
            summary=summary_text,
            evidence_reference=observation.get("id"),
            parameters_json=parameters_json,
            result_payload_json={"status": "ACCEPTED", "diagnosis_id": observation.get("id")},
        )
        action_repo.save(action)
        observation["action"] = "RETRY"
        observation["action_result"] = {"status": "QUEUED"}
        if hasattr(uow, "watchdog") and callable(getattr(uow.watchdog, "save_diagnosis", None)):
            uow.watchdog.save_diagnosis(observation)
        if hasattr(uow, "commit") and callable(getattr(uow, "commit", None)):
            uow.commit()

        if getattr(uow, "session", None) is not None and hasattr(uow.session, "execute"):
            try:
                from minime.db.notifications import notify_scheduler_wakeup

                notify_scheduler_wakeup(
                    uow.session,
                    project_id=run.project_id,
                    run_id=run.run_id,
                    action_id=event_id,
                    reason="watchdog_diagnosis",
                )
                if hasattr(uow, "commit") and callable(getattr(uow, "commit", None)):
                    uow.commit()
            except Exception as exc:
                logger.warning("Failed to emit scheduler wakeup for watchdog diagnosis: %s", exc)

        return action, None

    def observe_human_gate(self, run: Any, payload: dict[str, Any]) -> dict[str, Any] | None:
        """Prepare read-only SRE context only for technical feasibility gates."""
        if not getattr(run, "is_active", False) or payload.get("gate") != "proposal_feasibility":
            return None
        stage = getattr(getattr(run, "current_stage", None), "value", run.current_stage)
        evidence = redact_secrets(
            {
                "gate_id": payload.get("gate_id"),
                "question": payload.get("question"),
                "options": payload.get("options"),
                "blockers": payload.get("blockers"),
                "task_feasibility": payload.get("task_feasibility"),
                "scenario_coverage": payload.get("scenario_coverage"),
                "candidate_sha": payload.get("candidate_sha"),
            }
        )
        result = self._observation(
            run,
            str(stage),
            "proposal_feasibility_human_gate",
            "HUMAN_REQUIRED",
            datetime.now(UTC),
            evidence,
            "El gate de factibilidad requiere revisión técnica; la pregunta y opciones originales siguen bajo autoridad del operador.",
        )
        result["trigger"] = "proposal_feasibility_human_gate"
        return result

    def prepare_partial_implementation_gate(
        self,
        uow: Any,
        run: Any,
        observation: dict[str, Any],
        *,
        worktree_path: str | Path | None,
    ) -> dict[str, Any] | None:
        """Open a deterministic gate before semantic diagnosis can hide partial Apply work."""
        stage = str(observation.get("stage") or "").upper()
        evidence = observation.get("evidence") or {}
        if (
            stage != "IMPLEMENTING"
            or observation.get("root_cause") != "orphaned_stage_process"
            or evidence.get("process_absence_proven") is not True
            or not evidence.get("attempt_id")
            or getattr(run, "human_gate", None)
        ):
            return None

        attempt_id = str(evidence["attempt_id"])
        events_repo = getattr(uow, "orchestration_stage_events", None)
        if events_repo is None or not callable(getattr(events_repo, "list_by_run", None)):
            return None
        run_events = events_repo.list_by_run(run.run_id)
        starts = [
            event for event in run_events
            if event.event_type == "STAGE_INVOCATION_STARTED"
            and (event.evidence_references or {}).get("attempt_id") == attempt_id
        ]
        start = starts[-1] if len(starts) == 1 else None
        start_evidence = (getattr(start, "evidence_references", None) or {}) if start else {}
        candidate = start_evidence.get("candidate") or {}
        process_events = [
            event for event in run_events
            if event.event_type == "STAGE_INVOCATION_PROCESS_STARTED"
            and (event.evidence_references or {}).get("attempt_id") == attempt_id
        ]
        process_identity = (
            (process_events[-1].evidence_references or {}).get("process_identity")
            if process_events
            else None
        )
        snapshot = worktree_snapshot_identity(worktree_path) if worktree_path else None
        dirty = bool(snapshot and snapshot.get("dirty"))

        canonical_path = None
        if worktree_path:
            try:
                canonical_path = str(Path(worktree_path).resolve(strict=True))
            except OSError:
                pass
        candidate_matches = bool(
            start is not None
            and candidate.get("run_id") == run.run_id
            and candidate.get("stage") == "APPLY"
            and candidate.get("generation") == int(getattr(run, "current_generation", 0) or 0)
            and candidate.get("worktree") == canonical_path
            and candidate.get("candidate_sha")
            and snapshot is not None
            and snapshot.get("worktree") == canonical_path
            and snapshot.get("candidate_sha") == candidate.get("candidate_sha")
            and snapshot.get("branch") == candidate.get("branch")
            and (
                not getattr(run, "current_candidate_sha", None)
                or run.current_candidate_sha == candidate.get("candidate_sha")
            )
        )
        try:
            process_gone = (
                isinstance(process_identity, dict)
                and process_identity_state(process_identity) == "GONE"
            )
        except (OSError, TypeError, ValueError):
            process_gone = False
        if snapshot is not None and not dirty and candidate_matches and process_gone:
            return None
        retry_limit = int(start_evidence.get("recovery_count", 0) or 0) < 3
        can_resume = bool(dirty and candidate_matches and process_gone and retry_limit)
        identity = {
            "attempt_id": attempt_id,
            "candidate": candidate if candidate_matches else None,
            "worktree_snapshot": snapshot,
            "process_absence_proven": process_gone,
            "recovery_count": int(start_evidence.get("recovery_count", 0) or 0),
        }
        reason = (
            "Se detectó trabajo parcial tras confirmar que terminó el proceso de implementación."
            if can_resume
            else "Se confirmó un proceso de implementación huérfano, pero no se pudo verificar el worktree y la identidad necesarios para reanudarlo."
        )
        options = []
        if can_resume:
            options.append({
                "id": "resume_preserving_partial_worktree",
                "label": "Autorizar reanudar este Run conservando los cambios parciales",
                "response_text": RESUME_PARTIAL_IMPLEMENTATION,
                "source": "system_generated",
            })
        options.append({
            "id": "keep_stopped_preserve_worktree",
            "label": "Mantener el Run detenido y conservar el worktree",
            "response_text": HOLD_PARTIAL_IMPLEMENTATION,
            "source": "system_generated",
        })
        gate_seed = json.dumps(
            {
                "run_id": run.run_id,
                "attempt_id": attempt_id,
                "event_identity": observation.get("event_identity"),
                "worktree_snapshot": snapshot,
            },
            sort_keys=True,
            ensure_ascii=False,
        )
        gate_id = "orphaned-implementing-" + hashlib.sha256(gate_seed.encode()).hexdigest()[:20]
        question = (
            f"{reason} Run {run.run_id}, intento {attempt_id}. El sistema no descartará estos archivos. "
            "Elige si autorizas reanudar con el mismo Run y worktree o si lo mantienes detenido."
            if can_resume
            else f"{reason} Run {run.run_id}, intento {attempt_id}. Se conserva el Run para intervención manual."
        )
        gate_payload = project_human_gate(
            {
                "gate_id": gate_id,
                "gate": PARTIAL_IMPLEMENTING_RECOVERY_GATE,
                "stage": "IMPLEMENTING",
                "run_id": run.run_id,
                "question": question,
                "question_es": question,
                "summary_es": reason,
                "options": options,
                "options_es": [item["label"] for item in options],
                "recovery_identity": identity,
            },
            gate=PARTIAL_IMPLEMENTING_RECOVERY_GATE,
            stage="IMPLEMENTING",
            run_id=run.run_id,
            candidate_sha=(snapshot or {}).get("candidate_sha"),
            change_name=getattr(run, "change_name", None),
        )
        details = dict(getattr(run, "stop_details", None) or {})
        details["partial_implementation_recovery"] = {
            "status": "HUMAN_REQUIRED",
            "gate_id": gate_id,
            **identity,
        }
        details["human_payload"] = gate_payload
        run.stop_details = details
        run.human_gate = HumanGate.NEEDS_HUMAN
        run.stop_outcome = OrchestrationStopOutcome.NEEDS_HUMAN
        run.stop_reason = reason
        observation["status"] = "HUMAN_REQUIRED"
        observation["action"] = None
        observation["action_result"] = {"status": "HUMAN_REQUIRED", "gate_id": gate_id}
        observation["human_reason"] = reason
        observation["evidence"] = {
            **evidence,
            "partial_worktree": bool(dirty),
            "recovery_identity": identity,
            "human_gate_id": gate_id,
        }
        if callable(getattr(events_repo, "get_by_transition_key", None)):
            event_identity = hashlib.sha256(
                f"{run.run_id}:{attempt_id}:{(snapshot or {}).get('fingerprint', 'unknown')}".encode()
            ).hexdigest()
            transition_key = f"watchdog-partial-implementing-gate:{event_identity}"
            if events_repo.get_by_transition_key(transition_key) is None:
                events_repo.save(
                    OrchestrationStageEvent(
                        run_id=run.run_id,
                        from_stage=run.current_stage,
                        to_stage=run.current_stage,
                        event_type="WATCHDOG_PARTIAL_IMPLEMENTING_GATE_REQUIRED",
                        transition_key=transition_key,
                        actor="watchdog",
                        evidence_references=redact_secrets(
                            {
                                "attempt_id": attempt_id,
                                "event_identity": observation.get("event_identity"),
                                "gate_id": gate_id,
                                "reason": reason,
                                "recovery_identity": identity,
                                "options": options,
                            }
                        ),
                    )
                )
        if hasattr(uow, "orchestration_runs"):
            uow.orchestration_runs.save(run)
        return gate_payload

    @staticmethod
    def record_intervention_event(
        uow: Any, run: Any, *, event_type: str, transition_key: str, evidence: dict[str, Any]
    ) -> bool:
        """Append one idempotent intervention fact without mutating prior events."""
        repository = getattr(uow, "orchestration_stage_events", None)
        if repository is None or not callable(getattr(repository, "save", None)):
            return False
        get_by_key = getattr(repository, "get_by_transition_key", None)
        if callable(get_by_key) and get_by_key(transition_key) is not None:
            return False
        stage = getattr(run, "current_stage", None)
        repository.save(
            OrchestrationStageEvent(
                run_id=run.run_id,
                from_stage=stage,
                to_stage=stage,
                event_type=event_type,
                transition_key=transition_key,
                actor="sre_unblocker",
                evidence_references=redact_secrets(
                    {
                        "project_id": run.project_id,
                        "run_id": run.run_id,
                        "stage": getattr(stage, "value", stage),
                        "candidate_sha": getattr(run, "current_candidate_sha", None),
                        **evidence,
                    }
                ),
            )
        )
        return True

    @staticmethod
    def has_prior_sre_pattern(watchdog_repository: Any, diagnosis: dict[str, Any]) -> bool:
        """Find a prior supported diagnosis without requiring a seed row."""
        list_diagnoses = getattr(watchdog_repository, "list_diagnoses", None)
        if not callable(list_diagnoses):
            return False
        prior = list_diagnoses(project_id=diagnosis.get("project_id"), limit=200)
        current_evidence = diagnosis.get("evidence") or {}
        current_key = current_evidence.get("sre_intervention_transition_key")
        current_identity = current_evidence.get("event_identity")
        for item in prior:
            if item.get("run_id") == diagnosis.get("run_id"):
                continue
            if item.get("root_cause") != diagnosis.get("root_cause") or item.get(
                "affected_component"
            ) != diagnosis.get("affected_component"):
                continue
            evidence = item.get("evidence") or {}
            prior_key = evidence.get("sre_intervention_transition_key")
            prior_identity = evidence.get("event_identity")
            if current_key and prior_key == current_key:
                return True
            if current_identity and prior_identity == current_identity:
                return True
            # Keep compatibility with older persisted rows that predate the
            # explicit event identity while requiring a linked intervention.
            if not current_key and not current_identity and prior_key:
                return True
        return False

    @staticmethod
    def has_persisted_event(watchdog_repository: Any, diagnosis: dict[str, Any]) -> bool:
        """Deduplicate retries by the immutable event identity, not by its run slot."""
        evidence = diagnosis.get("evidence") or {}
        event_identity = diagnosis.get("event_identity") or evidence.get("event_identity")
        if not event_identity:
            return False
        get_by_event_identity = getattr(watchdog_repository, "get_by_event_identity", None)
        if callable(get_by_event_identity):
            return get_by_event_identity(event_identity) is not None
        list_diagnoses = getattr(watchdog_repository, "list_diagnoses", None)
        if not callable(list_diagnoses):
            return False
        return any(
            (item.get("event_identity") or (item.get("evidence") or {}).get("event_identity"))
            == event_identity
            for item in list_diagnoses(project_id=diagnosis.get("project_id"), limit=200)
        )

    @staticmethod
    def _test_evidence_passed(test_evidence: Any) -> bool:
        """Verify persisted test_evidence reflects a passing test run."""
        if not isinstance(test_evidence, str) or not test_evidence.strip():
            return False
        if re.search(r"exit_code:\s*[1-9]\d*", test_evidence):
            return False
        if "NO_HARNESS_DETECTED" in test_evidence:
            return True
        if re.search(r"exit_code:\s*0\b", test_evidence):
            return True
        return bool(re.search(r"\b[1-9]\d*\s+passed\b", test_evidence.lower()))

    @classmethod
    def evaluate_post_test_pycache_recovery(
        cls,
        run: Any,
        worktree_path: str | Path | None,
        *,
        process_absence_proven: bool = True,
    ) -> dict[str, Any]:
        """Deterministically evaluate whether a RUNNING_TESTS stall is eligible for __pycache__ rescue."""
        stage = getattr(getattr(run, "current_stage", None), "value", getattr(run, "current_stage", None))
        if stage != "RUNNING_TESTS":
            return {
                "applicable": False,
                "eligible": False,
                "outcome": "no aplicable",
                "reason": f"La etapa actual ({stage}) no es RUNNING_TESTS.",
            }
        if getattr(run, "current_candidate_sha", None):
            return {
                "applicable": False,
                "eligible": False,
                "outcome": "no aplicable",
                "reason": "El Run ya tiene current_candidate_sha congelado.",
            }
        if not process_absence_proven:
            return {
                "applicable": True,
                "eligible": False,
                "outcome": "bloqueado",
                "reason": "No se ha probado la ausencia de un proceso activo.",
            }
        if not worktree_path or not Path(worktree_path).is_dir():
            return {
                "applicable": True,
                "eligible": False,
                "outcome": "bloqueado",
                "reason": "El worktree administrado del Run no está disponible.",
            }

        details = dict(getattr(run, "stop_details", None) or {})
        pycache_recovery = details.get("pycache_recovery")
        if isinstance(pycache_recovery, dict) and pycache_recovery.get("status") == "REAPPEARED_BLOCKED":
            return {
                "applicable": True,
                "eligible": False,
                "outcome": "bloqueado",
                "reason": "La caché __pycache__ reapareció tras un rescate previo; se detiene fail-closed sin bucle.",
            }

        if not cls._test_evidence_passed(details.get("test_evidence")):
            return {
                "applicable": True,
                "eligible": False,
                "outcome": "bloqueado",
                "reason": "No existe evidencia de pruebas exitosas (exit_code=0) para este Run.",
            }

        test_wt = details.get("test_worktree_path")
        test_head_sha = details.get("test_head_sha")
        test_content_digest = details.get("test_content_digest")
        if not test_wt or not test_head_sha or not test_content_digest:
            return {
                "applicable": True,
                "eligible": False,
                "outcome": "bloqueado",
                "reason": "Falta la identidad de contenido (worktree/HEAD/digest) de las pruebas previas.",
            }

        if Path(str(test_wt)).resolve() != Path(worktree_path).resolve():
            return {
                "applicable": True,
                "eligible": False,
                "outcome": "bloqueado",
                "reason": "La evidencia de pruebas pertenece a un worktree distinto.",
            }

        from minime.services.candidate_manifest import inspect_worktree_content_and_pycache

        inspection = inspect_worktree_content_and_pycache(worktree_path)
        if inspection["head_sha"] != test_head_sha or inspection["content_digest"] != test_content_digest:
            return {
                "applicable": True,
                "eligible": False,
                "outcome": "bloqueado",
                "reason": (
                    "El contenido del worktree o del índice cambió respecto al snapshot probado; "
                    "no se reutilizan las pruebas ni se borra ningún archivo."
                ),
                "pre_rescue_head_sha": inspection["head_sha"],
            }

        if (
            isinstance(pycache_recovery, dict)
            and pycache_recovery.get("status") in {"CLEANING_STARTED", "CLEANED"}
            and pycache_recovery.get("test_content_digest") == test_content_digest
            and pycache_recovery.get("pre_rescue_head_sha") == test_head_sha
        ):
            if inspection["clean"]:
                return {
                    "applicable": True,
                    "eligible": True,
                    "already_cleaned": True,
                    "verified_paths": [],
                    "pre_rescue_head_sha": test_head_sha,
                    "test_content_digest": test_content_digest,
                    "inspection": inspection,
                }
            if inspection["only_untracked_pycache"]:
                if pycache_recovery.get("status") == "CLEANED":
                    return {
                        "applicable": True,
                        "eligible": False,
                        "outcome": "bloqueado",
                        "reason": "La caché __pycache__ reapareció tras haberse limpiado; se detiene fail-closed sin bucle.",
                        "pre_rescue_head_sha": test_head_sha,
                    }
                return {
                    "applicable": True,
                    "eligible": True,
                    "already_cleaned": False,
                    "verified_paths": inspection["cache_paths"],
                    "pre_rescue_head_sha": test_head_sha,
                    "test_content_digest": test_content_digest,
                    "inspection": inspection,
                }

        if not inspection["only_untracked_pycache"]:
            if inspection["clean"]:
                return {
                    "applicable": False,
                    "eligible": False,
                    "outcome": "no aplicable",
                    "reason": "El worktree está limpio sin residuos __pycache__.",
                    "pre_rescue_head_sha": test_head_sha,
                }
            return {
                "applicable": True,
                "eligible": False,
                "outcome": "bloqueado",
                "reason": "Residuos no elegibles acompañan o sustituyen la caché: "
                + ", ".join(inspection["blocking_reasons"]),
                "pre_rescue_head_sha": test_head_sha,
            }

        return {
            "applicable": True,
            "eligible": True,
            "already_cleaned": False,
            "verified_paths": inspection["cache_paths"],
            "pre_rescue_head_sha": test_head_sha,
            "test_content_digest": test_content_digest,
            "inspection": inspection,
        }

    @classmethod
    def record_pycache_recovery_diagnosis(
        cls,
        uow: Any,
        run: Any,
        *,
        pre_rescue_head_sha: str | None,
        post_rescue_candidate_sha: str | None,
        outcome: str,
        reason: str,
        verified_paths: list[str] | None = None,
        origin: str = "watchdog",
    ) -> dict[str, Any] | None:
        """Persist or update a single Mejora Continua diagnosis record for post-test __pycache__ recovery."""
        watchdog_repo = getattr(uow, "watchdog", None)
        if watchdog_repo is None or not callable(getattr(watchdog_repo, "save_diagnosis", None)):
            return None
        generation = int(getattr(run, "current_generation", 1) or 1)
        event_identity = hashlib.sha256(
            json.dumps(
                {
                    "run_id": run.run_id,
                    "stage": "RUNNING_TESTS",
                    "candidate_generation": generation,
                    "root_cause": "post_test_pycache_dirty",
                    "pre_rescue_head_sha": pre_rescue_head_sha,
                },
                sort_keys=True,
                ensure_ascii=False,
            ).encode()
        ).hexdigest()
        existing = (
            watchdog_repo.get_by_event_identity(event_identity)
            if callable(getattr(watchdog_repo, "get_by_event_identity", None))
            else None
        )
        status = (
            "RECOVERED"
            if outcome == "recuperado"
            else "BLOCKED"
            if outcome == "bloqueado"
            else "NOT_APPLICABLE"
        )
        evidence_payload = redact_secrets(
            {
                "event_identity": event_identity,
                "project_id": run.project_id,
                "run_id": run.run_id,
                "stage": "RUNNING_TESTS",
                "pre_rescue_head_sha": pre_rescue_head_sha,
                "post_rescue_candidate_sha": post_rescue_candidate_sha,
                "cause": "post_test_pycache_dirty",
                "action": "purge_verified_pycache_and_reenter",
                "origin": origin,
                "outcome": outcome,
                "reason": reason,
                "verified_paths": list(verified_paths or []),
            }
        )
        action_result = {
            "status": status,
            "outcome": outcome,
            "pre_rescue_head_sha": pre_rescue_head_sha,
            "post_rescue_candidate_sha": post_rescue_candidate_sha,
            "origin": origin,
            "reason": redact_secrets(reason),
        }
        suggestion = (
            "Aislar PYTHONPYCACHEPREFIX y purgar __pycache__ en pruebas Python de RUNNING_TESTS "
            "para evitar bloqueos al congelar el candidato antes de Verify."
        )
        if existing is not None and callable(getattr(watchdog_repo, "update_diagnosis", None)):
            merged_evidence = {**(existing.get("evidence") or {}), **evidence_payload}
            return watchdog_repo.update_diagnosis(
                existing["id"],
                {
                    "status": status,
                    "summary": redact_secrets(reason)[:1000],
                    "evidence": merged_evidence,
                    "action": "purge_verified_pycache_and_reenter",
                    "action_result": action_result,
                    "improvement_suggestion": existing.get("improvement_suggestion") or suggestion,
                },
            )
        return watchdog_repo.save_diagnosis(
            {
                "project_id": run.project_id,
                "run_id": run.run_id,
                "change_name": run.change_name,
                "stage": "RUNNING_TESTS",
                "candidate_sha": None,
                "candidate_generation": generation,
                "event_identity": event_identity,
                "status": status,
                "root_cause": "post_test_pycache_dirty",
                "affected_component": "verification",
                "summary": redact_secrets(reason)[:1000],
                "evidence": evidence_payload,
                "action": "purge_verified_pycache_and_reenter",
                "action_result": action_result,
                "improvement_suggestion": suggestion,
            }
        )

    @staticmethod
    def _component_for_stage(stage: Any) -> str:
        return {
            "EXPLORING": "exploration",
            "PROPOSING": "proposal",
            "IMPLEMENTING": "apply",
            "APPLY": "apply",
            "RUNNING_TESTS": "verification",
            "VERIFYING": "verification",
            "CODE_REVIEW": "independent_review",
            "READY_FOR_PR": "pull_request",
            "DOC_CLOSING": "openspec_closure",
        }.get(str(stage).upper(), "orchestration")

    async def add_semantic_diagnosis(
        self,
        observation: dict[str, Any],
        settings: dict[str, Any],
        *,
        worktree_path: str | Path | None,
        human_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Ask only the explicitly selected model to explain an already observed stall."""
        if observation.get("root_cause") == "pr1_merge_conflict":
            pr_conflict = (observation.get("evidence") or {}).get("pr1_conflict") or {}
            base_branch = pr_conflict.get("base_branch") or "main"
            pr_num = pr_conflict.get("pr_number")
            observation["evidence"]["semantic_model_status"] = "SKIPPED_DETERMINISTIC_CONFLICT"
            observation["evidence"]["semantic_structured"] = {
                "classification": "runtime_remediation",
                "playbook": "none",
                "what_is_happening": f"PR1 (#{pr_num}) está en conflicto de fusión (CONFLICTING/DIRTY).",
                "why_it_is_happening": f"La rama base origin/{base_branch} avanzó después de crear la rama candidata.",
                "optimal_solution": f"Devolver el run a IMPLEMENTING con pending_corrections para sincronizar con origin/{base_branch}, resolver conflictos y revalidar.",
                "recommended_action": "return_pr1_conflict_to_implementing",
                "human_notice": "",
                "suggested_options": [],
            }
            return observation
        evidence = observation.get("evidence") or {}
        last_failure_lower = str(evidence.get("last_failure_error") or "").lower()
        is_auth_or_quota_failure = any(
            token in last_failure_lower
            for token in ("401", "unauthorized", "forbidden", "quota", "rate limit", "credit", "billing")
        )
        if (
            observation.get("stage") == "VERIFYING"
            and observation.get("root_cause") == "no_recent_activity"
            and human_payload is None
            and evidence.get("attempt_id") is None
            and evidence.get("child_process_state") == "NONE"
            and not is_auth_or_quota_failure
        ):
            observation["evidence"]["semantic_model_status"] = "SKIPPED_DETERMINISTIC_VERIFYING_RETRY"
            observation["evidence"]["semantic_structured"] = {
                "classification": "runtime_remediation",
                "playbook": "none",
                "what_is_happening": "VERIFYING quedó detenido sin invocación activa ni proceso hijo vivo tras un fallo o pausa previa.",
                "why_it_is_happening": "El candidato ya fue validado para VERIFY pero no hay un reintento mecánico en curso.",
                "optimal_solution": "Encolar un reintento mecánico acotado para VERIFYING sobre el mismo candidato (hasta el límite de 3 intentos).",
                "recommended_action": "mechanical_retry",
                "human_notice": "",
                "suggested_options": [],
            }
            return observation
        selection = (
            settings.get("provider_id"),
            settings.get("harness_id"),
            settings.get("canonical_model_id"),
        )
        if not all(selection):
            observation["evidence"]["semantic_model_status"] = "NOT_CONFIGURED"
            return observation
        if not worktree_path or not Path(worktree_path).is_dir():
            observation["evidence"]["semantic_model_status"] = "WORKTREE_UNAVAILABLE"
            return observation
        try:
            from minime.config import (
                load_config,
                resolve_cli_invocation,
                resolve_provider_config,
                resolve_provider_role,
            )
            from minime.services.agent_runner import CliAgentRunner

            provider_id, harness_id, model_id = selection
            observation["evidence"].update(
                {
                    "semantic_model_provider_id": str(provider_id),
                    "semantic_model_harness_id": str(harness_id),
                    "semantic_model_id": str(model_id),
                }
            )
            app_config = load_config()
            _, provider_cfg = resolve_provider_config(str(harness_id), config=app_config)
            chosen_role = resolve_provider_role(
                provider_cfg,
                ("watchdog", "thinking", "reviewer", "execution"),
                fallback="thinking",
            )
            profile = resolve_cli_invocation(
                str(harness_id), chosen_role, config=app_config, model=str(model_id)
            )
            profile = replace(
                profile,
                canonical_provider_id=str(provider_id),
                harness_id=str(harness_id),
            )
            runner = CliAgentRunner(invocation=profile)
            prompt = (
                "Usa la skill canónica minime-sre-unblocker disponible en este worktree para diagnosticar "
                "este bloqueo. La skill limita las acciones a playbooks probados y preserva las decisiones "
                "humanas. En esta invocación eres diagnóstico: no respondas gates, no cambies archivos ni "
                "reintentes operaciones. Clasifica el bloqueo en una de estas tres vías: "
                "'runtime_remediation', 'human_decision_required' o 'structural_improvement_required'. "
                "Si no puede resolverse en runtime ('structural_improvement_required'), analiza qué está pasando, "
                "por qué está pasando y cuál es la solución óptima a nivel de código, skill o infraestructura para "
                "registrarlo en Mejora Continua. La pregunta y opciones originales se incluyen como evidencia; "
                "no las parafrasees ni sustituyas. Nota: este worktree corresponde a la rama del candidato bajo prueba "
                "(que puede ser anterior al código desplegado del orquestador en main); no diagnostiques código del "
                "scheduler o watchdog como ausente basándote en archivos antiguos del worktree.\n"
                "Responde en español con un único bloque JSON válido:\n"
                '{"classification":"runtime_remediation|human_decision_required|structural_improvement_required",'
                '"playbook":"A|B|C|D|E|F|G|none",'
                '"what_is_happening":"...",'
                '"why_it_is_happening":"...",'
                '"optimal_solution":"...",'
                '"recommended_action":"...",'
                '"human_notice":"...",'
                '"suggested_options":[]}\n'
                + json.dumps(
                    {
                        "project_id": observation["project_id"],
                        "run_id": observation["run_id"],
                        "change_name": observation["change_name"],
                        "stage": observation["stage"],
                        "candidate_sha": observation.get("candidate_sha"),
                        "root_cause_observed": observation["root_cause"],
                        "evidence": observation["evidence"],
                        "original_human_payload": human_payload,
                        "skill": "minime-sre-unblocker",
                    },
                    ensure_ascii=False,
                )
            )
            result = await runner.run(
                worktree_path=Path(worktree_path),
                prompt_context=prompt,
                timeout_seconds=90,
                project_id=str(observation["project_id"]),
                role="thinker",
                provider=str(harness_id),
                run_id=str(observation["run_id"]),
            )
            if (
                result.exit_code == 0
                and result.final_response_status == "COMPLETE"
                and result.final_response
            ):
                answer = redact_secrets(result.final_response).strip()[:4000]
                structured = self._parse_semantic_diagnosis(answer)
                observation["evidence"]["semantic_model_status"] = "COMPLETED"
                observation["evidence"]["semantic_analysis"] = answer
                if structured is not None:
                    structured = self._normalize_orphaned_readonly_stage_diagnosis(
                        observation, structured
                    )
                    observation["evidence"]["semantic_structured"] = structured
                    observation["improvement_suggestion"] = self._format_improvement_suggestion(
                        structured, fallback=answer
                    )
                else:
                    observation["improvement_suggestion"] = answer
            else:
                observation["evidence"]["semantic_model_status"] = "UNAVAILABLE"
                observation["evidence"].update(
                    {
                        "semantic_model_exit_code": result.exit_code,
                        "semantic_model_timed_out": bool(result.timed_out),
                        "semantic_model_final_response_status": result.final_response_status,
                        "semantic_model_provider_used": result.provider_used,
                        "semantic_model_profile_used": result.profile_used,
                        "semantic_model_model_used": result.model_used,
                        "semantic_model_final_response_source": result.final_response_source,
                        "semantic_model_stdout_line_count": len(result.stdout or []),
                        "semantic_model_stderr_line_count": len(result.stderr or []),
                        "semantic_model_output_truncated": bool(result.output_truncated),
                    }
                )
        except Exception as exc:
            observation["evidence"]["semantic_model_status"] = "UNAVAILABLE"
            observation["evidence"]["semantic_model_error"] = redact_secrets(type(exc).__name__)
        return observation

    @staticmethod
    def _parse_semantic_diagnosis(raw_text: str) -> dict[str, Any] | None:
        """Extract structured RCA fields if the model returned JSON, else None."""
        text = (raw_text or "").strip()
        if not text:
            return None
        candidates = [text]
        if "```" in text:
            for block in text.split("```"):
                cleaned = block.strip()
                if cleaned.startswith("json"):
                    cleaned = cleaned[4:].strip()
                if cleaned.startswith("{"):
                    candidates.insert(0, cleaned)
        for candidate in candidates:
            start = candidate.find("{")
            end = candidate.rfind("}")
            if start == -1 or end <= start:
                continue
            try:
                parsed = json.loads(candidate[start : end + 1])
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict) and parsed.get("classification") in {
                "runtime_remediation",
                "human_decision_required",
                "structural_improvement_required",
            }:
                raw_pb = str(parsed.get("playbook") or "none").strip().upper()
                parsed["playbook"] = (
                    raw_pb if raw_pb in {"A", "B", "C", "D", "E", "F", "G"} else "none"
                )
                return parsed
        return None

    @staticmethod
    def _normalize_orphaned_readonly_stage_diagnosis(
        observation: dict[str, Any], structured: dict[str, Any]
    ) -> dict[str, Any]:
        """Allow bounded mechanical_retry for proven-gone orphaned processes on read-only stages."""
        evidence = observation.get("evidence") or {}
        if (
            observation.get("root_cause") != "orphaned_stage_process"
            or observation.get("stage") not in {"PROPOSAL_REVIEW", "CODE_REVIEW", "VALIDATING"}
            or evidence.get("process_absence_proven") is not True
            or structured.get("classification") != "structural_improvement_required"
            or evidence.get("retry_exhausted") is True
        ):
            return structured
        combined = " ".join(
            str(structured.get(k) or "")
            for k in ("what_is_happening", "why_it_is_happening", "human_notice")
        ).lower()
        if any(tok in combined for tok in ("oauth", "401", "unauthorized", "quota", "budget", "rejected")):
            return structured
        return {
            **structured,
            "classification": "runtime_remediation",
            "playbook": "G",
            "recommended_action": "mechanical_retry",
        }

    @staticmethod
    def _format_improvement_suggestion(structured: dict[str, Any], *, fallback: str) -> str:
        """Format RCA fields for Mejora Continua without losing key context."""
        parts: list[str] = []
        what = str(structured.get("what_is_happening") or "").strip()
        why = str(structured.get("why_it_is_happening") or "").strip()
        solution = str(structured.get("optimal_solution") or "").strip()
        if what:
            parts.append(f"Qué está pasando: {what}")
        if why:
            parts.append(f"Por qué está pasando: {why}")
        if solution:
            parts.append(f"Solución óptima: {solution}")
        return ("\n\n".join(parts) if parts else fallback)[:4000]

    @staticmethod
    def _observation(
        run: Any,
        stage: str,
        root_cause: str,
        status: str,
        now: datetime,
        evidence: dict[str, Any],
        summary: str | None = None,
    ) -> dict[str, Any]:
        candidate_sha = getattr(run, "current_candidate_sha", None)
        candidate_generation = int(getattr(run, "current_generation", 1) or 1)
        event_identity = hashlib.sha256(
            json.dumps(
                {
                    "run_id": run.run_id,
                    "stage": str(stage),
                    "candidate_sha": candidate_sha,
                    "candidate_generation": candidate_generation,
                    "attempt_id": evidence.get("attempt_id"),
                    "gate_id": evidence.get("gate_id"),
                    "root_cause": root_cause,
                },
                sort_keys=True,
                ensure_ascii=False,
            ).encode()
        ).hexdigest()
        evidence = {**evidence, "event_identity": event_identity}
        return {
            "project_id": run.project_id,
            "run_id": run.run_id,
            "change_name": run.change_name,
            "stage": str(stage),
            "candidate_sha": candidate_sha,
            "candidate_generation": candidate_generation,
            "event_identity": event_identity,
            "status": status,
            "root_cause": root_cause,
            "affected_component": WatchdogObservationService._component_for_stage(stage),
            "summary": summary
            or "Hay evidencia concurrente o incompleta; no se ejecutó ninguna remediación.",
            "evidence": redact_secrets(evidence),
            "action": None,
            "action_result": {"status": "NOT_ATTEMPTED"},
            "improvement_suggestion": None,
        }
