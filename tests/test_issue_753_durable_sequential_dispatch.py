"""Focused PostgreSQL evidence for Issue 753 durable stage admission."""

from __future__ import annotations

import os
import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import delete, select, text, update

from minime.db.models import (
    OrchestrationRunModel,
    OrchestrationExternalActionModel,
    OrchestrationStageEventModel,
    ProjectModel,
    ProjectManagedRepositoryBindingModel,
    RecoveryClaimModel,
    OperatorActionRecordModel,
)
from minime.db.session import DatabaseSessionManager
from minime.db.repository import PostgresPersistenceUnitOfWork
from minime.domain.exceptions import StaleClaimError
from minime.domain.enums import (
    ExternalActionType, ExternalActionStatus, ExternalOutcome, OperatorActionType,
)
from minime.domain.models import (
    ExternalActionResult, OperatorActionRecord, OrchestrationRun, Project, ProjectManagedRepositoryBinding,
)
from minime.db.repository import PostgresOrchestrationExternalActionRepository
from minime.services import orchestration_coordinator as coordinator_module
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator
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
    run_id = f"issue753-run-a-{suffix}"
    second_run_id = f"issue753-run-b-{suffix}"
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
            session.add(OrchestrationRunModel(
                id=second_run_id, project_id=project_id, change_name=f"issue753-second-{suffix}",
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
                    run_id=run_id if owner == owner_a else second_run_id, stage="ADMITTED", generation=1,
                    candidate_sha=None, owner_instance_id=owner,
                )

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = sorted(pool.map(contend, [owner_a, owner_b]), key=lambda d: d.status)
        assert first.status == "DISPATCH"
        assert second.status == "WAIT"
        assert second.reason == "project_concurrency_capacity"

        with manager.session() as session:
            events = session.scalars(
                select(OrchestrationStageEventModel).where(
                    OrchestrationStageEventModel.run_id.in_([run_id, second_run_id])
                )
            ).all()
            assert [e.event_type for e in events].count("DISPATCH_COMMITTED") == 1
            assert [e.event_type for e in events].count("DISPATCH_WAITING") == 1

            dispatcher = DurableSequentialDispatcher(session)
            dispatcher.complete(first.lease, status="COMPLETED", evidence={"observed": True})
            dispatcher.release(first.lease)
            session.commit()

        with manager.session() as session:
            assert session.get(
                RecoveryClaimModel, DurableSequentialDispatcher.project_claim_key(project_id)
            ).released_at is not None
            dispatcher = DurableSequentialDispatcher(session)
            waiting = dispatcher.reconcile_pending(owner_instance_id=owner_b)
            assert len(waiting) == 1 and waiting[0].status == "DISPATCH"
            assert waiting[0].lease.attempt_number == 1
            assert waiting[0].lease.run_id != first.lease.run_id
            dispatcher.release(waiting[0].lease)
            assert dispatcher.reconcile_pending(owner_instance_id=owner_a) == []
    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(
                OrchestrationStageEventModel.run_id.in_([run_id, second_run_id])
            ))
            session.execute(delete(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key.like(f"dispatch:{run_id}:%")
            ))
            session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.id == run_id))
            session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.id == second_run_id))
            session.execute(delete(ProjectModel).where(ProjectModel.id == project_id))


def test_independent_projects_dispatch_without_sharing_fifo_capacity():
    suffix = uuid4().hex
    project_ids = [f"issue753-project-{suffix}-{name}" for name in ("a", "b", "c")]
    run_ids = [f"issue753-run-{suffix}-{name}" for name in ("a", "b", "c")]
    owners = [f"issue753-owner-{suffix}-{name}" for name in ("a", "b", "c")]
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    try:
        with manager.session() as session:
            for project_id, run_id in zip(project_ids, run_ids):
                session.add(ProjectModel(
                    id=project_id, display_name=f"Issue 753 {project_id}", repository="issue753-test",
                ))
                session.add(OrchestrationRunModel(
                    id=run_id, project_id=project_id, change_name=run_id,
                    base_sha="0" * 40, current_stage="ADMITTED", resumable_stage="ADMITTED",
                    current_generation=1, is_active=True,
                ))
            session.commit()

        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        ready = Barrier(3)

        def dispatch(index):
            with manager.session() as session:
                ready.wait(timeout=5)
                return DurableSequentialDispatcher(session).take(
                    project_id=project_ids[index], run_id=run_ids[index], stage="ADMITTED", generation=1,
                    candidate_sha=None, owner_instance_id=owners[index],
                )

        with ThreadPoolExecutor(max_workers=3) as pool:
            decisions = list(pool.map(dispatch, range(3)))
        assert [decision.status for decision in decisions] == ["DISPATCH"] * 3
        assert len({decision.lease.project_id for decision in decisions}) == 3

        with manager.session() as session:
            for decision in decisions:
                DurableSequentialDispatcher(session).release(decision.lease)
            assert session.get(RecoveryClaimModel, GLOBAL_CLAIM_KEY) is None
            session.commit()
    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(
                OrchestrationStageEventModel.run_id.in_(run_ids)
            ))
            for project_id in project_ids:
                session.execute(delete(RecoveryClaimModel).where(
                    RecoveryClaimModel.claim_key.like(f"dispatch:{project_id}:%")
                    | (RecoveryClaimModel.claim_key == DurableSequentialDispatcher.project_claim_key(project_id))
                ))
            session.execute(delete(OrchestrationRunModel).where(
                OrchestrationRunModel.id.in_(run_ids)
            ))
            session.execute(delete(ProjectModel).where(ProjectModel.id.in_(project_ids)))


def test_reconcile_does_not_stop_at_live_project_when_another_project_is_waiting():
    suffix = uuid4().hex
    project_a = f"issue753-project-{suffix}-a"
    project_b = f"issue753-project-{suffix}-b"
    run_a = f"issue753-run-{suffix}-a"
    run_b = f"issue753-run-{suffix}-b"
    run_c = f"issue753-run-{suffix}-c"
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    try:
        with manager.session() as session:
            for project_id in (project_a, project_b):
                session.add(ProjectModel(
                    id=project_id, display_name=project_id, repository="issue753-test",
                ))
            for project_id, run_id in ((project_a, run_a), (project_b, run_b), (project_b, run_c)):
                session.add(OrchestrationRunModel(
                    id=run_id, project_id=project_id, change_name=run_id,
                    base_sha="0" * 40, current_stage="ADMITTED", resumable_stage="ADMITTED",
                    current_generation=1, is_active=True,
                ))
            session.commit()

        with manager.session() as session:
            dispatcher = DurableSequentialDispatcher(session)
            active = dispatcher.take(
                project_id=project_a, run_id=run_a, stage="ADMITTED", generation=1,
                candidate_sha=None, owner_instance_id=f"issue753-live-{suffix}",
            )
            assert active.status == "DISPATCH"
            blocker = dispatcher.take(
                project_id=project_b, run_id=run_b, stage="ADMITTED", generation=1,
                candidate_sha=None, owner_instance_id=f"issue753-blocker-{suffix}",
            )
            assert blocker.status == "DISPATCH"
            waiting = dispatcher.take(
                project_id=project_b, run_id=run_c, stage="ADMITTED", generation=1,
                candidate_sha=None, owner_instance_id=f"issue753-wait-{suffix}",
            )
            assert waiting.status == "WAIT"
            session.commit()

        with manager.session() as session:
            dispatcher = DurableSequentialDispatcher(session)
            blocked = dispatcher.reconcile_pending(owner_instance_id=f"issue753-recovery-{suffix}")
            assert any(item.run_id == run_a and item.status == "LIVE" for item in blocked)
            assert not any(item.run_id == run_c and item.status == "DISPATCH" for item in blocked)
            dispatcher.release(active.lease)
            dispatcher.release(blocker.lease)
            session.commit()

        with manager.session() as session:
            recovered = DurableSequentialDispatcher(session).reconcile_pending(
                owner_instance_id=f"issue753-recovery-{suffix}"
            )
            assert any(item.run_id == run_c and item.status == "DISPATCH" for item in recovered)
    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(
                OrchestrationStageEventModel.run_id.in_([run_a, run_b, run_c])
            ))
            session.execute(delete(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key.like(f"dispatch:{project_a}:%")
                | RecoveryClaimModel.claim_key.like(f"dispatch:{project_b}:%")
                | (RecoveryClaimModel.claim_key == DurableSequentialDispatcher.project_claim_key(project_a))
                | (RecoveryClaimModel.claim_key == DurableSequentialDispatcher.project_claim_key(project_b))
            ))
            session.execute(delete(OrchestrationRunModel).where(
                OrchestrationRunModel.id.in_([run_a, run_b, run_c])
            ))
            session.execute(delete(ProjectModel).where(ProjectModel.id.in_([project_a, project_b])))


def test_ambiguous_recovery_in_one_project_does_not_block_waiting_work_in_another_project():
    suffix = uuid4().hex
    project_a = f"issue753-project-{suffix}-ambiguous"
    project_b = f"issue753-project-{suffix}-waiting"
    run_a = f"issue753-run-{suffix}-ambiguous"
    run_b_blocker = f"issue753-run-{suffix}-blocker"
    run_b_waiting = f"issue753-run-{suffix}-waiting"
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    try:
        with manager.session() as session:
            session.add_all([
                ProjectModel(id=project_a, display_name=project_a, repository="issue753-test"),
                ProjectModel(id=project_b, display_name=project_b, repository="issue753-test"),
                OrchestrationRunModel(
                    id=run_a, project_id=project_a, change_name=run_a,
                    base_sha="0" * 40, current_stage="ADMITTED", resumable_stage="ADMITTED",
                    current_generation=1, is_active=True,
                ),
                OrchestrationRunModel(
                    id=run_b_blocker, project_id=project_b, change_name=run_b_blocker,
                    base_sha="0" * 40, current_stage="ADMITTED", resumable_stage="ADMITTED",
                    current_generation=1, is_active=True,
                ),
                OrchestrationRunModel(
                    id=run_b_waiting, project_id=project_b, change_name=run_b_waiting,
                    base_sha="0" * 40, current_stage="ADMITTED", resumable_stage="ADMITTED",
                    current_generation=1, is_active=True,
                ),
            ])
            session.commit()

        with manager.session() as session:
            dispatcher = DurableSequentialDispatcher(session)
            ambiguous = dispatcher.take(
                project_id=project_a, run_id=run_a, stage="ADMITTED", generation=1,
                candidate_sha=None, owner_instance_id=f"issue753-ambiguous-{suffix}",
                process_identity={"status": "GONE"},
            )
            blocker = dispatcher.take(
                project_id=project_b, run_id=run_b_blocker, stage="ADMITTED", generation=1,
                candidate_sha=None, owner_instance_id=f"issue753-blocker-{suffix}",
            )
            waiting = dispatcher.take(
                project_id=project_b, run_id=run_b_waiting, stage="ADMITTED", generation=1,
                candidate_sha=None, owner_instance_id=f"issue753-waiting-{suffix}",
            )
            assert ambiguous.lease and blocker.lease and waiting.status == "WAIT"
            session.add(OrchestrationExternalActionModel(
                id=f"issue753-ambiguous-action-{suffix}", run_id=run_a,
                action_key=f"issue753-ambiguous-action-{suffix}",
                action_type=ExternalActionType.ISSUE_CREATE.value,
                target_identity="issue753-ambiguous-target", request_fingerprint="a" * 64,
                status=ExternalActionStatus.EXECUTING.value,
                remote_identifier="remote-ambiguous", result_payload={},
            ))
            session.execute(update(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key.in_([
                    ambiguous.lease.claim_key,
                    DurableSequentialDispatcher.project_claim_key(project_a),
                ])
            ).values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=1)))
            dispatcher.release(blocker.lease)
            session.commit()

        with manager.session() as session:
            observations = DurableSequentialDispatcher(session).reconcile_pending(
                owner_instance_id=f"issue753-recovery-{suffix}",
                process_state=lambda _identity: "GONE",
            )
            assert any(
                item.run_id == run_a
                and item.status == "WAIT"
                and item.reason == "ambiguous_external_effect"
                for item in observations
            )
            recovered = next(item for item in observations if item.run_id == run_b_waiting)
            assert recovered.status == "DISPATCH"
            DurableSequentialDispatcher(session).release(recovered.lease)
            session.commit()
    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(
                OrchestrationStageEventModel.run_id.in_([run_a, run_b_blocker, run_b_waiting])
            ))
            session.execute(delete(OrchestrationExternalActionModel).where(
                OrchestrationExternalActionModel.run_id == run_a
            ))
            session.execute(delete(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key.like(f"dispatch:{project_a}:%")
                | RecoveryClaimModel.claim_key.like(f"dispatch:{project_b}:%")
                | (RecoveryClaimModel.claim_key == DurableSequentialDispatcher.project_claim_key(project_a))
                | (RecoveryClaimModel.claim_key == DurableSequentialDispatcher.project_claim_key(project_b))
            ))
            session.execute(delete(OrchestrationRunModel).where(
                OrchestrationRunModel.id.in_([run_a, run_b_blocker, run_b_waiting])
            ))
            session.execute(delete(ProjectModel).where(ProjectModel.id.in_([project_a, project_b])))


def test_scheduler_selection_includes_idle_projects_alongside_active_projects():
    from minime.cli.main import _select_active_scheduler_projects

    active = SimpleNamespace(
        project_id="active", is_active=True, status="ACTIVE", execution_policy={"is_executor": True}
    )
    idle = SimpleNamespace(
        project_id="idle", is_active=True, status="ACTIVE", execution_policy={"is_executor": True}
    )
    runs = {"active": [object()], "idle": []}
    repository = SimpleNamespace(list_runs=lambda *, project_id, is_active=True: runs[project_id])

    selected = _select_active_scheduler_projects([active, idle], repository)

    assert [project.project_id for project in selected] == ["idle", "active"]


def test_waiting_fifo_identity_is_not_closed_by_a_later_stage_result():
    suffix = uuid4().hex
    project_id = f"issue753-project-{suffix}-fifo"
    run_id = f"issue753-run-{suffix}-fifo"
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    try:
        with manager.session() as session:
            session.add(ProjectModel(id=project_id, display_name=project_id, repository="issue753-test"))
            session.add(OrchestrationRunModel(
                id=run_id, project_id=project_id, change_name=run_id,
                base_sha="0" * 40, current_stage="ADMITTED", resumable_stage="ADMITTED",
                current_generation=1, current_candidate_sha="a" * 40, is_active=True,
            ))
            session.add_all([
                OrchestrationStageEventModel(
                    id=str(uuid4()), run_id=run_id, from_stage="ADMITTED", to_stage="ADMITTED",
                    event_type="DISPATCH_WAITING", evidence_references={
                        "stage": "ADMITTED", "generation": 1, "candidate_sha": "a" * 40,
                    },
                ),
                OrchestrationStageEventModel(
                    id=str(uuid4()), run_id=run_id, from_stage="EXPLORING", to_stage="EXPLORING",
                    event_type="DISPATCH_COMPLETED", evidence_references={
                        "dispatch_status": "COMPLETED", "stage": "EXPLORING",
                        "generation": 2, "candidate_sha": "b" * 40,
                    },
                ),
            ])
            session.commit()
            waiting = DurableSequentialDispatcher(session)._waiting()
            assert [run.id for run in waiting] == [run_id]
    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(
                OrchestrationStageEventModel.run_id == run_id
            ))
            session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.id == run_id))
            session.execute(delete(ProjectModel).where(ProjectModel.id == project_id))


def test_cancelled_run_releases_only_its_durable_dispatch_capacity():
    suffix = uuid4().hex
    project_id = f"issue753-project-{suffix}"
    run_id = f"issue753-cancelled-{suffix}"
    next_run_id = f"issue753-next-{suffix}"
    owner = f"issue753-cancel-owner-{suffix}"
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    try:
        with manager.session() as session:
            session.add(ProjectModel(id=project_id, display_name="Issue 753 cancellation", repository="issue753-test"))
            for current_run_id in (run_id, next_run_id):
                session.add(OrchestrationRunModel(
                    id=current_run_id, project_id=project_id, change_name=current_run_id,
                    base_sha="0" * 40, current_stage="ADMITTED", resumable_stage="ADMITTED",
                    current_generation=1, is_active=True,
                ))
            session.commit()

        with manager.session() as session:
            dispatcher = DurableSequentialDispatcher(session)
            lease = dispatcher.take(
                run_id=run_id, stage="ADMITTED", generation=1, candidate_sha=None,
                owner_instance_id=owner,
            ).lease
            assert lease is not None
            assert dispatcher.release_run(run_id) == 1
            session.commit()

        with manager.session() as session:
            project_claim = session.get(
                RecoveryClaimModel, DurableSequentialDispatcher.project_claim_key(project_id)
            )
            assert project_claim is not None and project_claim.released_at is not None
            next_lease = DurableSequentialDispatcher(session).take(
                run_id=next_run_id, stage="ADMITTED", generation=1, candidate_sha=None,
                owner_instance_id=f"issue753-next-owner-{suffix}",
            ).lease
            assert next_lease is not None
            DurableSequentialDispatcher(session).release(next_lease)
            session.commit()
    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(
                OrchestrationStageEventModel.run_id.in_([run_id, next_run_id])
            ))
            session.execute(delete(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key.like(f"dispatch:{run_id}:%")
                | RecoveryClaimModel.claim_key.like(f"dispatch:{next_run_id}:%")
            ))
            session.execute(delete(OrchestrationRunModel).where(
                OrchestrationRunModel.id.in_([run_id, next_run_id])
            ))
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
                RecoveryClaimModel.claim_key.in_([
                    DurableSequentialDispatcher.project_claim_key(project_id), old.lease.claim_key
                ])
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


def test_coordinator_handoff_commits_before_first_stage_boundary(tmp_path):
    suffix = uuid4().hex
    project_id = f"issue753-project-{suffix}"
    run_id = f"issue753-run-{suffix}"
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    observed = []
    try:
        with manager.session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(Project(
                project_id=project_id, display_name="Issue 753 coordinator handoff",
                repository="issue753-test",
            ))
            uow.project_managed_repository_bindings.save(ProjectManagedRepositoryBinding(
                project_id=project_id, canonical_repository_identity="github.com/issue753-test",
                managed_repository_root=str(tmp_path), worktree_parent_dir=str(tmp_path.parent),
            ))
            uow.orchestration_runs.save(OrchestrationRun(
                run_id=run_id, project_id=project_id, change_name="issue753-handoff",
                base_sha="0" * 40, current_stage="ADMITTED", resumable_stage="ADMITTED",
                current_generation=1, is_active=True,
                stop_details={
                    "issue_number": 753, "issue_title": "Issue 753",
                    "request_normalization": {"normalized": True, "normalized_body": "handoff"},
                },
            ))
            session.commit()

        with manager.session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            worktree_manager = MagicMock()
            worktree_manager.create_request_worktree = AsyncMock(
                return_value=SimpleNamespace(path=tmp_path)
            )
            coordinator = NativeOrchestrationCoordinator(
                uow_factory=lambda: uow, github_adapter=MagicMock(),
                ticket_adapter=None, worktree_manager=worktree_manager,
                agent_runner=MagicMock(),
            )

            def stop_at_first_stage_boundary(_uow, run, _stage):
                with manager.session() as observer:
                    committed = observer.scalars(select(OrchestrationStageEventModel).where(
                        OrchestrationStageEventModel.run_id == run.run_id,
                        OrchestrationStageEventModel.event_type == "DISPATCH_COMMITTED",
                    )).all()
                    observed.append(len(committed))
                raise coordinator_module._StageBoundary()

            coordinator._update_stage = stop_at_first_stage_boundary
            result = asyncio.run(coordinator.execute_project_request(
                project_id, target_run_id=run_id,
            ))
            assert result.status == "PAUSED"
            assert observed == [1]
            assert len(session.scalars(select(OrchestrationStageEventModel).where(
                OrchestrationStageEventModel.run_id == run_id,
                OrchestrationStageEventModel.event_type == "DISPATCH_COMMITTED",
            )).all()) == 1
    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(
                OrchestrationStageEventModel.run_id == run_id
            ))
            session.execute(delete(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key.like(f"dispatch:{run_id}:%")
            ))
            session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.id == run_id))
            session.execute(delete(ProjectManagedRepositoryBindingModel).where(
                ProjectManagedRepositoryBindingModel.project_id == project_id
            ))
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
                RecoveryClaimModel.claim_key.in_([
                    DurableSequentialDispatcher.project_claim_key(project_id), first.lease.claim_key
                ])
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
            session.add(OrchestrationExternalActionModel(
                id=f"issue753-action-{suffix}", run_id=run_id, action_key="action-753",
                action_type=ExternalActionType.ISSUE_CREATE.value,
                target_identity="issue753-target", request_fingerprint="f" * 64,
                status=ExternalActionStatus.EXECUTING.value,
                remote_identifier="remote-42", result_payload={"provider": "observed"},
            ))
            session.flush()
            action_repo = PostgresOrchestrationExternalActionRepository(session)
            status = DurableSequentialDispatcher(session).reconcile_external_effect(
                lease=lease,
                action_key="action-753",
                observed_result=ExternalActionResult(
                    outcome=ExternalOutcome.UNKNOWN, source_adapter="issue753-test"
                ),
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


def test_accepted_gate_wait_recovers_once_after_restart(monkeypatch):
    from minime.api import app as app_module
    from minime.services.apply_checkpoint_recovery import human_gate_fingerprint

    suffix = uuid4().hex
    project_id = f"issue753-project-{suffix}"
    run_id = f"issue753-run-{suffix}"
    action_id = f"issue753-gate-action-{suffix}"
    candidate_sha = "c" * 40
    gate_payload = {
        "gate_id": f"gate-{suffix}", "gate": "manual_review", "question": "¿Continuar?",
        "options": ["Sí", "No"],
    }
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    calls = []

    async def fake_execute(project_id, body, **kwargs):
        calls.append((project_id, body, kwargs))

    monkeypatch.setenv("MINIME_DATABASE_URL", os.environ["MINIME_TEST_DATABASE_URL"])
    monkeypatch.setattr(app_module.db_manager, "_sessionmaker", manager.sessionmaker)
    monkeypatch.setattr(app_module, "_execute_request_in_fresh_session", fake_execute)
    try:
        with manager.session() as session:
            session.add(ProjectModel(
                id=project_id, display_name="Issue 753 gate recovery", repository="issue753-test",
            ))
            session.add(OrchestrationRunModel(
                id=run_id, project_id=project_id, change_name=f"issue753-{suffix}",
                base_sha="0" * 40, current_stage="ADMITTED", resumable_stage="ADMITTED",
                current_generation=1, current_candidate_sha=candidate_sha, is_active=True,
                human_gate="NEEDS_HUMAN", stop_details={"human_payload": gate_payload},
            ))
            uow = PostgresPersistenceUnitOfWork(session)
            uow.operator_actions.save(OperatorActionRecord(
                action_request_id=action_id, project_id=project_id,
                change_name=f"issue753-{suffix}", run_id=run_id,
                action_type=OperatorActionType.RESOLVE_GATE,
                precondition_stage="ADMITTED", precondition_gate="manual_review",
                parameters_json={
                    "gate_fingerprint": human_gate_fingerprint(run_id, "ADMITTED", gate_payload),
                    "candidate_sha": candidate_sha,
                    "accepted_response": "Sí",
                },
            ))
            session.commit()

        asyncio.run(app_module._reconcile_durable_dispatches())
        asyncio.run(app_module._reconcile_durable_dispatches())
        assert len(calls) == 1
        assert calls[0][1].operator_clarification == "Sí"
        assert calls[0][2]["target_run_id"] == run_id
        with manager.session() as session:
            session.execute(update(OrchestrationRunModel).where(
                OrchestrationRunModel.id == run_id
            ).values(current_candidate_sha="d" * 40))
            session.commit()
        asyncio.run(app_module._reconcile_durable_dispatches())
        assert len(calls) == 1
    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(
                OrchestrationStageEventModel.run_id == run_id
            ))
            session.execute(delete(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key.like(f"dispatch:{project_id}:%")
                | (RecoveryClaimModel.claim_key == DurableSequentialDispatcher.project_claim_key(project_id))
            ))
            session.execute(delete(OperatorActionRecordModel).where(
                OperatorActionRecordModel.action_request_id == action_id
            ))
            session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.id == run_id))
            session.execute(delete(ProjectModel).where(ProjectModel.id == project_id))


def test_scheduler_only_doc_closing_wait_is_not_claimed_by_generic_recovery():
    suffix = uuid4().hex
    project_id = f"issue753-project-{suffix}-doc"
    run_id = f"issue753-run-{suffix}-doc"
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    try:
        with manager.session() as session:
            session.add(ProjectModel(id=project_id, display_name=project_id, repository="issue753-test"))
            session.add(OrchestrationRunModel(
                id=run_id, project_id=project_id, change_name=run_id,
                base_sha="0" * 40, current_stage="DOC_CLOSING", resumable_stage="DOC_CLOSING",
                current_generation=1, is_active=True,
            ))
            session.add(OrchestrationStageEventModel(
                id=str(uuid4()),
                run_id=run_id, event_type="DISPATCH_WAITING", from_stage="DOC_CLOSING",
                to_stage="DOC_CLOSING", evidence_references={
                    "stage": "DOC_CLOSING", "generation": 1, "candidate_sha": None,
                },
            ))
            session.commit()
            observations = DurableSequentialDispatcher(session).reconcile_pending(
                owner_instance_id=f"issue753-api-recovery-{suffix}",
                excluded_stages={"DOC_CLOSING"},
            )
            assert observations == []
            assert session.get(
                RecoveryClaimModel, DurableSequentialDispatcher.project_claim_key(project_id)
            ) is None
    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(
                OrchestrationStageEventModel.run_id == run_id
            ))
            session.execute(delete(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key.like(f"dispatch:{project_id}:%")
                | (RecoveryClaimModel.claim_key == DurableSequentialDispatcher.project_claim_key(project_id))
            ))
            session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.id == run_id))
            session.execute(delete(ProjectModel).where(ProjectModel.id == project_id))


def test_scheduler_dispatches_recovered_retry_to_independent_worker(monkeypatch, tmp_path):
    from minime.api import app as app_module
    from minime.cli import main as cli_main
    from minime.services import watchdog_service

    suffix = uuid4().hex
    project_id = f"issue753-project-{suffix}-scheduler"
    run_id = f"issue753-run-{suffix}-scheduler"
    action_id = f"issue753-retry-{suffix}"
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    calls = []
    worker_errors = []

    class Wakeup:
        def __init__(self, *_args, **_kwargs):
            pass

        def start(self):
            pass

        def wait(self, *_args, **_kwargs):
            pass

        def stop(self):
            pass

    class Registry:
        def start(self):
            pass

        def close_all(self):
            pass

    async def fake_execute(project_id, body, **kwargs):
        calls.append((project_id, body, kwargs))
        try:
            result = SimpleNamespace(
                status="RESOLVED", run_id=run_id,
                current_stage=SimpleNamespace(value="EXPLORING"),
                message="controlled retry result",
            )
            with manager.session() as session:
                uow = PostgresPersistenceUnitOfWork(session)
                app_module.complete_recovery_action(uow, kwargs["intent_key"], result)
                dispatcher = DurableSequentialDispatcher(session)
                dispatcher.complete(kwargs["dispatch_lease"], status="COMPLETED", evidence={"controlled": True})
                dispatcher.release(kwargs["dispatch_lease"])
                session.commit()
        except Exception as exc:
            worker_errors.append(repr(exc))
            raise

    monkeypatch.setattr(cli_main, "db_manager", manager)
    monkeypatch.setattr("minime.services.scheduler_wakeup.SchedulerWakeupBridge", Wakeup)
    monkeypatch.setattr("minime.services.github_adapter_registry.GitHubAdapterRegistry", Registry)
    monkeypatch.setattr(watchdog_service, "fetch_pr1_state_for_watchdog", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(watchdog_service.WatchdogObservationService, "observe", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(watchdog_service.WatchdogObservationService, "observe_human_gate", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(app_module, "_execute_request_in_fresh_session", fake_execute)
    try:
        with manager.session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(Project(
                project_id=project_id, display_name=project_id, repository="issue753-test",
                execution_policy={"is_executor": True},
            ))
            uow.project_managed_repository_bindings.save(ProjectManagedRepositoryBinding(
                project_id=project_id, canonical_repository_identity="github.com/issue753-test",
                managed_repository_root=str(tmp_path), worktree_parent_dir=str(tmp_path / "worktrees"),
            ))
            uow.orchestration_runs.save(OrchestrationRun(
                run_id=run_id, project_id=project_id, change_name=run_id,
                base_sha="0" * 40, current_stage="EXPLORING", resumable_stage="EXPLORING",
                current_generation=1, current_candidate_sha="a" * 40, is_active=True,
            ))
            uow.operator_actions.save(OperatorActionRecord(
                action_request_id=action_id, project_id=project_id, change_name=run_id,
                run_id=run_id, action_type=OperatorActionType.RETRY,
                status="ACCEPTED", precondition_stage="EXPLORING",
                parameters_json={"stage": "explore"},
            ))
            session.flush()
            session.add(OrchestrationStageEventModel(
                id=str(uuid4()), run_id=run_id, from_stage="EXPLORING", to_stage="EXPLORING",
                event_type="DISPATCH_WAITING", evidence_references={
                    "stage": "EXPLORING", "generation": 1, "candidate_sha": "a" * 40,
                },
            ))
            session.commit()

        cli_main.scheduler_run_cmd(poll_interval=0, max_iterations=3)

        assert len(calls) == 1
        assert calls[0][0] == project_id
        assert calls[0][1].target_run_id == run_id
        assert calls[0][1].explore_recovery_authorization_id == action_id
        assert calls[0][2]["intent_key"] == action_id
        assert not worker_errors
        with manager.session() as session:
            action = PostgresPersistenceUnitOfWork(session).operator_actions.get_by_request_id(action_id)
            assert action.status == "COMPLETED"
            assert action.result_payload_json["run_id"] == run_id
    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(
                OrchestrationStageEventModel.run_id == run_id
            ))
            session.execute(delete(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key.like(f"dispatch:{project_id}:%")
                | (RecoveryClaimModel.claim_key == DurableSequentialDispatcher.project_claim_key(project_id))
            ))
            session.execute(delete(OperatorActionRecordModel).where(
                OperatorActionRecordModel.action_request_id == action_id
            ))
            session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.id == run_id))
            session.execute(delete(ProjectManagedRepositoryBindingModel).where(
                ProjectManagedRepositoryBindingModel.project_id == project_id
            ))
            session.execute(delete(ProjectModel).where(ProjectModel.id == project_id))


def test_real_scheduler_admits_project_b_while_project_a_worker_is_held(monkeypatch, tmp_path):
    from minime.api import app as app_module
    from minime.cli import main as cli_main
    from minime.services import watchdog_service
    from threading import Event
    import time

    suffix = uuid4().hex
    project_a = f"issue753-project-{suffix}-a"
    project_b = f"issue753-project-{suffix}-b"
    run_a = f"issue753-run-{suffix}-a"
    run_b = f"issue753-run-{suffix}-b"
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    a_started = Event()
    b_created = Event()
    b_started = Event()
    a_released = Event()
    timestamps = {}

    class Wakeup:
        def __init__(self, *_args, **_kwargs):
            pass

        def start(self):
            pass

        def wait(self, *_args, **_kwargs):
            b_created.wait(5)

        def stop(self):
            pass

    class Registry:
        def start(self):
            pass

        def close_all(self):
            pass

    async def controlled_executor(project_id, _body, **kwargs):
        timestamps[f"{project_id}:started"] = time.monotonic()
        if project_id == project_a:
            a_started.set()
            with manager.session() as session:
                uow = PostgresPersistenceUnitOfWork(session)
                uow.projects.save(Project(
                    project_id=project_b, display_name=project_b, repository="issue753-test",
                    execution_policy={"is_executor": True},
                ))
                uow.project_managed_repository_bindings.save(ProjectManagedRepositoryBinding(
                    project_id=project_b, canonical_repository_identity=f"github.com/{project_b}",
                    managed_repository_root=str(tmp_path / project_b),
                    worktree_parent_dir=str(tmp_path / "worktrees"),
                ))
                uow.orchestration_runs.save(OrchestrationRun(
                    run_id=run_b, project_id=project_b, change_name=run_b,
                    base_sha="0" * 40, current_stage="ADMITTED", resumable_stage="ADMITTED",
                    current_generation=1, current_candidate_sha="a" * 40, is_active=True,
                ))
                session.add(OrchestrationStageEventModel(
                    id=str(uuid4()), run_id=run_b, from_stage="ADMITTED", to_stage="ADMITTED",
                    event_type="DISPATCH_WAITING", evidence_references={
                        "stage": "ADMITTED", "generation": 1, "candidate_sha": "a" * 40,
                    },
                ))
                session.commit()
                b_created.set()
            assert b_started.wait(5), "Project B was not admitted while A remained held"
            timestamps[f"{project_id}:released"] = time.monotonic()
            a_released.set()
        else:
            assert a_started.wait(5), "Project A did not start before Project B"
            b_started.set()
        lease = kwargs["dispatch_lease"]
        with manager.session() as session:
            dispatcher = DurableSequentialDispatcher(session)
            dispatcher.complete(lease, status="COMPLETED", evidence={"controlled_executor": True})
            dispatcher.release(lease)
            session.commit()

    monkeypatch.setattr(cli_main, "db_manager", manager)
    monkeypatch.setattr("minime.services.scheduler_wakeup.SchedulerWakeupBridge", Wakeup)
    monkeypatch.setattr("minime.services.github_adapter_registry.GitHubAdapterRegistry", Registry)
    monkeypatch.setattr(watchdog_service, "fetch_pr1_state_for_watchdog", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(watchdog_service.WatchdogObservationService, "observe", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(watchdog_service.WatchdogObservationService, "observe_human_gate", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(app_module, "_execute_request_in_fresh_session", controlled_executor)
    try:
        with manager.session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(Project(
                project_id=project_a, display_name=project_a, repository="issue753-test",
                execution_policy={"is_executor": True},
            ))
            uow.project_managed_repository_bindings.save(ProjectManagedRepositoryBinding(
                project_id=project_a, canonical_repository_identity=f"github.com/{project_a}",
                managed_repository_root=str(tmp_path / project_a),
                worktree_parent_dir=str(tmp_path / "worktrees"),
            ))
            uow.orchestration_runs.save(OrchestrationRun(
                run_id=run_a, project_id=project_a, change_name=run_a,
                base_sha="0" * 40, current_stage="ADMITTED", resumable_stage="ADMITTED",
                current_generation=1, current_candidate_sha="a" * 40, is_active=True,
            ))
            session.add(OrchestrationStageEventModel(
                id=str(uuid4()), run_id=run_a, from_stage="ADMITTED", to_stage="ADMITTED",
                event_type="DISPATCH_WAITING", evidence_references={
                    "stage": "ADMITTED", "generation": 1, "candidate_sha": "a" * 40,
                },
            ))
            session.commit()

        cli_main.scheduler_run_cmd(poll_interval=0, max_iterations=3)

        assert a_started.is_set() and b_started.is_set() and a_released.is_set()
        assert timestamps[f"{project_b}:started"] < timestamps[f"{project_a}:released"]
        with manager.session() as session:
            events = session.scalars(select(OrchestrationStageEventModel).where(
                OrchestrationStageEventModel.run_id.in_([run_a, run_b])
            )).all()
            for run_id in (run_a, run_b):
                run_events = [event.event_type for event in events if event.run_id == run_id]
                assert run_events.count("DISPATCH_COMMITTED") == 1
                assert run_events.count("DISPATCH_COMPLETED") == 1
    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(
                OrchestrationStageEventModel.run_id.in_([run_a, run_b])
            ))
            session.execute(delete(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key.like(f"dispatch:{project_a}:%")
                | RecoveryClaimModel.claim_key.like(f"dispatch:{project_b}:%")
                | (RecoveryClaimModel.claim_key == DurableSequentialDispatcher.project_claim_key(project_a))
                | (RecoveryClaimModel.claim_key == DurableSequentialDispatcher.project_claim_key(project_b))
            ))
            session.execute(delete(OrchestrationRunModel).where(
                OrchestrationRunModel.id.in_([run_a, run_b])
            ))
            session.execute(delete(ProjectManagedRepositoryBindingModel).where(
                ProjectManagedRepositoryBindingModel.project_id.in_([project_a, project_b])
            ))
            session.execute(delete(ProjectModel).where(ProjectModel.id.in_([project_a, project_b])))


def test_reconciliation_skips_a_locked_claim_and_dispatches_project_b():
    suffix = uuid4().hex
    project_a = f"issue753-project-{suffix}-lock-a"
    project_b = f"issue753-project-{suffix}-lock-b"
    run_a = f"issue753-run-{suffix}-lock-a"
    run_b = f"issue753-run-{suffix}-lock-b"
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    owner = f"issue753-lock-owner-{suffix}"
    try:
        with manager.session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            for project_id, run_id in ((project_a, run_a), (project_b, run_b)):
                uow.projects.save(Project(
                    project_id=project_id, display_name=project_id, repository="issue753-test",
                ))
                uow.orchestration_runs.save(OrchestrationRun(
                    run_id=run_id, project_id=project_id, change_name=run_id,
                    base_sha="0" * 40, current_stage="ADMITTED", resumable_stage="ADMITTED",
                    current_generation=1, current_candidate_sha="a" * 40, is_active=True,
                ))
            session.flush()
            dispatcher = DurableSequentialDispatcher(session)
            lease_a = dispatcher.take(
                project_id=project_a, run_id=run_a, stage="ADMITTED", generation=1,
                candidate_sha="a" * 40, owner_instance_id=owner,
                process_identity={"pid": 1, "start_time": "issue753"},
            ).lease
            lease_b = dispatcher.take(
                project_id=project_b, run_id=run_b, stage="ADMITTED", generation=1,
                candidate_sha="a" * 40, owner_instance_id=owner,
                process_identity={"pid": 1, "start_time": "issue753"},
            ).lease
            assert lease_a is not None and lease_b is not None
            session.execute(update(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key.in_([
                    lease_a.claim_key,
                    lease_b.claim_key,
                    DurableSequentialDispatcher.project_claim_key(project_a),
                    DurableSequentialDispatcher.project_claim_key(project_b),
                ])
            ).values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=1)))
            session.commit()

        lock_context = manager.session()
        lock_session = lock_context.__enter__()
        try:
            lock_session.execute(
                select(RecoveryClaimModel)
                .where(RecoveryClaimModel.claim_key == lease_a.claim_key)
                .with_for_update()
            ).first()
            with manager.session() as recovery_session:
                observations = DurableSequentialDispatcher(recovery_session).reconcile_pending(
                    owner_instance_id=f"issue753-recovery-{suffix}",
                    process_state=lambda _identity: "GONE",
                )
                recovery_session.commit()
                assert any(item.run_id == run_b and item.status == "DISPATCH" for item in observations)
                assert not any(item.run_id == run_a and item.status == "DISPATCH" for item in observations)
        finally:
            lock_context.__exit__(None, None, None)
    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(
                OrchestrationStageEventModel.run_id.in_([run_a, run_b])
            ))
            session.execute(delete(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key.like(f"dispatch:{project_a}:%")
                | RecoveryClaimModel.claim_key.like(f"dispatch:{project_b}:%")
                | (RecoveryClaimModel.claim_key == DurableSequentialDispatcher.project_claim_key(project_a))
                | (RecoveryClaimModel.claim_key == DurableSequentialDispatcher.project_claim_key(project_b))
            ))
            session.execute(delete(OrchestrationRunModel).where(
                OrchestrationRunModel.id.in_([run_a, run_b])
            ))
            session.execute(delete(ProjectModel).where(ProjectModel.id.in_([project_a, project_b])))


@pytest.mark.skipif(
    not os.environ.get("MINIME_TEST_DATABASE_URL"),
    reason="PostgreSQL test database required",
)
def test_reconcile_recovers_expired_claim_owned_by_same_idle_scheduler(tmp_path):
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    suffix = uuid4().hex[:8]
    project_id = f"proj-same-owner-{suffix}"
    run_id = f"run-same-owner-{suffix}"
    owner = f"cli-scheduler:{os.getpid()}"
    try:
        with manager.session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(Project(
                project_id=project_id, display_name=project_id, repository="org/repo",
            ))
            uow.orchestration_runs.save(OrchestrationRun(
                run_id=run_id, project_id=project_id, change_name=run_id,
                base_sha="0" * 40, current_stage="PR1_PENDING", resumable_stage="PR1_PENDING",
                current_generation=1, current_candidate_sha="a" * 40, is_active=True,
            ))
            session.flush()
            dispatcher = DurableSequentialDispatcher(session)
            lease = dispatcher.take(
                project_id=project_id, run_id=run_id, stage="PR1_PENDING", generation=1,
                candidate_sha="a" * 40, owner_instance_id=owner,
                process_identity={"pid": os.getpid(), "start_time": "same-owner"},
            ).lease
            assert lease is not None
            session.execute(update(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key.in_([
                    lease.claim_key,
                    DurableSequentialDispatcher.project_claim_key(project_id),
                ])
            ).values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=1)))
            session.commit()

        with manager.session() as recovery_session:
            observations = DurableSequentialDispatcher(recovery_session).reconcile_pending(
                owner_instance_id=owner,
                process_state=lambda _identity: "LIVE",
                excluded_projects=set(),
            )
            recovery_session.commit()
            assert any(item.run_id == run_id and item.status == "DISPATCH" for item in observations)
    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(OrchestrationStageEventModel.run_id == run_id))
            session.execute(delete(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key.like(f"dispatch:{project_id}:%")
                | (RecoveryClaimModel.claim_key == DurableSequentialDispatcher.project_claim_key(project_id))
            ))
            session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.id == run_id))
            session.execute(delete(ProjectModel).where(ProjectModel.id == project_id))
