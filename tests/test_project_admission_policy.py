import os
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import delete, select

from minime.services.project_admission_policy import ProjectAdmissionPolicy


def project(project_id, *, executor=True, paused=False, resource=None, capacity=None, sequential=False):
    return SimpleNamespace(
        project_id=project_id,
        status="ACTIVE",
        execution_policy={
            "is_executor": executor,
            "effective_pause": paused,
            "shared_capacity_resource": resource,
            "shared_capacity_limit": capacity,
            "sequential_fallback_enabled": sequential,
            "rotation_enabled": True,
        },
    )


def test_normal_admission_is_parallel_and_ignores_legacy_rotation():
    selected = ProjectAdmissionPolicy.authorized_projects([project("b"), project("a")])
    assert [item.project_id for item in selected] == ["a", "b"]


def test_resource_configuration_is_explicit_and_unconfigured_is_unbounded():
    assert ProjectAdmissionPolicy.resource_config(project("a", resource="r1", capacity=1)) == ("r1", 1)
    assert ProjectAdmissionPolicy.resource_config(project("c")) is None


def test_sequential_fallback_is_explicit_and_reversible():
    assert ProjectAdmissionPolicy.sequential_fallback_enabled([project("a", sequential=True)]) is True
    assert ProjectAdmissionPolicy.sequential_fallback_enabled([project("a"), project("b")]) is False


def test_scheduler_fallback_drains_active_runs_before_new_admission():
    from minime.cli.main import _select_active_scheduler_projects

    projects = [project("a", sequential=True), project("b", sequential=True)]
    runs = SimpleNamespace(
        list_runs=lambda *, project_id, is_active=True: [object()] if project_id == "a" else []
    )

    selected = _select_active_scheduler_projects(projects, runs)

    assert [item.project_id for item in selected] == ["a"]


def test_scheduler_normal_mode_keeps_independent_projects_parallel():
    from minime.cli.main import _select_active_scheduler_projects

    projects = [project("b"), project("a")]
    runs = SimpleNamespace(list_runs=lambda *, project_id, is_active=True: [])

    selected = _select_active_scheduler_projects(projects, runs)

    assert [item.project_id for item in selected] == ["a", "b"]


class _Projects:
    def __init__(self, values):
        self.values = {item.project_id: item for item in values}

    def list_all(self):
        return list(self.values.values())

    def get_by_id(self, project_id):
        return self.values.get(project_id)

    def save(self, project):
        self.values[project.project_id] = project


class _Uow:
    def __init__(self, values):
        self.projects = _Projects(values)

    def commit(self):
        pass


def test_fallback_toggle_is_reversible_without_changing_authorization_or_pause():
    from minime.services.project_service import ProjectService

    values = [
        project("a", executor=True, paused=False),
        project("b", executor=True, paused=True),
    ]
    service = ProjectService(_Uow(values))

    assert service.set_sequential_fallback_enabled(True)["sequential_fallback_enabled"] is True
    assert all(item.execution_policy["sequential_fallback_enabled"] for item in values)
    assert [item.execution_policy["is_executor"] for item in values] == [True, True]
    assert values[1].execution_policy["effective_pause"] is True

    result = service.set_sequential_fallback_enabled(False)

    assert result["sequential_fallback_enabled"] is False
    assert not any(item.execution_policy["sequential_fallback_enabled"] for item in values)
    assert [item.execution_policy["is_executor"] for item in values] == [True, True]
    assert values[1].execution_policy["effective_pause"] is True


@pytest.mark.skipif(
    not os.environ.get("MINIME_TEST_DATABASE_URL"),
    reason="MINIME_TEST_DATABASE_URL is required for the private PostgreSQL proof",
)
def test_postgres_dispatcher_scopes_shared_capacity_and_releases_fifo():
    from minime.db.models import OrchestrationRunModel, OrchestrationStageEventModel, ProjectModel
    from minime.db.session import DatabaseSessionManager
    from minime.services.durable_sequential_dispatch import DurableSequentialDispatcher

    suffix = uuid4().hex
    project_ids = [f"issue798-{suffix}-{name}" for name in ("a", "b", "c")]
    run_ids = [f"issue798-run-{suffix}-{name}" for name in ("a", "b", "c")]
    owners = [f"issue798-owner-{suffix}-{name}" for name in ("a", "b", "c")]
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    try:
        with manager.session() as session:
            policies = [
                {"is_executor": True, "shared_capacity_resource": "r1", "shared_capacity_limit": 1},
                {"is_executor": True, "shared_capacity_resource": "r1", "shared_capacity_limit": 1},
                {"is_executor": True, "shared_capacity_resource": "r2", "shared_capacity_limit": 1},
            ]
            for project_id, run_id, policy in zip(project_ids, run_ids, policies):
                session.add(ProjectModel(
                    id=project_id, display_name=project_id, repository="issue798-test",
                    execution_policy=policy,
                ))
                session.add(OrchestrationRunModel(
                    id=run_id, project_id=project_id, change_name=run_id,
                    base_sha="0" * 40, current_stage="ADMITTED", resumable_stage="ADMITTED",
                    current_generation=1, is_active=True,
                ))

        with manager.session() as session_a:
            first = DurableSequentialDispatcher(session_a).take(
                run_id=run_ids[0], stage="ADMITTED", generation=1, candidate_sha=None, owner_instance_id=owners[0]
            )
            assert first.status == "DISPATCH"
            session_a.commit()

        with manager.session() as session_b:
            dispatcher = DurableSequentialDispatcher(session_b)
            blocked = dispatcher.take(
                run_id=run_ids[1], stage="ADMITTED", generation=1, candidate_sha=None, owner_instance_id=owners[1]
            )
            independent = dispatcher.take(
                run_id=run_ids[2], stage="ADMITTED", generation=1, candidate_sha=None, owner_instance_id=owners[2]
            )
            assert blocked.status == "WAIT"
            assert blocked.reason == "shared_resource_capacity"
            assert independent.status == "DISPATCH"
            dispatcher.release(independent.lease)
            session_b.commit()

        with manager.session() as session_a:
            dispatcher = DurableSequentialDispatcher(session_a)
            dispatcher.complete(first.lease, status="COMPLETED", evidence={"controlled": True})
            dispatcher.release(first.lease)
            session_a.commit()

        with manager.session() as session_b:
            dispatcher = DurableSequentialDispatcher(session_b)
            resumed = dispatcher.take(
                run_id=run_ids[1], stage="ADMITTED", generation=1, candidate_sha=None, owner_instance_id=owners[1]
            )
            assert resumed.status == "DISPATCH"
            dispatcher.release(resumed.lease)
            session_b.commit()
            events = session_b.scalars(
                select(OrchestrationStageEventModel).where(OrchestrationStageEventModel.run_id.in_(run_ids))
            ).all()
            assert any(
                event.event_type == "DISPATCH_WAITING"
                and event.evidence_references.get("reason") == "shared_resource_capacity"
                for event in events
            )
    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(OrchestrationStageEventModel.run_id.in_(run_ids)))
            session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.id.in_(run_ids)))
            session.execute(delete(ProjectModel).where(ProjectModel.id.in_(project_ids)))


@pytest.mark.skipif(
    not os.environ.get("MINIME_TEST_DATABASE_URL"),
    reason="MINIME_TEST_DATABASE_URL is required for the private PostgreSQL proof",
)
def test_postgres_sequential_fallback_is_single_claim_and_reversible():
    from minime.db.models import OrchestrationRunModel, OrchestrationStageEventModel, ProjectModel
    from minime.db.session import DatabaseSessionManager
    from minime.services.durable_sequential_dispatch import DurableSequentialDispatcher

    suffix = uuid4().hex
    project_ids = [f"issue798-fallback-{suffix}-{name}" for name in ("a", "b")]
    run_ids = [f"issue798-fallback-run-{suffix}-{name}" for name in ("a", "b")]
    owners = [f"issue798-fallback-owner-{suffix}-{name}" for name in ("a", "b")]
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    try:
        with manager.session() as session:
            for project_id, run_id in zip(project_ids, run_ids):
                session.add(ProjectModel(
                    id=project_id,
                    display_name=project_id,
                    repository="issue798-test",
                    execution_policy={"is_executor": True, "sequential_fallback_enabled": True},
                ))
                session.add(OrchestrationRunModel(
                    id=run_id,
                    project_id=project_id,
                    change_name=run_id,
                    base_sha="0" * 40,
                    current_stage="ADMITTED",
                    resumable_stage="ADMITTED",
                    current_generation=1,
                    is_active=True,
                ))

        with manager.session() as session_a:
            first = DurableSequentialDispatcher(session_a).take(
                run_id=run_ids[0], stage="ADMITTED", generation=1,
                candidate_sha=None, owner_instance_id=owners[0],
            )
            assert first.status == "DISPATCH"
            session_a.commit()

        with manager.session() as session_b:
            blocked = DurableSequentialDispatcher(session_b).take(
                run_id=run_ids[1], stage="ADMITTED", generation=1,
                candidate_sha=None, owner_instance_id=owners[1],
            )
            assert blocked.status == "WAIT"
            assert blocked.reason == "sequential_fallback_capacity"
            session_b.commit()

        with manager.session() as session_a:
            dispatcher = DurableSequentialDispatcher(session_a)
            dispatcher.complete(first.lease, status="COMPLETED", evidence={"controlled": True})
            dispatcher.release(first.lease)
            session_a.commit()

        with manager.session() as session_b:
            resumed = DurableSequentialDispatcher(session_b).take(
                run_id=run_ids[1], stage="ADMITTED", generation=1,
                candidate_sha=None, owner_instance_id=owners[1],
            )
            assert resumed.status == "DISPATCH"
            DurableSequentialDispatcher(session_b).release(resumed.lease)
            session_b.commit()
            events = session_b.scalars(
                select(OrchestrationStageEventModel).where(
                    OrchestrationStageEventModel.run_id.in_(run_ids)
                )
            ).all()
            assert any(
                event.event_type == "DISPATCH_WAITING"
                and event.evidence_references.get("reason") == "sequential_fallback_capacity"
                for event in events
            )
    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(OrchestrationStageEventModel.run_id.in_(run_ids)))
            session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.id.in_(run_ids)))
            session.execute(delete(ProjectModel).where(ProjectModel.id.in_(project_ids)))


@pytest.mark.skipif(
    not os.environ.get("MINIME_TEST_DATABASE_URL"),
    reason="MINIME_TEST_DATABASE_URL is required for the private PostgreSQL proof",
)
def test_postgres_observes_undefined_same_resource_conflicting_capacity():
    from minime.db.models import OrchestrationRunModel, OrchestrationStageEventModel, ProjectModel
    from minime.db.session import DatabaseSessionManager
    from minime.services.durable_sequential_dispatch import DurableSequentialDispatcher

    suffix = uuid4().hex
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    all_project_ids: list[str] = []
    all_run_ids: list[str] = []
    observations: list[str] = []
    try:
        for order in (("a", "b"), ("b", "a")):
            project_ids = [f"issue798-conflict-{suffix}-{order[0]}-{name}" for name in ("a", "b", "c", "d")]
            run_ids = [f"issue798-conflict-run-{suffix}-{order[0]}-{name}" for name in ("a", "b", "c", "d")]
            all_project_ids.extend(project_ids)
            all_run_ids.extend(run_ids)
            policies = [
                {"is_executor": True, "shared_capacity_resource": "r1", "shared_capacity_limit": 1},
                {"is_executor": True, "shared_capacity_resource": "r1", "shared_capacity_limit": 2},
                {"is_executor": True, "shared_capacity_resource": "r2", "shared_capacity_limit": 1},
                {"is_executor": True},
            ]
            with manager.session() as session:
                for project_id, run_id, policy in zip(project_ids, run_ids, policies):
                    session.add(ProjectModel(
                        id=project_id, display_name=project_id, repository="issue798-test",
                        execution_policy=policy,
                    ))
                    session.add(OrchestrationRunModel(
                        id=run_id, project_id=project_id, change_name=run_id,
                        base_sha="0" * 40, current_stage="ADMITTED", resumable_stage="ADMITTED",
                        current_generation=1, is_active=True,
                    ))

            decisions = {}
            first_index = ("a", "b", "c", "d").index(order[0])
            with manager.session() as session:
                first = DurableSequentialDispatcher(session).take(
                    run_id=run_ids[first_index], stage="ADMITTED", generation=1,
                    candidate_sha=None, owner_instance_id=f"issue798-conflict-owner-{suffix}-{order[0]}-{order[0]}",
                )
                assert first.status == "DISPATCH"
                decisions[order[0]] = first
                session.commit()

            second_index = ("a", "b", "c", "d").index(order[1])
            with manager.session() as session:
                second = DurableSequentialDispatcher(session).take(
                    run_id=run_ids[second_index], stage="ADMITTED", generation=1,
                    candidate_sha=None, owner_instance_id=f"issue798-conflict-owner-{suffix}-{order[0]}-{order[1]}",
                )
                assert second.status == "DISPATCH"
                decisions[order[1]] = second
                DurableSequentialDispatcher(session).release(second.lease)
                session.commit()

            for index in ("c", "d"):
                project_index = ("a", "b", "c", "d").index(index)
                with manager.session() as session:
                    decision = DurableSequentialDispatcher(session).take(
                        run_id=run_ids[project_index], stage="ADMITTED", generation=1,
                        candidate_sha=None, owner_instance_id=f"issue798-conflict-owner-{suffix}-{order[0]}-{index}",
                    )
                    decisions[index] = decision
                    assert decision.status == "DISPATCH"
                    DurableSequentialDispatcher(session).release(decision.lease)
                    session.commit()

            with manager.session() as session:
                DurableSequentialDispatcher(session).release(first.lease)
                session.commit()
            observations.append(
                f"order={order[0]}->{order[1]} "
                f"active={order[0].upper()} A={decisions['a'].status} B={decisions['b'].status} "
                f"C={decisions['c'].status} D={decisions['d'].status}"
            )

        with manager.session() as session:
            events = session.scalars(
                select(OrchestrationStageEventModel).where(
                    OrchestrationStageEventModel.run_id.in_(all_run_ids)
                )
            ).all()
            diagnostics = sorted({
                event.evidence_references.get("reason")
                for event in events
                if event.evidence_references.get("reason")
            })
            print(f"ISSUE798_RESOURCE_CONFLICT {'; '.join(observations)} diagnostics={diagnostics}")
            assert "shared_resource_capacity" not in diagnostics
    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(OrchestrationStageEventModel.run_id.in_(all_run_ids)))
            session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.id.in_(all_run_ids)))
            session.execute(delete(ProjectModel).where(ProjectModel.id.in_(all_project_ids)))


@pytest.mark.skipif(
    not os.environ.get("MINIME_TEST_DATABASE_URL"),
    reason="MINIME_TEST_DATABASE_URL is required for the private PostgreSQL proof",
)
def test_postgres_rejects_conflicting_capacity_writes_and_serializes_concurrency():
    from minime.db.models import ProjectModel
    from minime.db.repository import PostgresPersistenceUnitOfWork
    from minime.db.session import DatabaseSessionManager
    from minime.domain.models import ProjectConfigurationPatch, ProjectExecutionPolicy
    from minime.services.project_service import ProjectService

    suffix = uuid4().hex
    project_ids = [f"issue798-write-{suffix}-{name}" for name in ("a", "b", "c", "d")]
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    try:
        with manager.session() as session:
            for project_id in project_ids:
                session.add(ProjectModel(
                    id=project_id,
                    display_name=project_id,
                    repository=f"issue798-{project_id}",
                    execution_policy={"is_executor": True},
                ))

        def save_capacity(project_id: str, capacity: int) -> str:
            local_manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
            with local_manager.session() as session:
                patch = ProjectConfigurationPatch(
                    execution_policy=ProjectExecutionPolicy(
                        is_executor=True,
                        shared_capacity_resource="r-write",
                        shared_capacity_limit=capacity,
                    )
                )
                ProjectService(PostgresPersistenceUnitOfWork(session)).update_configuration(project_id, patch)
            return project_id

        for first, second in (("a", "b"), ("b", "a")):
            first_id = project_ids[("a", "b", "c", "d").index(first)]
            second_id = project_ids[("a", "b", "c", "d").index(second)]
            save_capacity(first_id, 1)
            with pytest.raises(ValueError, match="Shared capacity conflict.*r-write"):
                save_capacity(second_id, 2)
            with manager.session() as session:
                stored = session.get(ProjectModel, second_id)
                assert stored.execution_policy == {"is_executor": True}
            with manager.session() as session:
                session.query(ProjectModel).filter(ProjectModel.id == first_id).update(
                    {ProjectModel.execution_policy: {"is_executor": True}}
                )
                session.commit()

        concurrent_ids = project_ids[2:]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(
                lambda args: _capture_capacity_write(save_capacity, *args),
                ((concurrent_ids[0], 3), (concurrent_ids[1], 4)),
            ))
        assert sorted(result[0] for result in results if result[0] is not None) in ([concurrent_ids[0]], [concurrent_ids[1]])
        assert sum(result[1] is not None for result in results) == 1
        with manager.session() as session:
            saved = [session.get(ProjectModel, project_id) for project_id in concurrent_ids]
            capacities = sorted(
                policy.get("shared_capacity_limit")
                for project in saved
                for policy in [project.execution_policy]
                if policy.get("shared_capacity_resource") == "r-write"
            )
            assert capacities in ([3], [4])
    finally:
        with manager.session() as session:
            session.execute(delete(ProjectModel).where(ProjectModel.id.in_(project_ids)))


def _capture_capacity_write(save_capacity, project_id, capacity):
    try:
        return save_capacity(project_id, capacity), None
    except ValueError as exc:
        return None, str(exc)
