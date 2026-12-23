"""Private PostgreSQL proof of independent project overlap and per-project FIFO.

This file intentionally exercises the real durable dispatcher only. Native
OpenSpec/PR lifecycle evidence is recorded separately and is not inferred from
these admission assertions.
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier, Event
from uuid import uuid4

import pytest
from sqlalchemy import delete, select

from minime.db.models import (
    OrchestrationRunModel,
    OrchestrationStageEventModel,
    ProjectModel,
    RecoveryClaimModel,
)
from minime.db.session import DatabaseSessionManager
from minime.services.durable_sequential_dispatch import DurableSequentialDispatcher


pytestmark = pytest.mark.skipif(
    not os.environ.get("MINIME_TEST_DATABASE_URL"),
    reason="MINIME_TEST_DATABASE_URL is required for the real PostgreSQL proof",
)


def _seed(session, projects, runs):
    for project_id in projects:
        session.add(ProjectModel(id=project_id, display_name=project_id, repository="private-fixture"))
    for run_id, project_id in runs:
        session.add(
            OrchestrationRunModel(
                id=run_id,
                project_id=project_id,
                change_name=run_id,
                base_sha="0" * 40,
                current_stage="ADMITTED",
                resumable_stage="ADMITTED",
                current_generation=1,
                is_active=True,
            )
        )


def test_two_projects_overlap_and_preserve_fifo():
    suffix = uuid4().hex
    project_a = f"issue754-a-{suffix}"
    project_b = f"issue754-b-{suffix}"
    runs = [(f"issue754-a-{suffix}-{n}", project_a) for n in ("one", "two")]
    runs += [(f"issue754-b-{suffix}-{n}", project_b) for n in ("one", "two")]
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    a_release = Event()
    ready = Barrier(2)
    try:
        with manager.session() as session:
            _seed(session, [project_a, project_b], runs)
            session.commit()

        def hold_a():
            with manager.session() as session:
                decision = DurableSequentialDispatcher(session).take(
                    run_id=runs[0][0], project_id=project_a, stage="ADMITTED", generation=1,
                    candidate_sha=None, owner_instance_id=f"issue754-a-{suffix}",
                )
                ready.wait(timeout=5)
                assert decision.status == "DISPATCH"
                a_release.wait(timeout=5)
                DurableSequentialDispatcher(session).release(decision.lease)
                session.commit()
                return decision

        def dispatch_b():
            ready.wait(timeout=5)
            started_at = datetime.now(UTC)
            with manager.session() as session:
                decision = DurableSequentialDispatcher(session).take(
                    run_id=runs[2][0], project_id=project_b, stage="ADMITTED", generation=1,
                    candidate_sha=None, owner_instance_id=f"issue754-b-{suffix}",
                )
                if decision.lease:
                    DurableSequentialDispatcher(session).release(decision.lease)
                session.commit()
                return started_at, decision

        with ThreadPoolExecutor(max_workers=2) as pool:
            a_future = pool.submit(hold_a)
            b_future = pool.submit(dispatch_b)
            b_started_at, b_decision = b_future.result(timeout=10)
            a_release.set()
            a_decision = a_future.result(timeout=10)

        assert a_decision.status == "DISPATCH"
        assert b_decision.status == "DISPATCH"
        assert b_started_at < datetime.now(UTC)

        with manager.session() as session:
            a_two = DurableSequentialDispatcher(session).take(
                run_id=runs[1][0], project_id=project_a, stage="ADMITTED", generation=1,
                candidate_sha=None, owner_instance_id=f"issue754-a-two-{suffix}",
            )
            b_two = DurableSequentialDispatcher(session).take(
                run_id=runs[3][0], project_id=project_b, stage="ADMITTED", generation=1,
                candidate_sha=None, owner_instance_id=f"issue754-b-two-{suffix}",
            )
            assert a_two.status == b_two.status == "DISPATCH"
            DurableSequentialDispatcher(session).release(a_two.lease)
            DurableSequentialDispatcher(session).release(b_two.lease)
            session.commit()
            events = session.scalars(
                select(OrchestrationStageEventModel).where(
                    OrchestrationStageEventModel.run_id.in_([item[0] for item in runs])
                )
            ).all()
            committed = [event.run_id for event in events if event.event_type == "DISPATCH_COMMITTED"]
            assert committed.index(runs[0][0]) < committed.index(runs[1][0])
            assert committed.index(runs[2][0]) < committed.index(runs[3][0])
    finally:
        with manager.session() as session:
            run_ids = [item[0] for item in runs]
            session.execute(delete(OrchestrationStageEventModel).where(OrchestrationStageEventModel.run_id.in_(run_ids)))
            session.execute(delete(RecoveryClaimModel).where(RecoveryClaimModel.claim_key.like(f"dispatch:{project_a}:%") | RecoveryClaimModel.claim_key.like(f"dispatch:{project_b}:%")))
            session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.id.in_(run_ids)))
            session.execute(delete(ProjectModel).where(ProjectModel.id.in_([project_a, project_b])))
            session.commit()


def test_waiting_project_does_not_block_ready_project():
    """A held project claim is not a global claim; another project still dispatches."""
    suffix = uuid4().hex
    project_a = f"issue754-paused-a-{suffix}"
    project_b = f"issue754-ready-b-{suffix}"
    run_a = f"issue754-paused-run-{suffix}"
    run_b = f"issue754-ready-run-{suffix}"
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    try:
        with manager.session() as session:
            _seed(session, [project_a, project_b], [(run_a, project_a), (run_b, project_b)])
            session.commit()
            held = DurableSequentialDispatcher(session).take(
                run_id=run_a, project_id=project_a, stage="ADMITTED", generation=1,
                candidate_sha=None, owner_instance_id=f"issue754-paused-{suffix}",
            )
            ready = DurableSequentialDispatcher(session).take(
                run_id=run_b, project_id=project_b, stage="ADMITTED", generation=1,
                candidate_sha=None, owner_instance_id=f"issue754-ready-{suffix}",
            )
            assert held.status == ready.status == "DISPATCH"
            DurableSequentialDispatcher(session).release(held.lease)
            DurableSequentialDispatcher(session).release(ready.lease)
            session.commit()
    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(OrchestrationStageEventModel.run_id.in_([run_a, run_b])))
            session.execute(delete(RecoveryClaimModel).where(RecoveryClaimModel.claim_key.like(f"dispatch:{project_a}:%") | RecoveryClaimModel.claim_key.like(f"dispatch:{project_b}:%")))
            session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.id.in_([run_a, run_b])))
            session.execute(delete(ProjectModel).where(ProjectModel.id.in_([project_a, project_b])))
            session.commit()
