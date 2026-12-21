"""Focused PostgreSQL evidence for Issue 753 durable stage admission."""

from __future__ import annotations

import os
import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select, update

from minime.db.models import (
    OrchestrationRunModel,
    OrchestrationStageEventModel,
    ProjectModel,
    RecoveryClaimModel,
)
from minime.db.session import DatabaseSessionManager
from minime.domain.exceptions import StaleClaimError
from minime.services.durable_sequential_dispatch import (
    GLOBAL_CLAIM_KEY,
    DurableSequentialDispatcher,
)
from minime.services.postgres_run_event_listener import PostgresRunEventListener


pytestmark = pytest.mark.skipif(
    not os.environ.get("MINIME_TEST_DATABASE_URL"),
    reason="MINIME_TEST_DATABASE_URL is required for the real PostgreSQL proof",
)


def test_concurrent_take_is_one_dispatch_and_one_durable_wait():
    suffix = uuid4().hex
    project_id = f"issue753-project-{suffix}"
    run_id = f"issue753-run-{suffix}"
    owner_a = f"issue753-owner-a-{suffix}"
    owner_b = f"issue753-owner-b-{suffix}"
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    try:
        with manager.session() as session:
            session.execute(update(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key == GLOBAL_CLAIM_KEY,
                RecoveryClaimModel.owner_instance_id.like("issue753-%"),
            ).values(released_at=datetime.now(UTC)))
            session.add(ProjectModel(
                id=project_id, display_name="Issue 753 test", repository="issue753-test",
            ))
            session.add(OrchestrationRunModel(
                id=run_id, project_id=project_id, change_name=f"issue753-{suffix}",
                base_sha="0" * 40, current_stage="ADMITTED", resumable_stage="ADMITTED",
                current_generation=1, is_active=True,
            ))

        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        ready = Barrier(2)

        def contend(owner):
            with manager.session() as session:
                ready.wait(timeout=5)
                return DurableSequentialDispatcher(session).take(
                    run_id=run_id, stage="ADMITTED", generation=1,
                    candidate_sha=None, owner_instance_id=owner,
                )

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = sorted(pool.map(contend, [owner_a, owner_b]), key=lambda d: d.status)
        assert first.status == "DISPATCH"
        assert second.status == "WAIT"
        assert second.reason == "global_sequential_capacity"

        with manager.session() as session:
            events = session.scalars(
                select(OrchestrationStageEventModel).where(
                    OrchestrationStageEventModel.run_id == run_id
                )
            ).all()
            assert [e.event_type for e in events].count("DISPATCH_COMMITTED") == 1
            assert [e.event_type for e in events].count("DISPATCH_WAITING") == 1

            dispatcher = DurableSequentialDispatcher(session)
            dispatcher.complete(first.lease, status="COMPLETED", evidence={"observed": True})
            dispatcher.release(first.lease)
            session.commit()

        with manager.session() as session:
            assert session.get(RecoveryClaimModel, GLOBAL_CLAIM_KEY).released_at is not None
            dispatcher = DurableSequentialDispatcher(session)
            waiting = dispatcher.reconcile_pending(owner_instance_id=owner_b)
            assert len(waiting) == 1 and waiting[0].status == "DISPATCH"
            assert waiting[0].lease.attempt_number == 2
            dispatcher.release(waiting[0].lease)
            assert dispatcher.reconcile_pending(owner_instance_id=owner_a) == []
    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(
                OrchestrationStageEventModel.run_id == run_id
            ))
            session.execute(delete(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key.like(f"dispatch:{run_id}:%")
            ))
            session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.id == run_id))
            session.execute(delete(ProjectModel).where(ProjectModel.id == project_id))
    

def test_late_owner_is_rejected_after_fencing_successor():
    suffix = uuid4().hex
    project_id = f"issue753-project-{suffix}"
    run_id = f"issue753-run-{suffix}"
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    try:
        with manager.session() as session:
            session.execute(update(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key == GLOBAL_CLAIM_KEY,
                RecoveryClaimModel.owner_instance_id.like("issue753-%"),
            ).values(released_at=datetime.now(UTC)))
            session.add(ProjectModel(id=project_id, display_name="Issue 753 fence", repository="issue753-test"))
            session.add(OrchestrationRunModel(
                id=run_id, project_id=project_id, change_name=f"issue753-{suffix}",
                base_sha="0" * 40, current_stage="ADMITTED", resumable_stage="ADMITTED",
                current_generation=1, is_active=True,
            ))
        with manager.session() as session:
            old = DurableSequentialDispatcher(session).take(
                run_id=run_id, stage="ADMITTED", generation=1,
                candidate_sha=None, owner_instance_id=f"issue753-old-{suffix}", process_identity={"pid": 123},
            )
            session.commit()
        with manager.session() as session:
            session.execute(update(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key.in_([GLOBAL_CLAIM_KEY, old.lease.claim_key])
            ).values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=1)))
            session.commit()
        with manager.session() as session:
            newer = DurableSequentialDispatcher(session).reconcile_pending(
                owner_instance_id=f"issue753-new-{suffix}", process_state=lambda _: "GONE",
            )[0]
            assert newer.status == "DISPATCH"
            assert newer.lease.attempt_number == old.lease.attempt_number + 1
            assert DurableSequentialDispatcher(session).heartbeat(newer.lease)
            assert not DurableSequentialDispatcher(session).heartbeat(old.lease)
            with pytest.raises(StaleClaimError):
                DurableSequentialDispatcher(session).complete(old.lease, status="COMPLETED", evidence={})
            DurableSequentialDispatcher(session).complete(newer.lease, status="AMBIGUOUS", evidence={"reference": "observed"})
            DurableSequentialDispatcher(session).release(newer.lease)
            session.commit()
    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(OrchestrationStageEventModel.run_id == run_id))
            session.execute(delete(RecoveryClaimModel).where(RecoveryClaimModel.claim_key.like(f"dispatch:{run_id}:%")))
            session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.id == run_id))
            session.execute(delete(ProjectModel).where(ProjectModel.id == project_id))


def test_committed_dispatch_intent_is_visible_before_executor_call():
    suffix = uuid4().hex
    project_id = f"issue753-project-{suffix}"
    run_id = f"issue753-run-{suffix}"
    owner = f"issue753-owner-{suffix}"
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    try:
        with manager.session() as session:
            session.execute(update(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key == GLOBAL_CLAIM_KEY,
                RecoveryClaimModel.owner_instance_id.like("issue753-%"),
            ).values(released_at=datetime.now(UTC)))
            session.add(ProjectModel(id=project_id, display_name="Issue 753 handoff", repository="issue753-test"))
            session.add(OrchestrationRunModel(
                id=run_id, project_id=project_id, change_name=f"issue753-{suffix}",
                base_sha="0" * 40, current_stage="ADMITTED", resumable_stage="ADMITTED",
                current_generation=1, is_active=True,
            ))

        executor_observation: list[str] = []
        with manager.session() as session:
            dispatcher = DurableSequentialDispatcher(session)
            decision = dispatcher.take(
                run_id=run_id,
                stage="ADMITTED",
                generation=1,
                candidate_sha=None,
                owner_instance_id=owner,
            )
            assert decision.lease is not None
            # The planner commits its intent before the slow executor callback.
            session.commit()

            with manager.session() as observer:
                committed = observer.scalars(
                    select(OrchestrationStageEventModel).where(
                        OrchestrationStageEventModel.run_id == run_id,
                        OrchestrationStageEventModel.event_type == "DISPATCH_COMMITTED",
                    )
                ).all()
                executor_observation.append(committed[0].event_type)

            assert executor_observation == ["DISPATCH_COMMITTED"]
            dispatcher.complete(decision.lease, status="COMPLETED", evidence={"observed": True})
            dispatcher.release(decision.lease)
            session.commit()
    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(
                OrchestrationStageEventModel.run_id == run_id
            ))
            session.execute(delete(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key.like(f"dispatch:{run_id}:%")
            ))
            session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.id == run_id))
            session.execute(delete(ProjectModel).where(ProjectModel.id == project_id))


def test_recovery_requires_proven_process_absence_and_is_idempotent():
    suffix = uuid4().hex
    project_id = f"issue753-project-{suffix}"
    run_id = f"issue753-run-{suffix}"
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    try:
        with manager.session() as session:
            session.execute(update(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key == GLOBAL_CLAIM_KEY,
                RecoveryClaimModel.owner_instance_id.like("issue753-%"),
            ).values(released_at=datetime.now(UTC)))
            session.add(ProjectModel(id=project_id, display_name="Issue 753 recovery", repository="issue753-test"))
            session.add(OrchestrationRunModel(
                id=run_id, project_id=project_id, change_name=f"issue753-{suffix}",
                base_sha="0" * 40, current_stage="ADMITTED", resumable_stage="ADMITTED",
                current_generation=1, is_active=True,
            ))
        with manager.session() as session:
            first = DurableSequentialDispatcher(session).take(
                run_id=run_id, stage="ADMITTED", generation=1,
                candidate_sha=None, owner_instance_id=f"issue753-owner-{suffix}",
                process_identity={"status": "AVAILABLE", "pid": 999999},
            )
            session.commit()
        with manager.session() as session:
            session.execute(update(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key.in_([GLOBAL_CLAIM_KEY, first.lease.claim_key])
            ).values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=1)))
            blocked = DurableSequentialDispatcher(session).reconcile_pending(
                owner_instance_id=f"issue753-recovery-{suffix}",
                process_state=lambda _identity: "UNKNOWN",
            )
            assert blocked[0].status == "WAIT"
            assert blocked[0].reason == "owner_indeterminate"
            session.commit()
        with manager.session() as session:
            recovered = DurableSequentialDispatcher(session).reconcile_pending(
                owner_instance_id=f"issue753-recovery-{suffix}",
                process_state=lambda _identity: "GONE",
            )
            assert recovered[0].status == "DISPATCH"
            assert recovered[0].lease is not None
            assert recovered[0].lease.fence_token > first.lease.fence_token
            DurableSequentialDispatcher(session).release(recovered[0].lease)
            session.commit()
            duplicate = DurableSequentialDispatcher(session).reconcile_pending(
                owner_instance_id=f"issue753-recovery-{suffix}",
                process_state=lambda _identity: "GONE",
            )
            assert duplicate == []
    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(OrchestrationStageEventModel.run_id == run_id))
            session.execute(delete(RecoveryClaimModel).where(RecoveryClaimModel.claim_key.like(f"dispatch:{run_id}:%")))
            session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.id == run_id))
            session.execute(delete(ProjectModel).where(ProjectModel.id == project_id))


def test_external_reconciliation_preserves_ambiguous_reference_without_replay():
    suffix = uuid4().hex
    project_id = f"issue753-project-{suffix}"
    run_id = f"issue753-run-{suffix}"
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    try:
        with manager.session() as session:
            session.execute(update(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key == GLOBAL_CLAIM_KEY,
                RecoveryClaimModel.owner_instance_id.like("issue753-%"),
            ).values(released_at=datetime.now(UTC)))
            session.add(ProjectModel(id=project_id, display_name="Issue 753 external", repository="issue753-test"))
            session.add(OrchestrationRunModel(
                id=run_id, project_id=project_id, change_name=f"issue753-{suffix}",
                base_sha="0" * 40, current_stage="ADMITTED", resumable_stage="ADMITTED",
                current_generation=1, is_active=True,
            ))
        with manager.session() as session:
            lease = DurableSequentialDispatcher(session).take(
                run_id=run_id, stage="ADMITTED", generation=1,
                candidate_sha=None, owner_instance_id=f"issue753-owner-{suffix}",
            ).lease
            action_repo = SimpleNamespace(
                reconcile_observe_before_repeat=lambda **_kwargs: SimpleNamespace(
                    status="AMBIGUOUS", remote_identifier="remote-42", result_payload={"provider": "observed"}
                )
            )
            status = DurableSequentialDispatcher(session).reconcile_external_effect(
                lease=lease,
                action_key="action-753",
                observed_result=SimpleNamespace(outcome="UNKNOWN"),
                external_actions=action_repo,
            )
            assert status == "AMBIGUOUS"
            event = session.scalars(select(OrchestrationStageEventModel).where(
                OrchestrationStageEventModel.run_id == run_id,
                OrchestrationStageEventModel.event_type == "DISPATCH_EXTERNAL_RECONCILED",
            )).one()
            assert event.evidence_references["remote_identifier"] == "remote-42"
            assert event.evidence_references["status"] == "AMBIGUOUS"
            DurableSequentialDispatcher(session).release(lease)
            session.commit()
    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(OrchestrationStageEventModel.run_id == run_id))
            session.execute(delete(RecoveryClaimModel).where(RecoveryClaimModel.claim_key.like(f"dispatch:{run_id}:%")))
            session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.id == run_id))
            session.execute(delete(ProjectModel).where(ProjectModel.id == project_id))


def test_notify_is_hint_coalesced_and_reconciles_authoritative_state():
    import psycopg
    from minime.db.notifications import notify_scheduler_wakeup

    async def scenario():
        url = os.environ["MINIME_TEST_DATABASE_URL"]
        dsn = url.replace("postgresql+psycopg:", "postgresql:")
        manager = DatabaseSessionManager(url)
        events = asyncio.Queue()
        snapshots = asyncio.Queue()
        xid = None

        async def reconcile():
            with psycopg.connect(dsn) as observer:
                status = observer.execute("SELECT pg_xact_status(%s::xid8)", (xid,)).fetchone()[0]
                snapshots.put_nowait(status)

        async def publish(kind, data):
            if kind == "scheduler.wakeup":
                events.put_nowait(data["action_id"])

        def hint(session, action):
            notify_scheduler_wakeup(session, project_id="p", run_id="r",
                                    action_id=action, reason="completion")

        listener = PostgresRunEventListener(dsn, publish, reconcile=reconcile)
        try:
            await listener.start()
            assert await asyncio.wait_for(snapshots.get(), 5) is None
            with manager.session() as session:
                hint(session, "rollback")
                session.rollback()
                hint(session, "commit")
                await asyncio.sleep(0.1)
                assert events.empty()
            assert await asyncio.wait_for(events.get(), 5) == "commit"
            await snapshots.get()
            with manager.session() as session:
                hint(session, "commit")
                hint(session, "barrier")
            assert await asyncio.wait_for(events.get(), 5) == "barrier"
            await snapshots.get()
            await listener.stop()
            with manager.session() as session:
                from sqlalchemy import text
                xid = session.scalar(text("SELECT pg_current_xact_id()::text"))
                hint(session, "lost")
            await listener.start()
            assert await asyncio.wait_for(snapshots.get(), 5) == "committed"
            assert events.empty()
        finally:
            await listener.stop()

    asyncio.run(scenario())


def test_current_work_projection_uses_persisted_dispatch_evidence_only():
    from minime.api.app import _durable_dispatch_projection

    suffix = uuid4().hex
    project_id = f"issue753-project-{suffix}"
    run_id = f"issue753-run-{suffix}"
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    try:
        with manager.session() as session:
            session.execute(update(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key == GLOBAL_CLAIM_KEY,
                RecoveryClaimModel.owner_instance_id.like("issue753-%"),
            ).values(released_at=datetime.now(UTC)))
            session.add(ProjectModel(id=project_id, display_name="Issue 753 projection", repository="issue753-test"))
            session.add(OrchestrationRunModel(
                id=run_id, project_id=project_id, change_name=f"issue753-{suffix}",
                base_sha="0" * 40, current_stage="ADMITTED", resumable_stage="ADMITTED",
                current_generation=1, is_active=True,
            ))
        with manager.session() as session:
            decision = DurableSequentialDispatcher(session).take(
                run_id=run_id, stage="ADMITTED", generation=1,
                candidate_sha=None, owner_instance_id=f"issue753-owner-{suffix}",
            )
            projection = _durable_dispatch_projection(session, run_id)
            assert projection is not None
            assert projection["status"] == "EXECUTING"
            assert projection["attempt_id"] == decision.lease.attempt_id
            assert "duration" not in projection
            DurableSequentialDispatcher(session).release(decision.lease)
            session.commit()
    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(OrchestrationStageEventModel.run_id == run_id))
            session.execute(delete(RecoveryClaimModel).where(RecoveryClaimModel.claim_key.like(f"dispatch:{run_id}:%")))
            session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.id == run_id))
            session.execute(delete(ProjectModel).where(ProjectModel.id == project_id))
