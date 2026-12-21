"""Durable, globally sequential admission for one orchestration stage.

The dispatcher owns only the short admission transaction.  Native OpenSpec
execution remains outside this service and receives the returned identity.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import hashlib
from typing import Any, Callable
from uuid import uuid4

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from minime.db.models import (
    OrchestrationRunModel,
    OrchestrationStageEventModel,
    RecoveryClaimModel,
)
from minime.domain.exceptions import StaleClaimError
from minime.services.agent_confinement import process_identity_state


GLOBAL_CLAIM_KEY = "dispatch:global:sequential"


@dataclass(frozen=True)
class DispatchLease:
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
        stage: str,
        generation: int,
        candidate_sha: str | None,
        owner_instance_id: str | None = None,
        process_identity: dict[str, Any] | None = None,
    ) -> DispatchDecision:
        """Atomically admit one stage, or persist a durable wait observation."""
        owner = owner_instance_id or f"dispatcher:{uuid4()}"
        run = self.session.scalars(
            select(OrchestrationRunModel)
            .where(OrchestrationRunModel.id == run_id)
            .with_for_update()
        ).first()
        if run is None or not run.is_active:
            return DispatchDecision("WAIT", "run_inactive")

        # Transaction-scoped advisory locking serializes independent sessions
        # without introducing another queue/table or holding a lock during I/O.
        self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": GLOBAL_CLAIM_KEY},
        )
        now = datetime.now(UTC)
        active = self.session.scalars(
            select(RecoveryClaimModel)
            .where(
                RecoveryClaimModel.claim_key == GLOBAL_CLAIM_KEY,
                RecoveryClaimModel.released_at.is_(None),
                RecoveryClaimModel.lease_expires_at > now,
            )
        ).first()
        if active is not None and active.owner_instance_id != owner:
            self._event(run_id, stage, "DISPATCH_WAITING", {
                "dispatch_status": "WAITING",
                "reason": "global_sequential_capacity",
                "generation": generation,
                "candidate_sha": candidate_sha,
            })
            return DispatchDecision("WAIT", "global_sequential_capacity")

        claim_key = self.claim_key(run_id, stage, generation, candidate_sha)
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
                    "generation": generation,
                    "candidate_sha": candidate_sha,
                })
                return DispatchDecision("WAIT", "stage_owned")
            return self._existing_lease(run_id, stage, generation, candidate_sha, claim)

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

        global_claim = self.session.scalars(
            select(RecoveryClaimModel)
            .where(RecoveryClaimModel.claim_key == GLOBAL_CLAIM_KEY)
            .with_for_update()
        ).first()
        if global_claim is None:
            global_claim = RecoveryClaimModel(
                claim_key=GLOBAL_CLAIM_KEY, fence_token=1, owner_instance_id=owner,
                claimed_at=now, heartbeat_at=now, lease_expires_at=expires,
            )
            self.session.add(global_claim)
        else:
            global_claim.fence_token += 1
            global_claim.owner_instance_id = owner
            global_claim.heartbeat_at = now
            global_claim.lease_expires_at = expires
            global_claim.released_at = None

        self.session.flush()
        attempt_id = str(uuid4())
        attempt_number = 1
        self._event(run_id, stage, "DISPATCH_COMMITTED", {
            "dispatch_status": "DISPATCHED", "claim_key": claim_key,
            "fence_token": claim.fence_token, "attempt_id": attempt_id,
            "attempt_number": attempt_number, "generation": generation,
            "candidate_sha": candidate_sha,
            "process_identity": process_identity,
        })
        return DispatchDecision("DISPATCH", lease=DispatchLease(
            run_id, stage, generation, candidate_sha, claim_key, owner,
            claim.fence_token, global_claim.fence_token, attempt_id, attempt_number,
        ))

    @staticmethod
    def claim_key(run_id: str, stage: str, generation: int, candidate_sha: str | None) -> str:
        return f"dispatch:{run_id}:{stage}:{generation}:{candidate_sha or 'unavailable'}"

    def heartbeat(self, lease: DispatchLease) -> bool:
        now = datetime.now(UTC)
        result = self.session.execute(update(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key == lease.claim_key,
                RecoveryClaimModel.owner_instance_id == lease.owner_instance_id,
                RecoveryClaimModel.fence_token == lease.fence_token,
                RecoveryClaimModel.released_at.is_(None), RecoveryClaimModel.lease_expires_at > now,
            )
            .values(heartbeat_at=now, lease_expires_at=now + timedelta(seconds=self.lease_seconds))
        )
        global_result = self.session.execute(update(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key == GLOBAL_CLAIM_KEY,
                RecoveryClaimModel.owner_instance_id == lease.owner_instance_id,
                RecoveryClaimModel.fence_token == lease.global_fence_token,
                RecoveryClaimModel.released_at.is_(None), RecoveryClaimModel.lease_expires_at > now,
            )
            .values(heartbeat_at=now, lease_expires_at=now + timedelta(seconds=self.lease_seconds))
        )
        return result.rowcount == 1 and global_result.rowcount == 1

    def complete(self, lease: DispatchLease, *, status: str, evidence: dict[str, Any]) -> None:
        if not self._valid(lease):
            raise StaleClaimError("Dispatch completion rejected: owner or fencing token is stale.")
        self._event(lease.run_id, lease.stage, "DISPATCH_COMPLETED", {
            "dispatch_status": status, "claim_key": lease.claim_key,
            "fence_token": lease.fence_token, "attempt_id": lease.attempt_id,
            "attempt_number": lease.attempt_number, **evidence,
        })

    def mark_ambiguous(self, lease: DispatchLease, *, evidence: dict[str, Any]) -> None:
        self.complete(lease, status="AMBIGUOUS", evidence={"ambiguous": True, **evidence})

    def reconcile_pending(
        self,
        *,
        owner_instance_id: str,
        process_state: Callable[[dict[str, Any]], str] = process_identity_state,
    ) -> list[RecoveryObservation]:
        """Rediscover durable dispatches and recover only proven-dead owners.

        A missing process identity is deliberately UNKNOWN.  Recovery never
        treats an expired database lease as proof that an external call ended.
        """
        now = datetime.now(UTC)
        observations: list[RecoveryObservation] = []
        claims = self.session.scalars(
            select(RecoveryClaimModel)
            .where(
                RecoveryClaimModel.claim_key.like("dispatch:%"),
                RecoveryClaimModel.released_at.is_(None),
            )
            .order_by(RecoveryClaimModel.claimed_at.asc())
        ).all()
        for claim in claims:
            run_id, stage, generation, candidate_sha = self._identity_from_claim_key(claim.claim_key)
            if run_id is None:
                continue
            run = self.session.get(OrchestrationRunModel, run_id)
            if run is None or not run.is_active:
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
            self._event(run_id, stage, "DISPATCH_RECOVERY_STARTED", {
                "claim_key": claim.claim_key, "recovered_from_fence": claim.fence_token,
                "recovery_proof": "process_absence",
            }, transition_key=self._recovery_transition_key(claim.claim_key, claim.fence_token, "GONE"))
            decision = self.take(
                run_id=run_id, stage=stage, generation=generation,
                candidate_sha=candidate_sha, owner_instance_id=owner_instance_id,
            )
            observations.append(RecoveryObservation(
                run.project_id, run_id, claim.claim_key, decision.status, "owner_absent", decision.lease
            ))
        return observations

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
            RecoveryClaimModel.claim_key == GLOBAL_CLAIM_KEY,
            RecoveryClaimModel.owner_instance_id == lease.owner_instance_id,
            RecoveryClaimModel.fence_token == lease.global_fence_token,
            RecoveryClaimModel.released_at.is_(None),
        ).values(released_at=now))

    def _valid(self, lease: DispatchLease) -> bool:
        now = datetime.now(UTC)
        rows = self.session.scalars(
            select(RecoveryClaimModel).where(
            RecoveryClaimModel.claim_key == lease.claim_key,
                RecoveryClaimModel.owner_instance_id == lease.owner_instance_id,
                RecoveryClaimModel.fence_token == lease.fence_token,
                RecoveryClaimModel.released_at.is_(None),
                RecoveryClaimModel.lease_expires_at > now,
            )
        ).all()
        if len(rows) != 1:
            return False
        global_claim = self.session.scalars(select(RecoveryClaimModel).where(
            RecoveryClaimModel.claim_key == GLOBAL_CLAIM_KEY,
            RecoveryClaimModel.owner_instance_id == lease.owner_instance_id,
            RecoveryClaimModel.fence_token == lease.global_fence_token,
            RecoveryClaimModel.released_at.is_(None),
            RecoveryClaimModel.lease_expires_at > now,
        )).first()
        return global_claim is not None

    def _existing_lease(self, run_id: str, stage: str, generation: int, candidate_sha: str | None, claim: RecoveryClaimModel) -> DispatchDecision:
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
        return DispatchDecision("DISPATCH", lease=DispatchLease(
            run_id, stage, generation, candidate_sha, claim.claim_key,
            claim.owner_instance_id, claim.fence_token,
            int((self.session.get(RecoveryClaimModel, GLOBAL_CLAIM_KEY) or claim).fence_token),
            str(evidence.get("attempt_id") or event.id),
            int(evidence.get("attempt_number") or 1),
        ))

    @staticmethod
    def _identity_from_claim_key(claim_key: str) -> tuple[str | None, str | None, int, str | None]:
        parts = claim_key.split(":", 4)
        if len(parts) != 5 or parts[0] != "dispatch":
            return None, None, 0, None
        candidate = parts[4]
        return parts[1], parts[2], int(parts[3]), None if candidate == "unavailable" else candidate

    def _event(
        self, run_id: str, stage: str, event_type: str, evidence: dict[str, Any],
        *, transition_key: str | None = None,
    ) -> None:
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
