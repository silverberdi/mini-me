"""Operator-requested cancellation of an active orchestration Run."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from minime.domain.enums import (
    EventType,
    ExternalOutcome,
    JobStatus,
    OperatorActionStatus,
    OperatorActionType,
    OrchestrationStopOutcome,
)
from minime.domain.models import Event, OperatorActionRecord, OrchestrationStageEvent
from minime.services.agent_confinement import (
    process_group_state,
    process_identity,
    process_identity_state,
)
from minime.services.worktree_manager import WorktreeManager
from minime.services.durable_sequential_dispatch import DurableSequentialDispatcher


class RunCancellationError(ValueError):
    """The requested Run cannot be safely cancelled in its current state."""


class RunCancellationService:
    def __init__(self, uow: Any):
        self.uow = uow

    async def cancel(
        self,
        *,
        project_id: str,
        run_id: str,
        reason: str,
        actor_identity: str,
        source_interface: str,
        idempotency_key: str,
    ) -> dict[str, Any]:
        reason = reason.strip()
        if not reason:
            raise RunCancellationError("A cancellation reason is required.")
        if not idempotency_key.strip() or len(idempotency_key) > 128:
            raise RunCancellationError("A valid idempotency key is required.")

        prior = self.uow.operator_actions.get_by_request_id(idempotency_key)
        if prior:
            result = self._reuse_prior_action(
                prior,
                project_id=project_id,
                run_id=run_id,
                reason=reason,
            )
            if result.get("workspace_cleanup") == "PENDING":
                return await self._retry_cleanup(prior, result, project_id, run_id)
            return result

        run = self.uow.orchestration_runs.get_for_update(run_id)
        if run is None or run.project_id != project_id:
            raise RunCancellationError("Run not found for this project.")

        # Recheck after acquiring the Run lock so a concurrent identical request
        # observes the first transaction's durable result.
        prior = self.uow.operator_actions.get_by_request_id(idempotency_key)
        if prior:
            result = self._reuse_prior_action(
                prior,
                project_id=project_id,
                run_id=run_id,
                reason=reason,
            )
            if result.get("workspace_cleanup") == "PENDING":
                return await self._retry_cleanup(prior, result, project_id, run_id)
            return result

        if not run.is_active or run.stop_outcome in {
            OrchestrationStopOutcome.COMPLETED,
            OrchestrationStopOutcome.FAILED,
            OrchestrationStopOutcome.CANCELLED,
        }:
            raise RunCancellationError("Run is inactive or already terminal.")
        if run.active_job_id:
            raise RunCancellationError("Run still has an active job; cancellation was not applied.")

        cancelled_at = datetime.now(UTC)
        details = dict(run.stop_details or {})
        details["cancellation"] = {
            "actor": actor_identity,
            "reason": reason,
            "previous_stop_reason": run.stop_reason,
            "cancelled_at": cancelled_at.isoformat(),
            "idempotency_key": idempotency_key,
            "source_interface": source_interface,
        }
        self.uow.orchestration_runs.update_stop_outcome(
            run_id=run_id,
            stop_outcome=OrchestrationStopOutcome.CANCELLED,
            human_gate=None,
            stop_reason=reason,
            stop_details=details,
            is_active=False,
        )

        result: dict[str, Any] = {
            "status": "CANCELLED",
            "project_id": project_id,
            "run_id": run_id,
            "change_name": run.change_name,
            "workspace_cleanup": "PENDING",
        }
        action = OperatorActionRecord(
            action_request_id=idempotency_key,
            project_id=project_id,
            change_name=run.change_name,
            run_id=run_id,
            action_type=OperatorActionType.CANCEL,
            actor_identity=actor_identity,
            source_interface=source_interface,
            precondition_stage=run.current_stage.value,
            precondition_gate=(run.human_gate.value if run.human_gate else None),
            status=OperatorActionStatus.COMPLETED,
            summary="Cancelled an active Run with no active stage job.",
            resulting_stage=run.current_stage.value,
            resulting_outcome=OrchestrationStopOutcome.CANCELLED.value,
            resulting_gate=None,
            parameters_json={"reason": reason},
            result_payload_json=result,
        )
        self.uow.operator_actions.save(action)
        self.uow.orchestration_stage_events.save(
            OrchestrationStageEvent(
                run_id=run_id,
                from_stage=run.current_stage,
                to_stage=run.current_stage,
                event_type="RUN_CANCELLED",
                transition_key=f"run-cancel:{idempotency_key}",
                evidence_references={"actor": actor_identity, "reason": reason},
                actor=actor_identity,
            )
        )
        released_dispatch_claims = 0
        if hasattr(self.uow, "session"):
            released_dispatch_claims = DurableSequentialDispatcher(self.uow.session).release_run(run_id)
            result["released_dispatch_claims"] = released_dispatch_claims
        self.uow.commit()

        try:
            cleanup_status, cleanup_detail = await self._cleanup_owned_worktrees(project_id, run_id)
        except Exception as exc:  # cleanup failure must not undo the durable cancellation
            cleanup_status, cleanup_detail = "PENDING", type(exc).__name__
        result["workspace_cleanup"] = cleanup_status
        if cleanup_detail:
            result["workspace_cleanup_detail"] = cleanup_detail
        action.result_payload_json = result
        if cleanup_status == "PENDING":
            updated = self.uow.orchestration_runs.get_by_id(run_id)
            updated_details = dict(updated.stop_details or {}) if updated else {}
            updated_cancel = dict(updated_details.get("cancellation") or {})
            updated_cancel["workspace_cleanup"] = cleanup_status
            if cleanup_detail:
                updated_cancel["workspace_cleanup_detail"] = cleanup_detail
            updated_details["cancellation"] = updated_cancel
            if updated:
                updated.stop_details = updated_details
                self.uow.orchestration_runs.save(updated)
        self.uow.operator_actions.save(action)
        self.uow.commit()
        return result

    async def _retry_cleanup(
        self,
        action: OperatorActionRecord,
        result: dict[str, Any],
        project_id: str,
        run_id: str,
    ) -> dict[str, Any]:
        try:
            cleanup_status, cleanup_detail = await self._cleanup_owned_worktrees(project_id, run_id)
        except Exception as exc:  # keep the terminal Run and surface a retryable cleanup state
            cleanup_status, cleanup_detail = "PENDING", type(exc).__name__
        result["workspace_cleanup"] = cleanup_status
        if cleanup_detail:
            result["workspace_cleanup_detail"] = cleanup_detail
        else:
            result.pop("workspace_cleanup_detail", None)
        run = self.uow.orchestration_runs.get_by_id(run_id)
        if run:
            details = dict(run.stop_details or {})
            cancellation = dict(details.get("cancellation") or {})
            cancellation["workspace_cleanup"] = cleanup_status
            if cleanup_detail:
                cancellation["workspace_cleanup_detail"] = cleanup_detail
            else:
                cancellation.pop("workspace_cleanup_detail", None)
            details["cancellation"] = cancellation
            run.stop_details = details
            self.uow.orchestration_runs.save(run)
        action.result_payload_json = result
        self.uow.operator_actions.save(action)
        self.uow.commit()
        return result

    @staticmethod
    def _reuse_prior_action(
        action: OperatorActionRecord,
        *,
        project_id: str,
        run_id: str,
        reason: str,
    ) -> dict[str, Any]:
        if (
            action.action_type != OperatorActionType.CANCEL
            or action.project_id != project_id
            or action.run_id != run_id
            or action.parameters_json.get("reason") != reason
        ):
            raise RunCancellationError("Idempotency key is already bound to another action.")
        if action.status != OperatorActionStatus.COMPLETED:
            raise RunCancellationError("The original cancellation action is not complete.")
        return dict(action.result_payload_json or {})

    async def _cleanup_owned_worktrees(self, project_id: str, run_id: str) -> tuple[str, str | None]:
        ownership_repo = getattr(self.uow, "orchestration_worktree_ownerships", None)
        if ownership_repo is None:
            return "PENDING", "Durable worktree ownership repository is unavailable."
        owners = [
            owner
            for owner in ownership_repo.list_by_project(project_id)
            if owner.run_id == run_id
        ]
        if not owners:
            return "NOT_REQUIRED", None
        binding_repo = getattr(self.uow, "project_managed_repository_bindings", None)
        binding = binding_repo.get_by_project_id(project_id) if binding_repo else None
        if not binding or not binding.managed_repository_root:
            return "PENDING", "Verified managed repository binding is unavailable."

        manager = WorktreeManager(Path(binding.managed_repository_root), uow=self.uow)
        failures: list[str] = []
        for owner in owners:
            if owner.run_id != run_id or owner.project_id != project_id:
                failures.append("A worktree owner did not match the cancelled Run.")
                continue
            outcome = await manager.remove_clean_worktree_path(
                owner.canonical_worktree_path,
                owner.job_id,
                project_id,
            )
            if outcome.outcome != ExternalOutcome.SUCCESS:
                failures.append(outcome.reason_code.value if outcome.reason_code else "cleanup_failed")
        if failures:
            return "PENDING", ", ".join(sorted(set(failures)))
        return "CLEANED", None

    @staticmethod
    def _process_proven_gone(proc_info: Any, current_proc: dict[str, Any]) -> bool:
        """Return True only when persisted process identity is proven dead or from a prior boot."""
        if not isinstance(proc_info, dict) or not isinstance(current_proc, dict):
            return False
        if (
            proc_info.get("status") != "AVAILABLE"
            or current_proc.get("status") != "AVAILABLE"
            or not current_proc.get("host")
            or not current_proc.get("boot_id")
            or proc_info.get("host") != current_proc.get("host")
            or not proc_info.get("boot_id")
        ):
            return False
        if proc_info["boot_id"] != current_proc["boot_id"]:
            return True
        return (
            process_identity_state(proc_info) == "GONE"
            and process_group_state(proc_info.get("pgid")) == "GONE"
        )

    def reconcile_orphaned_stage_invocation(
        self,
        *,
        project_id: str,
        run_id: str,
        reason: str,
        actor_identity: str,
        source_interface: str,
        idempotency_key: str,
    ) -> dict[str, Any]:
        """Close orphaned stage invocation, release expired claims, and unbind stale job."""
        reason = reason.strip()
        if not reason:
            raise RunCancellationError("A reconciliation reason is required.")
        if not idempotency_key.strip() or len(idempotency_key) > 128:
            raise RunCancellationError("A valid idempotency key is required.")

        prior = self.uow.operator_actions.get_by_request_id(idempotency_key)
        if prior:
            if (
                prior.action_type != OperatorActionType.RECOVER_LOCKS
                or prior.project_id != project_id
                or prior.run_id != run_id
                or prior.parameters_json.get("reason") != reason
            ):
                raise RunCancellationError("Idempotency key is already bound to another action.")
            if prior.status != OperatorActionStatus.COMPLETED:
                raise RunCancellationError("The original reconciliation action is not complete.")
            return dict(prior.result_payload_json or {})

        run = self.uow.orchestration_runs.get_for_update(run_id)
        if run is None or run.project_id != project_id:
            raise RunCancellationError("Run not found for this project.")

        prior = self.uow.operator_actions.get_by_request_id(idempotency_key)
        if prior:
            if (
                prior.action_type != OperatorActionType.RECOVER_LOCKS
                or prior.project_id != project_id
                or prior.run_id != run_id
                or prior.parameters_json.get("reason") != reason
            ):
                raise RunCancellationError("Idempotency key is already bound to another action.")
            if prior.status != OperatorActionStatus.COMPLETED:
                raise RunCancellationError("The original reconciliation action is not complete.")
            return dict(prior.result_payload_json or {})

        if not run.is_active or run.stop_outcome in {
            OrchestrationStopOutcome.COMPLETED,
            OrchestrationStopOutcome.FAILED,
            OrchestrationStopOutcome.CANCELLED,
        }:
            raise RunCancellationError("Run is inactive or already terminal.")

        stage_events = self.uow.orchestration_stage_events.list_by_run(run_id)
        starts: dict[str, tuple[OrchestrationStageEvent, dict[str, Any]]] = {}
        process_starts: dict[str, dict[str, Any]] = {}
        terminal: set[str] = set()
        for ev in stage_events:
            refs = ev.evidence_references or {}
            attempt_id = str(refs.get("attempt_id") or "")
            if not attempt_id:
                continue
            if ev.event_type == "STAGE_INVOCATION_STARTED":
                starts[attempt_id] = (ev, refs)
            elif ev.event_type == "STAGE_INVOCATION_PROCESS_STARTED":
                process_starts[attempt_id] = refs
            elif ev.event_type in {
                "STAGE_INVOCATION_COMPLETED",
                "STAGE_INVOCATION_HUMAN_REQUIRED",
                "STAGE_INVOCATION_FAILED",
                "STAGE_INVOCATION_ABANDONED",
            }:
                terminal.add(attempt_id)

        open_attempts = [
            (attempt_id, ev, refs)
            for attempt_id, (ev, refs) in starts.items()
            if attempt_id not in terminal
        ]
        claims_repo = getattr(self.uow, "claims", None)
        for run_claim_key in (f"run:{run_id}", f"orchestration-run:{run_id}"):
            run_claim = claims_repo.get_by_key(run_claim_key) if claims_repo else None
            if run_claim is not None and run_claim.is_active:
                raise RunCancellationError("Run still holds an active recovery claim lease.")

        current_proc = process_identity()
        claims_to_release: list[tuple[str, int]] = []
        for attempt_id, _ev, refs in open_attempts:
            claim_key = str(refs.get("claim_key") or "")
            if claim_key and claims_repo is not None:
                claim = claims_repo.get_by_key(claim_key)
                if claim is not None:
                    if claim.is_active:
                        raise RunCancellationError("Stage invocation claim lease is still active.")
                    if claim.released_at is None:
                        claims_to_release.append((claim.claim_key, claim.fence_token))
            coord_proc = refs.get("coordinator_process")
            if not self._process_proven_gone(coord_proc, current_proc):
                raise RunCancellationError(
                    "Stage coordinator process is still alive or indeterminate."
                )
            proc_refs = process_starts.get(attempt_id)
            if proc_refs is not None:
                wf_proc = proc_refs.get("process_identity")
                if not self._process_proven_gone(wf_proc, current_proc):
                    raise RunCancellationError(
                        "Stage workflow process is still alive or indeterminate."
                    )

        ext_repo = getattr(self.uow, "orchestration_external_actions", None)
        if ext_repo is not None:
            for action in ext_repo.list_by_run(run_id):
                action_status = getattr(action.status, "value", action.status)
                if action_status in {"RESERVED", "IN_PROGRESS", "DISPATCHED"} or action.remote_identifier:
                    raise RunCancellationError(
                        "Run has pending or remote external action effects."
                    )

        res_repo = getattr(self.uow, "budget_reservations", None)
        reservations_to_cancel = []
        if res_repo is not None and hasattr(res_repo, "list_by_project"):
            for res in res_repo.list_by_project(project_id):
                if res.run_id != run_id:
                    continue
                if res.consumed_requests > 0 or res.consumed_amount_usd > 0:
                    raise RunCancellationError(
                        "Run has consumed provider budget effects that require settlement."
                    )
                if res.status == "RESERVED":
                    reservations_to_cancel.append(res)

        if not open_attempts and not run.active_job_id and not claims_to_release:
            raise RunCancellationError("Run has no orphaned stage invocation or bound job to reconcile.")

        now = datetime.now(UTC)
        abandoned_attempt_ids: list[str] = []
        for attempt_id, start_ev, refs in open_attempts:
            abandoned_attempt_ids.append(attempt_id)
            self.uow.orchestration_stage_events.save(
                OrchestrationStageEvent(
                    run_id=run_id,
                    from_stage=start_ev.from_stage,
                    to_stage=start_ev.to_stage,
                    event_type="STAGE_INVOCATION_ABANDONED",
                    actor=actor_identity,
                    evidence_references={
                        "attempt_id": attempt_id,
                        "claim_key": refs.get("claim_key"),
                        "reason": reason,
                        "process_absence_proven": True,
                        "idempotency_key": idempotency_key,
                    },
                )
            )

        released_claims: list[str] = []
        if claims_repo is not None and hasattr(claims_repo, "release_expired_claim"):
            for claim_key, fence_token in claims_to_release:
                if claims_repo.release_expired_claim(claim_key, expected_fence_token=fence_token):
                    released_claims.append(claim_key)
            orch_claim = claims_repo.get_by_key(f"orchestration-run:{run_id}")
            if orch_claim is not None and not orch_claim.is_active and orch_claim.released_at is None:
                if claims_repo.release_expired_claim(
                    orch_claim.claim_key, expected_fence_token=orch_claim.fence_token
                ):
                    released_claims.append(orch_claim.claim_key)

        unbound_job_id: str | None = None
        if run.active_job_id:
            unbound_job_id = run.active_job_id
            jobs_repo = getattr(self.uow, "jobs", None)
            if jobs_repo is not None:
                job = jobs_repo.get_by_id(unbound_job_id)
                if job is not None and job.status not in {
                    JobStatus.COMPLETED,
                    JobStatus.FAILED,
                    JobStatus.CANCELLED,
                }:
                    job.status = JobStatus.CANCELLED
                    job.error_message = f"Orphaned stage reconciled: {reason}"
                    job.updated_at = now
                    jobs_repo.save(job)
            self.uow.orchestration_runs.update_active_job(run_id, None)

        cancelled_reservations: list[str] = []
        for res in reservations_to_cancel:
            res.status = "CANCELLED"
            res.updated_at = now
            res_repo.save(res)
            cancelled_reservations.append(res.reservation_id)

        result: dict[str, Any] = {
            "status": "RECONCILED",
            "project_id": project_id,
            "run_id": run_id,
            "abandoned_attempts": abandoned_attempt_ids,
            "released_claims": released_claims,
            "unbound_job_id": unbound_job_id,
            "cancelled_reservations": cancelled_reservations,
            "reconciled_at": now.isoformat(),
        }
        self.uow.operator_actions.save(
            OperatorActionRecord(
                action_request_id=idempotency_key,
                action_type=OperatorActionType.RECOVER_LOCKS,
                actor_identity=actor_identity,
                source_interface=source_interface,
                project_id=project_id,
                run_id=run_id,
                job_id=unbound_job_id,
                change_name=run.change_name,
                status=OperatorActionStatus.COMPLETED,
                precondition_stage=run.current_stage.value,
                resulting_stage=run.current_stage.value,
                summary=f"Orphaned stage invocation reconciled: {reason}",
                parameters_json={"reason": reason, "idempotency_key": idempotency_key},
                result_payload_json=result,
            )
        )
        events_repo = getattr(self.uow, "events", None)
        if events_repo is not None:
            events_repo.save(
                Event(
                    event_type=EventType.OPERATOR_ACTION_EXECUTED,
                    project_id=project_id,
                    job_id=unbound_job_id,
                    change_id=run.change_name,
                    payload={
                        "action_type": OperatorActionType.RECOVER_LOCKS.value,
                        "run_id": run_id,
                        "actor": actor_identity,
                        "source_interface": source_interface,
                        "abandoned_attempts": abandoned_attempt_ids,
                        "released_claims": released_claims,
                        "unbound_job_id": unbound_job_id,
                    },
                    timestamp=now,
                )
            )
        self.uow.commit()
        return result
