"""Durable, project-scoped admission for one orchestration stage.

The dispatcher owns only the short admission transaction.  Native OpenSpec
execution remains outside this service and receives the returned identity.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Callable
from uuid import uuid4

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from minime.db.models import (
    OrchestrationExternalActionModel,
    OrchestrationRunModel,
    OrchestrationStageEventModel,
    ProjectModel,
    RecoveryClaimModel,
)
from minime.domain.exceptions import StaleClaimError
from minime.services.agent_confinement import process_identity as local_identity
from minime.services.agent_confinement import process_identity_state

LEGACY_GLOBAL_CLAIM_KEY = "dispatch:global:sequential"
# Kept as an import-compatible name for older callers; new claims never use it.
GLOBAL_CLAIM_KEY = LEGACY_GLOBAL_CLAIM_KEY
PROJECT_CLAIM_PREFIX = "dispatch:project:"


@dataclass(frozen=True)
class DispatchLease:
    project_id: str
    run_id: str
    stage: str
    generation: int
    candidate_sha: str | None
    claim_key: str
    owner_instance_id: str
    fence_token: int
    global_fence_token: int
    attempt_id: str
    attempt_number: int


@dataclass(frozen=True)
class DispatchDecision:
    status: str
    reason: str | None = None
    lease: DispatchLease | None = None


@dataclass(frozen=True)
class RecoveryObservation:
    project_id: str
    run_id: str
    claim_key: str
    status: str
    reason: str
    lease: DispatchLease | None = None


class DurableSequentialDispatcher:
    """PostgreSQL authority for stage admission and fenced terminal writes."""

    def __init__(self, session: Session, *, lease_seconds: int = 120) -> None:
        self.session = session
        self.lease_seconds = lease_seconds

    def take(
        self,
        *,
        run_id: str,
        project_id: str | None = None,
        stage: str,
        generation: int,
        candidate_sha: str | None,
        owner_instance_id: str | None = None,
        process_identity: dict[str, Any] | None = None,
    ) -> DispatchDecision:
        """Atomically admit one stage, or persist a durable wait observation."""
        owner = owner_instance_id or f"dispatcher:{uuid4()}"
        if project_id is None:
            project_id = self.session.scalar(
                select(OrchestrationRunModel.project_id).where(OrchestrationRunModel.id == run_id)
            )
        if not project_id:
            return DispatchDecision("WAIT", "run_inactive")
        project_claim_key = self.project_claim_key(project_id)
        # The transaction-scoped lock serializes admission only within a project.
        project_lock_acquired = self.session.scalar(
            text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": project_claim_key},
        )
        if not project_lock_acquired:
            # Admission must never wait behind an unrelated request/repair
            # transaction.  The next durable reconciliation will retry this
            # identity; record the refusal now so FIFO position is preserved.
            self._event(run_id, stage, "DISPATCH_WAITING", {
                "dispatch_status": "WAITING",
                "reason": "project_concurrency_capacity",
                "stage": stage,
                "generation": generation,
                "candidate_sha": candidate_sha,
            })
            return DispatchDecision("WAIT", "project_concurrency_capacity")
        run = self.session.scalars(
            select(OrchestrationRunModel)
            .where(OrchestrationRunModel.id == run_id)
            .execution_options(populate_existing=True).with_for_update()
        ).first()
        if run is None or not run.is_active:
            return DispatchDecision("WAIT", "run_inactive")

        if (run.current_stage, run.current_generation or 1, run.current_candidate_sha) != (
                stage, generation, candidate_sha):
            return DispatchDecision("WAIT", "run_identity_changed")
        if self._completed_identity(run_id, stage, generation, candidate_sha):
            return DispatchDecision("WAIT", "dispatch_already_completed")
        now = datetime.now(UTC)
        project_policy = self._project_policy(project_id)
        shared_resource = self._shared_resource(project_policy)
        if shared_resource is not None:
            resource_id, capacity = shared_resource
            resource_lock = self.session.scalar(
                text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key, 0))"),
                {"key": f"dispatch:resource:{resource_id}"},
            )
            if not resource_lock:
                self._event(run_id, stage, "DISPATCH_WAITING", {
                    "dispatch_status": "WAITING",
                    "reason": "shared_resource_lock",
                    "resource_id": resource_id,
                    "resource_capacity": capacity,
                })
                return DispatchDecision("WAIT", "shared_resource_lock")
        active = self.session.scalars(
            select(RecoveryClaimModel)
            .where(
                RecoveryClaimModel.claim_key == project_claim_key,
                RecoveryClaimModel.released_at.is_(None),
            )
        ).first()
        if active and active.owner_instance_id == owner:
            key = self.claim_key(project_id, run_id, stage, generation, candidate_sha)
            owned = self.session.get(RecoveryClaimModel, key)
            if (not owned or owned.owner_instance_id != owner or owned.released_at
                    or min(owned.lease_expires_at, active.lease_expires_at) <= now):
                return DispatchDecision("WAIT", "project_concurrency_capacity")
        active_project_ids = self._active_project_claim_project_ids(now)
        current_claim_is_owned = active is not None and active.owner_instance_id == owner
        sequential_fallback_enabled = self._sequential_fallback_enabled()
        if sequential_fallback_enabled:
            fallback_lock = self.session.scalar(
                text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key, 0))"),
                {"key": GLOBAL_CLAIM_KEY},
            )
            if not fallback_lock:
                self._event(run_id, stage, "DISPATCH_WAITING", {
                    "dispatch_status": "WAITING",
                    "reason": "sequential_fallback_lock",
                })
                return DispatchDecision("WAIT", "sequential_fallback_lock")
            # Re-read after acquiring the global transaction lock so two
            # scheduler sessions cannot both observe an empty fallback scope.
            active_project_ids = self._active_project_claim_project_ids(now)
        if not current_claim_is_owned and shared_resource is not None:
            resource_id, capacity = shared_resource
            occupied = sum(
                1 for candidate_id in active_project_ids
                if self._shared_resource(self._project_policy(candidate_id)) == shared_resource
            )
            if occupied >= capacity:
                self._event(run_id, stage, "DISPATCH_WAITING", {
                    "dispatch_status": "WAITING",
                    "reason": "shared_resource_capacity",
                    "resource_id": resource_id,
                    "resource_capacity": capacity,
                    "resource_occupied": occupied,
                })
                return DispatchDecision("WAIT", "shared_resource_capacity")
        if not current_claim_is_owned and sequential_fallback_enabled:
            other_active = [candidate_id for candidate_id in active_project_ids if candidate_id != project_id]
            if other_active:
                self._event(run_id, stage, "DISPATCH_WAITING", {
                    "dispatch_status": "WAITING",
                    "reason": "sequential_fallback_capacity",
                    "active_project_ids": sorted(other_active),
                })
                return DispatchDecision("WAIT", "sequential_fallback_capacity")
        head = self._waiting(project_id) if active is None else []
        if (active and active.owner_instance_id != owner) or (head and head[0].id != run_id):
            self._event(run_id, stage, "DISPATCH_WAITING", {
                "dispatch_status": "WAITING",
                "reason": "project_concurrency_capacity",
                "stage": stage,
                "generation": generation,
                "candidate_sha": candidate_sha,
            })
            return DispatchDecision("WAIT", "project_concurrency_capacity")

        if not self._effects_resolved(run_id, stage, run_id):
            return DispatchDecision("WAIT", "ambiguous_external_effect")
        claim_key = self.claim_key(project_id, run_id, stage, generation, candidate_sha)
        claim = self.session.scalars(
            select(RecoveryClaimModel)
            .where(RecoveryClaimModel.claim_key == claim_key)
            .with_for_update()
        ).first()
        if claim is not None and claim.released_at is None and claim.lease_expires_at > now:
            if claim.owner_instance_id != owner:
                self._event(run_id, stage, "DISPATCH_WAITING", {
                    "dispatch_status": "WAITING",
                    "reason": "stage_owned",
                    "stage": stage,
                    "generation": generation,
                    "candidate_sha": candidate_sha,
                })
                return DispatchDecision("WAIT", "stage_owned")
            return self._existing_lease(project_id, run_id, stage, generation, candidate_sha, claim)

        fence = (claim.fence_token + 1) if claim is not None else 1
        expires = now + timedelta(seconds=self.lease_seconds)
        if claim is None:
            claim = RecoveryClaimModel(
                claim_key=claim_key, fence_token=fence, owner_instance_id=owner,
                claimed_at=now, heartbeat_at=now, lease_expires_at=expires,
            )
            self.session.add(claim)
        else:
            claim.fence_token = fence
            claim.owner_instance_id = owner
            claim.claimed_at = now
            claim.heartbeat_at = now
            claim.lease_expires_at = expires
            claim.released_at = None

        project_claim = self.session.scalars(
            select(RecoveryClaimModel)
            .where(RecoveryClaimModel.claim_key == project_claim_key)
            .with_for_update()
        ).first()
        if project_claim is None:
            project_claim = RecoveryClaimModel(
                claim_key=project_claim_key, fence_token=1, owner_instance_id=owner,
                claimed_at=now, heartbeat_at=now, lease_expires_at=expires,
            )
            self.session.add(project_claim)
        else:
            project_claim.fence_token += 1
            project_claim.owner_instance_id = owner
            project_claim.heartbeat_at = now
            project_claim.lease_expires_at = expires
            project_claim.released_at = None

        self.session.flush()
        attempt_id = str(uuid4())
        attempt_number = fence
        self._event(run_id, stage, "DISPATCH_COMMITTED", {
            "dispatch_status": "DISPATCHED", "claim_key": claim_key,
            "fence_token": claim.fence_token, "attempt_id": attempt_id,
            "attempt_number": attempt_number, "generation": generation,
            "candidate_sha": candidate_sha,
            "process_identity": process_identity,
        })
        return DispatchDecision("DISPATCH", lease=DispatchLease(
            project_id, run_id, stage, generation, candidate_sha, claim_key, owner,
            claim.fence_token, project_claim.fence_token, attempt_id, attempt_number,
        ))

    @staticmethod
    def project_claim_key(project_id: str) -> str:
        return f"{PROJECT_CLAIM_PREFIX}{project_id}"

    def _project_policy(self, project_id: str) -> dict[str, Any]:
        row = self.session.get(ProjectModel, project_id)
        value = getattr(row, "execution_policy", None) if row is not None else None
        return value if isinstance(value, dict) else {}

    @staticmethod
    def _shared_resource(policy: dict[str, Any]) -> tuple[str, int] | None:
        resource = policy.get("shared_capacity_resource")
        capacity = policy.get("shared_capacity_limit")
        if not isinstance(resource, str) or not resource.strip():
            return None
        if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity < 1:
            return None
        return resource.strip(), capacity

    def _sequential_fallback_enabled(self) -> bool:
        policies = self.session.execute(select(ProjectModel.execution_policy)).all()
        return any(
            isinstance(row[0], dict) and bool(row[0].get("sequential_fallback_enabled"))
            for row in policies
        )

    def _active_project_claim_project_ids(self, now: datetime) -> set[str]:
        claims = self.session.scalars(
            select(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key.like(f"{PROJECT_CLAIM_PREFIX}%"),
                RecoveryClaimModel.released_at.is_(None),
                RecoveryClaimModel.lease_expires_at > now,
            )
        ).all()
        return {
            claim.claim_key[len(PROJECT_CLAIM_PREFIX):]
            for claim in claims
            if claim.claim_key.startswith(PROJECT_CLAIM_PREFIX)
        }

    @staticmethod
    def claim_key(project_id: str, run_id: str, stage: str, generation: int, candidate_sha: str | None) -> str:
        return f"dispatch:{project_id}:{run_id}:{stage}:{generation}:{candidate_sha or 'unavailable'}"

    def heartbeat(self, lease: DispatchLease) -> bool:
        if not self._valid(lease):
            return False
        now = datetime.now(UTC)
        result = self.session.execute(update(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key == lease.claim_key,
                RecoveryClaimModel.owner_instance_id == lease.owner_instance_id,
                RecoveryClaimModel.fence_token == lease.fence_token,
                RecoveryClaimModel.released_at.is_(None), RecoveryClaimModel.lease_expires_at > now,
            )
            .values(heartbeat_at=now, lease_expires_at=now + timedelta(seconds=self.lease_seconds))
        )
        project_result = self.session.execute(update(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key == self.project_claim_key(lease.project_id),
                RecoveryClaimModel.owner_instance_id == lease.owner_instance_id,
                RecoveryClaimModel.fence_token == lease.global_fence_token,
                RecoveryClaimModel.released_at.is_(None), RecoveryClaimModel.lease_expires_at > now,
            )
            .values(heartbeat_at=now, lease_expires_at=now + timedelta(seconds=self.lease_seconds))
        )
        return result.rowcount == 1 and project_result.rowcount == 1

    def complete(self, lease: DispatchLease, *, status: str, evidence: dict[str, Any]) -> None:
        if not self._valid(lease):
            raise StaleClaimError("Dispatch completion rejected: owner or fencing token is stale.")
        self._event(lease.run_id, lease.stage, "DISPATCH_COMPLETED", {
            "dispatch_status": status, "claim_key": lease.claim_key,
            "fence_token": lease.fence_token, "attempt_id": lease.attempt_id,
            "attempt_number": lease.attempt_number, "stage": lease.stage,
            "generation": lease.generation, "candidate_sha": lease.candidate_sha,
            **evidence,
        })

    def mark_ambiguous(self, lease: DispatchLease, *, evidence: dict[str, Any]) -> None:
        self.complete(lease, status="AMBIGUOUS", evidence={"ambiguous": True, **evidence})

    def reconcile_pending(
        self,
        *,
        owner_instance_id: str,
        process_state: Callable[[dict[str, Any]], str] = process_identity_state,
        excluded_stages: set[str] | None = None,
        excluded_projects: set[str] | None = None,
    ) -> list[RecoveryObservation]:
        """Rediscover durable dispatches and recover only proven-dead owners.

        A missing process identity is deliberately UNKNOWN.  Recovery never
        treats an expired database lease as proof that an external call ended.
        """
        now = datetime.now(UTC)
        excluded_stages = excluded_stages or set()
        excluded_projects = excluded_projects or set()
        observations: list[RecoveryObservation] = []
        claims = self.session.scalars(
            select(RecoveryClaimModel)
            .where(
                RecoveryClaimModel.claim_key.like("dispatch:%"),
                ~RecoveryClaimModel.claim_key.like(f"{PROJECT_CLAIM_PREFIX}%"),
                RecoveryClaimModel.released_at.is_(None),
            )
            .order_by(RecoveryClaimModel.claimed_at.asc())
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        ).all()
        for claim in claims:
            project_id, run_id, stage, generation, candidate_sha = self._identity_from_claim_key(claim.claim_key)
            if run_id is None:
                continue
            if project_id in excluded_projects:
                continue
            if stage in excluded_stages:
                continue
            run = self.session.get(OrchestrationRunModel, run_id)
            if run is None or not run.is_active:
                continue
            current_stage = getattr(run.current_stage, "value", run.current_stage)
            if current_stage in excluded_stages:
                continue
            if claim.lease_expires_at > now:
                observations.append(RecoveryObservation(run.project_id, run_id, claim.claim_key, "LIVE", "lease_active"))
                continue
            event = self.session.scalars(
                select(OrchestrationStageEventModel)
                .where(
                    OrchestrationStageEventModel.run_id == run_id,
                    OrchestrationStageEventModel.event_type == "DISPATCH_COMMITTED",
                    OrchestrationStageEventModel.evidence_references["claim_key"].as_string() == claim.claim_key,
                )
                .order_by(OrchestrationStageEventModel.created_at.desc())
            ).first()
            identity = (event.evidence_references or {}).get("process_identity") if event else None
            state = process_state(identity) if isinstance(identity, dict) else "UNKNOWN"
            if state != "GONE":
                reason = "owner_live" if state == "LIVE" else "owner_indeterminate"
                self._event(run_id, stage, "DISPATCH_RECOVERY_BLOCKED", {
                    "claim_key": claim.claim_key, "reason": reason, "process_state": state,
                    "fence_token": claim.fence_token,
                }, transition_key=self._recovery_transition_key(claim.claim_key, claim.fence_token, state))
                observations.append(RecoveryObservation(run.project_id, run_id, claim.claim_key, "WAIT", reason))
                continue
            project_claim = self.session.scalars(
                select(RecoveryClaimModel)
                .where(RecoveryClaimModel.claim_key == self.project_claim_key(project_id))
                .with_for_update(skip_locked=True)
            ).first()
            if (not project_claim or project_claim.owner_instance_id != claim.owner_instance_id
                    or project_claim.lease_expires_at > now):
                continue
            if not self._effects_resolved(run_id, stage, claim.claim_key):
                observations.append(
                    RecoveryObservation(
                        run.project_id, run_id, claim.claim_key, "WAIT", "ambiguous_external_effect"
                    )
                )
                continue
            claim.released_at = project_claim.released_at = now
            self.session.flush()
            self._event(run_id, stage, "DISPATCH_RECOVERY_STARTED", {
                "claim_key": claim.claim_key, "recovered_from_fence": claim.fence_token,
                "recovery_proof": "process_absence",
            }, transition_key=self._recovery_transition_key(claim.claim_key, claim.fence_token, "GONE"))
            decision = self.take(
                project_id=project_id, run_id=run_id, stage=run.current_stage, generation=run.current_generation,
                candidate_sha=run.current_candidate_sha, owner_instance_id=owner_instance_id,
                process_identity=local_identity(),
            )
            observations.append(RecoveryObservation(
                run.project_id, run_id, claim.claim_key, decision.status, "owner_absent", decision.lease
            ))
            continue
        # A live/indeterminate claim in one project must not prevent recovery
        # of waiting work in another project.  Keep the observations as
        # evidence, but continue evaluating every project FIFO head.
        for project_id, runs in self._waiting_by_project().items():
            if project_id in excluded_projects:
                continue
            run = runs[0]
            if run.current_stage in excluded_stages:
                continue
            decision = self.take(project_id=project_id, run_id=run.id, stage=run.current_stage,
                                 generation=run.current_generation or 1,
                                 candidate_sha=run.current_candidate_sha,
                                 owner_instance_id=owner_instance_id, process_identity=local_identity())
            if decision.lease:
                observations.append(RecoveryObservation(
                    run.project_id, run.id, decision.lease.claim_key,
                    "DISPATCH", "capacity_available", decision.lease,
                ))
        return observations

    def _waiting(self, project_id: str | None = None):
        event = OrchestrationStageEventModel
        run = OrchestrationRunModel
        rows = self.session.execute(
            select(run, event).join(event, event.run_id == run.id)
            .where(run.is_active.is_(True), event.event_type.in_(
                ["DISPATCH_WAITING", "DISPATCH_COMMITTED", "DISPATCH_COMPLETED"]))
            .order_by(event.created_at, event.id)
        )
        state: dict[tuple[str, str, int | None, str | None], tuple[Any, Any, Any, dict[str, Any]]] = {}
        for current, item in rows:
            data = item.evidence_references or {}
            identity = (
                current.id,
                str(data.get("stage", getattr(current.current_stage, "value", current.current_stage))),
                data.get("generation", current.current_generation or 1),
                data.get("candidate_sha", current.current_candidate_sha),
            )
            if item.event_type == "DISPATCH_WAITING":
                # A duplicate observation is only a wake-up hint.  Keep the
                # first durable position for this stage/generation/candidate.
                state.setdefault(identity, (current, item.created_at, item.id, data))
            elif item.event_type == "DISPATCH_COMMITTED":
                waiting = state.get(identity)
                if waiting and (item.created_at, item.id) > (waiting[1], waiting[2]):
                    state.pop(identity, None)
            elif item.event_type == "DISPATCH_COMPLETED":
                waiting = state.get(identity)
                data = item.evidence_references or {}
                if (
                    waiting
                    and data.get("dispatch_status") == "COMPLETED"
                    and (item.created_at, item.id) > (waiting[1], waiting[2])
                ):
                    state.pop(identity, None)
        pending = []
        for current, created_at, event_id, data in state.values():
            if ((project_id is None or current.project_id == project_id)
                    and current.current_stage == data.get("stage", current.current_stage)
                    and data.get("generation") == (current.current_generation or 1)
                    and data.get("candidate_sha") == current.current_candidate_sha):
                pending.append((created_at, event_id, current))
        pending.sort(key=lambda row: (row[0], row[1]))
        return [current for _, _, current in pending]

    def _waiting_by_project(self) -> dict[str, list[OrchestrationRunModel]]:
        grouped: dict[str, list[OrchestrationRunModel]] = {}
        for run in self._waiting():
            grouped.setdefault(run.project_id, []).append(run)
        return grouped

    def _completed_identity(self, run_id, stage, generation, candidate_sha) -> bool:
        project_id = self.session.scalar(
            select(OrchestrationRunModel.project_id).where(OrchestrationRunModel.id == run_id)
        )
        claim_key = self.claim_key(project_id, run_id, stage, generation, candidate_sha)
        return self.session.scalar(
            select(OrchestrationStageEventModel.id)
            .where(
                OrchestrationStageEventModel.run_id == run_id,
                OrchestrationStageEventModel.event_type == "DISPATCH_COMPLETED",
                OrchestrationStageEventModel.evidence_references["claim_key"].as_string() == claim_key,
                OrchestrationStageEventModel.evidence_references["dispatch_status"].as_string() == "COMPLETED",
            )
            .limit(1)
        ) is not None

    def _effects_resolved(self, run_id, stage, key):
        from minime.db.repository import PostgresOrchestrationExternalActionRepository
        from minime.domain.enums import ExternalOutcome
        from minime.domain.models import ExternalActionResult

        resolved = True
        external_actions = PostgresOrchestrationExternalActionRepository(self.session)
        for action in self.session.scalars(select(OrchestrationExternalActionModel).where(
                OrchestrationExternalActionModel.run_id == run_id).with_for_update()):
            payload = action.result_payload or {}
            if (
                action.status == "FAILED"
                and payload.get("failure_kind") == "capacity_preflight"
                and payload.get("preflight_failure_proven") is True
            ):
                # This is an explicit, durable proof that the provider was
                # rejected before its CLI could start.  It is a resolved
                # no-effect failure, not an unknown external mutation.
                self._event(run_id, stage, "DISPATCH_EXTERNAL_RECONCILED", {
                    "action_key": action.action_key,
                    "status": "FAILED",
                    "remote_identifier": action.remote_identifier,
                    "evidence": payload,
                }, transition_key=hashlib.sha256(
                    f"{key}:{action.action_key}:FAILED_PRE_DISPATCH".encode()
                ).hexdigest())
                continue
            observed = ExternalActionResult(
                outcome=(ExternalOutcome.SUCCESS if action.status == "COMPLETED"
                         else ExternalOutcome.UNKNOWN),
                source_adapter="durable-recovery",
                observed_evidence=payload,
                external_id=action.remote_identifier,
                error_message=action.error_message,
            )
            reconciled = external_actions.reconcile_observe_before_repeat(
                action_key=action.action_key,
                observed_result=observed,
                original_mutation_retry_authorized=False,
            )
            if reconciled.status.value != "COMPLETED":
                resolved = False
            if reconciled.status.value in {"COMPLETED", "AMBIGUOUS"}:
                self._event(run_id, stage, "DISPATCH_EXTERNAL_RECONCILED", {
                    "action_key": reconciled.action_key, "status": reconciled.status.value,
                    "remote_identifier": reconciled.remote_identifier,
                    "evidence": reconciled.result_payload,
                }, transition_key=hashlib.sha256(
                    f"{key}:{action.action_key}:{reconciled.status.value}".encode()
                ).hexdigest())
        return resolved

    def reconcile_external_effect(
        self,
        *,
        lease: DispatchLease,
        action_key: str,
        observed_result: Any,
        external_actions: Any,
    ) -> str:
        """Observe an external effect before retrying; unknown stays ambiguous."""
        if not self._valid(lease):
            raise StaleClaimError("External reconciliation rejected: owner or fencing token is stale.")
        action = external_actions.reconcile_observe_before_repeat(
            action_key=action_key,
            observed_result=observed_result,
            original_mutation_retry_authorized=False,
        )
        status = getattr(action.status, "value", action.status)
        self._event(lease.run_id, lease.stage, "DISPATCH_EXTERNAL_RECONCILED", {
            "claim_key": lease.claim_key, "attempt_id": lease.attempt_id,
            "action_key": action_key, "status": status,
            "remote_identifier": getattr(action, "remote_identifier", None),
            "evidence": getattr(action, "result_payload", {}) or {},
        })
        return str(status)

    def release(self, lease: DispatchLease) -> None:
        if not self._valid(lease):
            raise StaleClaimError("Dispatch release rejected: owner or fencing token is stale.")
        now = datetime.now(UTC)
        self.session.execute(
            update(RecoveryClaimModel)
            .where(
                RecoveryClaimModel.claim_key == lease.claim_key,
                RecoveryClaimModel.owner_instance_id == lease.owner_instance_id,
                RecoveryClaimModel.fence_token == lease.fence_token,
                RecoveryClaimModel.released_at.is_(None),
            )
            .values(released_at=now)
        )
        self.session.execute(update(RecoveryClaimModel).where(
            RecoveryClaimModel.claim_key == self.project_claim_key(lease.project_id),
            RecoveryClaimModel.owner_instance_id == lease.owner_instance_id,
            RecoveryClaimModel.fence_token == lease.global_fence_token,
            RecoveryClaimModel.released_at.is_(None),
        ).values(released_at=now))

    def release_run(self, run_id: str) -> int:
        """Release only dispatch claims owned by a terminally cancelled Run."""
        now = datetime.now(UTC)
        project_id = self.session.scalar(
            select(OrchestrationRunModel.project_id).where(OrchestrationRunModel.id == run_id)
        )
        if not project_id:
            return 0
        project_claim_key = self.project_claim_key(project_id)
        self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": project_claim_key},
        )
        claims = self.session.scalars(
            select(RecoveryClaimModel)
            .where(
                RecoveryClaimModel.claim_key.like(f"dispatch:{project_id}:{run_id}:%"),
                RecoveryClaimModel.released_at.is_(None),
            )
            .with_for_update()
        ).all()
        project_claim = self.session.get(RecoveryClaimModel, project_claim_key, with_for_update=True)
        released = 0
        for claim in claims:
            claim.released_at = now
            released += 1
            if (
                project_claim is not None
                and project_claim.released_at is None
                and project_claim.owner_instance_id == claim.owner_instance_id
            ):
                project_claim.released_at = now
        self.session.flush()
        return released

    def _valid(self, lease: DispatchLease) -> bool:
        now = datetime.now(UTC)
        rows = self.session.scalars(
            select(RecoveryClaimModel).with_for_update().where(
            RecoveryClaimModel.claim_key == lease.claim_key,
                RecoveryClaimModel.owner_instance_id == lease.owner_instance_id,
                RecoveryClaimModel.fence_token == lease.fence_token,
                RecoveryClaimModel.released_at.is_(None),
                RecoveryClaimModel.lease_expires_at > now,
            )
        ).all()
        if len(rows) != 1:
            return False
        project_claim = self.session.scalars(select(RecoveryClaimModel).with_for_update().where(
            RecoveryClaimModel.claim_key == self.project_claim_key(lease.project_id),
            RecoveryClaimModel.owner_instance_id == lease.owner_instance_id,
            RecoveryClaimModel.fence_token == lease.global_fence_token,
            RecoveryClaimModel.released_at.is_(None),
            RecoveryClaimModel.lease_expires_at > now,
        )).first()
        return project_claim is not None

    def _existing_lease(self, project_id: str, run_id: str, stage: str, generation: int, candidate_sha: str | None, claim: RecoveryClaimModel) -> DispatchDecision:
        event = self.session.scalars(
            select(OrchestrationStageEventModel)
            .where(OrchestrationStageEventModel.run_id == run_id)
            .where(OrchestrationStageEventModel.event_type == "DISPATCH_COMMITTED")
            .where(OrchestrationStageEventModel.evidence_references["claim_key"].as_string() == claim.claim_key)
            .order_by(OrchestrationStageEventModel.created_at.desc())
        ).first()
        if event is None:
            return DispatchDecision("WAIT", "dispatch_intent_missing")
        evidence = event.evidence_references or {}
        project_claim = self.session.get(
            RecoveryClaimModel, self.project_claim_key(project_id)
        )
        return DispatchDecision("DISPATCH", lease=DispatchLease(
            project_id, run_id, stage, generation, candidate_sha, claim.claim_key,
            claim.owner_instance_id, claim.fence_token,
            int((project_claim or claim).fence_token),
            str(evidence.get("attempt_id") or event.id),
            int(evidence.get("attempt_number") or 1),
        ))

    @staticmethod
    def _identity_from_claim_key(claim_key: str) -> tuple[str | None, str | None, str | None, int, str | None]:
        parts = claim_key.split(":", 5)
        if len(parts) != 6 or parts[0] != "dispatch":
            return None, None, None, 0, None
        candidate = parts[5]
        return parts[1], parts[2], parts[3], int(parts[4]), None if candidate == "unavailable" else candidate

    def _event(
        self, run_id: str, stage: str, event_type: str, evidence: dict[str, Any],
        *, transition_key: str | None = None,
    ) -> None:
        run = self.session.get(OrchestrationRunModel, run_id)
        if run is not None:
            evidence = {
                "stage": stage,
                "generation": run.current_generation or 1,
                "candidate_sha": run.current_candidate_sha,
                **evidence,
            }
        if transition_key and self.session.scalar(select(OrchestrationStageEventModel.id).where(
                OrchestrationStageEventModel.transition_key == transition_key)):
            return
        key = transition_key
        if key is None:
            identity = f"{run_id}:{stage}:{event_type}:{uuid4()}"
            key = f"dispatch:{hashlib.sha256(identity.encode('utf-8')).hexdigest()[:32]}:{event_type}"
        self.session.add(OrchestrationStageEventModel(
            id=str(uuid4()), run_id=run_id, to_stage=stage, event_type=event_type,
            transition_key=key,
            evidence_references=evidence, actor="durable-sequential-dispatch",
        ))
        self.session.flush()

    @staticmethod
    def _recovery_transition_key(claim_key: str, fence_token: int, state: str) -> str:
        digest = hashlib.sha256(claim_key.encode("utf-8")).hexdigest()[:24]
        return f"dispatch-recovery:{digest}:{fence_token}:{state}"


class StageDelivery:
    """Bind coordinator commits and independent renewals to one lease."""

    def __init__(self, session, run):
        self.session = session
        self.run = run
        self.dispatcher = DurableSequentialDispatcher(session)
        self.closed = False

    def start(self, lease):
        from threading import Event, Thread

        from sqlalchemy import event

        run = self.run
        stage = run.current_stage.value
        generation = run.current_generation or 1
        if lease is None:
            lease = self.dispatcher.take(
                project_id=run.project_id, run_id=run.run_id, stage=stage, generation=generation,
                candidate_sha=run.current_candidate_sha, process_identity=local_identity(),
            ).lease
        self.session.commit()
        if lease is None:
            return False
        self.lease = lease
        if lease.claim_key != self.dispatcher.claim_key(
                run.project_id, run.run_id, stage, generation, run.current_candidate_sha):
            raise StaleClaimError("Run identity changed before delivery")
        self._guard(self.session)
        self.session.commit()
        event.listen(self.session, "before_commit", self._guard)
        self.stop = Event()
        self.task = Thread(target=self._heartbeat, args=(self.session.get_bind(),), daemon=True)
        self.task.start()
        return True

    def _guard(self, session):
        if not self.dispatcher._valid(self.lease):
            raise StaleClaimError("Lost dispatch ownership before Run commit")

    def _renew(self, engine):
        with Session(engine) as session:
            if not DurableSequentialDispatcher(session).heartbeat(self.lease):
                return False
            session.commit()
            return True

    def _heartbeat(self, engine):
        while not self.stop.wait(self.dispatcher.lease_seconds / 3):
            if not self._renew(engine):
                return

    def finish(self, status, queue_next=False):
        self.dispatcher.complete(self.lease, status=status, evidence={"observed_result": True})
        if queue_next:
            self.dispatcher._event(self.run.run_id, self.run.current_stage.value, "DISPATCH_WAITING", {
                "generation": self.run.current_generation or 1,
                "candidate_sha": self.run.current_candidate_sha, "reason": "next_stage",
            })
        self.dispatcher.release(self.lease)
        self.close()
        self.session.commit()

    def close(self):
        from sqlalchemy import event

        if not self.closed and hasattr(self, "task"):
            self.stop.set()
            event.remove(self.session, "before_commit", self._guard)
            self.closed = True
