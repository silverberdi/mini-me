"""Reconciliation Authority for observe-before-repeat external action reconciliation."""

from __future__ import annotations

import logging
from typing import Any

from minime.domain.enums import EventType, ExternalActionStatus, ExternalOutcome
from minime.domain.interfaces import PersistenceUnitOfWork
from minime.domain.models import Event, OrchestrationExternalAction

logger = logging.getLogger(__name__)


class ReconciliationAuthority:
    """Canonical authority for observe-before-repeat reconciliation of saga external actions."""

    def __init__(self, uow: PersistenceUnitOfWork):
        self.uow = uow

    def reconcile_observe_before_repeat(
        self,
        action_key: str,
        observed_result: Any,
        original_mutation_retry_authorized: bool = False,
    ) -> OrchestrationExternalAction:
        """Delegate to OrchestrationExternalActionRepository.reconcile_observe_before_repeat while preserving Stage B fail-closed evidence contracts."""
        action = self.uow.orchestration_external_actions.reconcile_observe_before_repeat(
            action_key=action_key,
            observed_result=observed_result,
            original_mutation_retry_authorized=original_mutation_retry_authorized,
        )
        event = Event(
            project_id="system",
            change_id=action_key,
            event_type=EventType.DURABLE_SAGA_ACTION_RECONCILED.value,
            payload={
                "action_key": action_key,
                "status": action.status.value,
                "remote_identifier": action.remote_identifier,
                "reconciled_at": action.reconciled_at.isoformat() if action.reconciled_at else None,
            },
        )
        self.uow.events.save(event)
        self.uow.commit()

        logger.info(
            "Reconciled action '%s': status -> %s (remote_id=%s)",
            action_key,
            action.status.value,
            action.remote_identifier,
        )
        return action

    def reconcile_proven_pre_dispatch_failure(
        self,
        action_key: str,
        *,
        provider_id: str,
        error_message: str,
        evidence: dict[str, Any],
    ) -> OrchestrationExternalAction:
        """Close an ambiguous action only with explicit no-invocation evidence.

        Capacity rejection occurs before a provider CLI is started.  This
        narrow recovery is the supported way to repair a persisted legacy
        AMBIGUOUS record; it never authorizes a generic retry of an unknown
        external mutation.
        """
        required = {
            "preflight_failure_proven": True,
            "cli_invocation_started": False,
            "active_process_observed": False,
            "duplicate_work_observed": False,
        }
        if any(evidence.get(key) is not value for key, value in required.items()):
            raise ValueError("Pre-dispatch recovery requires positive no-invocation evidence")
        if not provider_id:
            raise ValueError("Pre-dispatch recovery requires a provider identity")
        action = self.uow.orchestration_external_actions.get_by_action_key(action_key)
        if action is None:
            raise ValueError(f"External action '{action_key}' not found")
        if action.status != ExternalActionStatus.AMBIGUOUS:
            raise ValueError(
                f"Pre-dispatch recovery requires AMBIGUOUS action; found {action.status.value}"
            )
        payload = {
            **(action.result_payload or {}),
            **evidence,
            "failure_kind": "capacity_preflight",
            "provider_id": provider_id,
            "recovery": "proven_pre_dispatch_failure",
        }
        action = self.uow.orchestration_external_actions.update_status(
            action_key=action_key,
            status=ExternalActionStatus.FAILED,
            result_payload=payload,
            error_message=error_message,
        )
        self.uow.events.save(Event(
            project_id="system",
            change_id=action_key,
            event_type=EventType.DURABLE_SAGA_ACTION_RECONCILED.value,
            payload={
                "action_key": action_key,
                "status": action.status.value,
                "recovery": "proven_pre_dispatch_failure",
                "provider_id": provider_id,
                "evidence": payload,
            },
        ))
        self.uow.commit()
        logger.info("Reconciled proven pre-dispatch failure '%s'", action_key)
        return action

    def reconcile_issue_creation(
        self,
        github_adapter: Any,
        repository: str,
        operation_key: str,
        title: str,
    ) -> Any:
        """Search issues using exact comment marker `<!-- minime-opkey: <op_key> -->`. Title matching is forbidden."""
        from minime.domain.enums import ExternalReasonCode
        from minime.domain.models import ExternalActionResult

        marker = f"<!-- minime-opkey: {operation_key} -->"
        try:
            res = github_adapter.list_issues(repository, state="all")
            if res.outcome == ExternalOutcome.SUCCESS and res.data is not None:
                for issue in res.data:
                    body = issue.get("body") or ""
                    if marker in body:
                        num = issue.get("number")
                        url = (
                            issue.get("html_url") or f"https://github.com/{repository}/issues/{num}"
                        )
                        return ExternalActionResult(
                            outcome=ExternalOutcome.SUCCESS,
                            source_adapter="github",
                            reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
                            data={"number": num, "html_url": url},
                            external_id=str(num),
                        )
                return ExternalActionResult(
                    outcome=ExternalOutcome.FAILURE,
                    source_adapter="github",
                    reason_code=ExternalReasonCode.NOT_FOUND,
                    error_message=f"No issue found with marker '{operation_key}'",
                )
            elif res.outcome != ExternalOutcome.SUCCESS:
                return ExternalActionResult(
                    outcome=ExternalOutcome.UNKNOWN,
                    source_adapter="github",
                    reason_code=ExternalReasonCode.UNOBSERVABLE,
                    error_message=str(
                        getattr(res, "error_message", "Listing issues returned non-success outcome.")
                    ),
                )
        except Exception as exc:
            logger.warning(
                "Failed to list issues during reconciliation for '%s': %s", operation_key, exc
            )
            return ExternalActionResult(
                outcome=ExternalOutcome.UNKNOWN,
                source_adapter="github",
                reason_code=ExternalReasonCode.UNOBSERVABLE,
                error_message=f"Exception during issue list reconciliation: {exc}",
            )

        return ExternalActionResult(
            outcome=ExternalOutcome.UNKNOWN,
            source_adapter="github",
            reason_code=ExternalReasonCode.UNOBSERVABLE,
            error_message=f"Unobservable issue listing for '{operation_key}'",
        )
