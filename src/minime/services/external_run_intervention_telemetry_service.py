"""Authenticated, append-only registration of out-of-band Run interventions."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from minime.domain.enums import OrchestrationStage
from minime.domain.models import OrchestrationStageEvent, utc_now
from minime.logging import redact_secrets


class ExternalInterventionError(ValueError):
    """A submitted intervention is not valid for the durable Run identity."""


@dataclass(frozen=True)
class ExternalInterventionRegistration:
    event: OrchestrationStageEvent
    replayed: bool = False

    def as_dict(self) -> dict[str, Any]:
        refs = dict(self.event.evidence_references)
        return {
            "event_id": self.event.event_id,
            "idempotency_id": refs["idempotency_id"],
            "project_id": refs["project_id"],
            "run_id": self.event.run_id,
            "stage": self.event.to_stage.value,
            "attempt_id": refs.get("attempt_id"),
            "actor": self.event.actor,
            "declared_agent": refs.get("declared_agent"),
            "classification": refs["classification"],
            "created_at": self.event.created_at,
            "evidence": refs.get("evidence", {}),
            "replayed": self.replayed,
        }


class ExternalRunInterventionTelemetryService:
    """Validate and append audit facts without touching operational Run state."""

    EVENT_TYPE = "EXTERNAL_INTERVENTION_RECORDED"
    _SENSITIVE_KEYS = {"token", "secret", "password", "prompt", "raw_log", "logs", "credential"}

    def __init__(self, uow: Any) -> None:
        self.uow = uow

    def register(
        self,
        *,
        project_id: str,
        run_id: str,
        stage: str,
        idempotency_id: str,
        reason: str,
        action: str,
        evidence: dict[str, Any],
        actor: str,
        attempt_id: str | None = None,
        declared_agent: str | None = None,
    ) -> ExternalInterventionRegistration:
        project_id = self._required(project_id, "project_id", 64)
        run_id = self._required(run_id, "run_id", 64)
        idempotency_id = self._required(idempotency_id, "idempotency_id", 128)
        reason = self._required(reason, "reason", 500)
        action = self._required(action, "action", 500)
        actor = self._required(actor, "actor", 255)
        stage_value = self._stage(stage)
        run = self._run(run_id, project_id)
        self._validate_stage(run, stage_value)
        self._validate_attempt(run_id, stage_value, attempt_id)
        safe_evidence = self._sanitize_evidence(evidence)
        transition_key = self._transition_key(idempotency_id)

        existing = self._find_by_idempotency(idempotency_id)
        if existing is not None:
            refs = existing.evidence_references
            if (refs.get("project_id"), existing.run_id, refs.get("stage")) != (
                project_id, run_id, stage_value.value
            ):
                raise ExternalInterventionError("idempotency ID is bound to a different Run identity")
            return ExternalInterventionRegistration(existing, replayed=True)

        if self._find_transition(transition_key) is not None:
            raise ExternalInterventionError("idempotency ID conflicts with an existing ledger event")
        classification = self.classify(
            project_id=project_id,
            run_id=run_id,
            stage=stage_value.value,
            attempt_id=attempt_id,
            action=action,
            evidence=safe_evidence,
            origin="external",
        )
        refs = {
            "idempotency_id": idempotency_id,
            "project_id": project_id,
            "stage": stage_value.value,
            "attempt_id": attempt_id,
            "declared_agent": declared_agent,
            "reason": reason,
            "action": action,
            "origin": "external",
            "classification": classification["classification"],
            "result_linked": classification["result_linked"],
            "evidence": safe_evidence,
        }
        event = OrchestrationStageEvent(
            run_id=run_id,
            from_stage=stage_value,
            to_stage=stage_value,
            event_type=self.EVENT_TYPE,
            transition_key=transition_key,
            evidence_references=refs,
            actor=actor,
            # Audit chronology is server-controlled; client observations are
            # evidence only and can never rewrite the append-only ledger time.
            created_at=utc_now(),
        )
        self.uow.orchestration_stage_events.save(event)
        return ExternalInterventionRegistration(event)

    @staticmethod
    def classify(
        *, project_id: str, run_id: str, stage: str, attempt_id: str | None,
        action: str, evidence: dict[str, Any], origin: str = "external",
    ) -> dict[str, Any]:
        if origin == "watchdog":
            return {"classification": "watchdog_recovery", "result_linked": True}
        result_run = evidence.get("result_run_id") or evidence.get("run_id")
        result_stage = str(evidence.get("result_stage") or evidence.get("stage") or "").upper()
        result_attempt = evidence.get("result_attempt_id") or evidence.get("attempt_id")
        result_status = str(evidence.get("result_status") or evidence.get("status") or "").upper()
        linked = result_run == run_id and result_stage == stage.upper()
        if attempt_id is not None:
            linked = linked and result_attempt == attempt_id
        if not linked:
            return {"classification": "ambiguous" if result_run or result_stage else "attempt", "result_linked": False}
        if not action.strip() or result_status not in {"SUCCESS", "SUCCEEDED", "COMPLETE", "COMPLETED", "RESOLVED"}:
            return {"classification": "unverified", "result_linked": False}
        return {"classification": "confirmed", "result_linked": True}

    def _run(self, run_id: str, project_id: str) -> Any:
        run = self.uow.orchestration_runs.get_by_id(run_id)
        if run is None or str(run.project_id) != project_id:
            raise ExternalInterventionError("Run does not belong to project")
        return run

    def _validate_stage(self, run: Any, stage: OrchestrationStage) -> None:
        current = getattr(getattr(run, "current_stage", None), "value", getattr(run, "current_stage", None))
        if str(current).upper() == stage.value:
            return
        events = self.uow.orchestration_stage_events.list_by_run(run.run_id)
        if any(
            str(getattr(getattr(event, field, None), "value", getattr(event, field, None))).upper() == stage.value
            for event in events for field in ("from_stage", "to_stage")
        ):
            return
        raise ExternalInterventionError("stage does not correspond to the Run")

    def _validate_attempt(self, run_id: str, stage: OrchestrationStage, attempt_id: str | None) -> None:
        if attempt_id is None:
            return
        events = self.uow.orchestration_stage_events.list_by_run(run_id)
        if not any(
            (getattr(event, "evidence_references", {}) or {}).get("attempt_id") == attempt_id
            and str(getattr(getattr(event, "to_stage", None), "value", getattr(event, "to_stage", None))).upper() == stage.value
            for event in events
        ):
            raise ExternalInterventionError("attempt does not correspond to the Run stage")

    def _find_by_idempotency(self, value: str) -> OrchestrationStageEvent | None:
        runs = self.uow.orchestration_runs.list_runs()
        for run in runs:
            for event in self.uow.orchestration_stage_events.list_by_run(run.run_id):
                refs = getattr(event, "evidence_references", {}) or {}
                if event.event_type == self.EVENT_TYPE and refs.get("idempotency_id") == value:
                    return event
        return None

    def _find_transition(self, value: str) -> OrchestrationStageEvent | None:
        return self.uow.orchestration_stage_events.get_by_transition_key(value)

    @classmethod
    def _sanitize_evidence(cls, evidence: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(evidence, dict):
            raise ExternalInterventionError("evidence must be an object")
        def clean(value: Any, key: str = "") -> Any:
            if key.lower() in cls._SENSITIVE_KEYS or any(part in key.lower() for part in cls._SENSITIVE_KEYS):
                raise ExternalInterventionError("evidence contains prohibited sensitive material")
            if isinstance(value, dict):
                return {str(k): clean(v, str(k)) for k, v in value.items()}
            if isinstance(value, list):
                return [clean(item, key) for item in value]
            if isinstance(value, str):
                return redact_secrets(value)
            if value is None or isinstance(value, (bool, int, float)):
                return value
            raise ExternalInterventionError("evidence contains unsupported data")
        return clean(evidence)

    @staticmethod
    def _required(value: str, name: str, maximum: int) -> str:
        if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
            raise ExternalInterventionError(f"{name} is required")
        return value.strip()

    @staticmethod
    def _stage(value: str) -> OrchestrationStage:
        try:
            return OrchestrationStage(str(value).strip().upper())
        except ValueError as exc:
            raise ExternalInterventionError("unknown orchestration stage") from exc

    @staticmethod
    def _transition_key(idempotency_id: str) -> str:
        digest = hashlib.sha256(idempotency_id.encode()).hexdigest()
        return f"external-intervention:{digest}"
