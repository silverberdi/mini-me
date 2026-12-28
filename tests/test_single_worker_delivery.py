"""Focused tests for the canonical scheduler/API worker boundary."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from minime.services import orchestration_worker


class _Lease:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class _Registry:
    def acquire(self, _project, _responsibility):
        return _Lease()


class _Session:
    def __init__(self):
        self.commits = 0
        self.rollbacks = 0
        self.closed = False

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


class _Uow:
    def __init__(self, session):
        self.session = session
        self.projects = SimpleNamespace(
            get_by_id=lambda _project_id: SimpleNamespace(agent_profiles={"execution": {}})
        )
        self.project_managed_repository_bindings = SimpleNamespace(
            get_by_project_id=lambda _project_id: SimpleNamespace(
                managed_repository_root="/private/worktree"
            )
        )


class _Runner:
    @classmethod
    def for_project_profiles(cls, _profiles, *, capacity_service):
        assert capacity_service is not None
        return cls()

    def provider_for_role(self, role):
        return {"thinker": "controlled", "implementer": "controlled", "reviewer": "controlled"}[role]


class _Coordinator:
    seen: dict[str, object] = {}

    def __init__(self, **kwargs):
        self.seen.update(kwargs)

    async def execute_project_request(self, project_id, **kwargs):
        self.seen["project_id"] = project_id
        self.seen["request"] = kwargs
        return SimpleNamespace(status="ADVANCED", run_id="run-830", current_stage="EXPLORING")


@pytest.mark.asyncio
async def test_worker_opens_one_session_and_reuses_durable_run(monkeypatch):
    session = _Session()
    monkeypatch.setattr(orchestration_worker, "PostgresPersistenceUnitOfWork", _Uow)
    monkeypatch.setattr(orchestration_worker, "CliAgentRunner", _Runner)
    monkeypatch.setattr(orchestration_worker, "NativeOrchestrationCoordinator", _Coordinator)
    monkeypatch.setattr(orchestration_worker, "CapacityLifecycleService", lambda uow: uow)

    result = await orchestration_worker.execute_orchestration_worker(
        project_id="project-830",
        request=SimpleNamespace(operator_clarification=None),
        session_factory=lambda: session,
        adapter_registry=_Registry(),
        target_run_id="run-830",
    )

    assert result.run_id == "run-830"
    assert session.commits == 1
    assert session.rollbacks == 0
    assert session.closed is True
    assert _Coordinator.seen["request"]["target_run_id"] == "run-830"
    assert _Coordinator.seen["request"]["implementer_provider"] == "controlled"


def test_scheduler_does_not_construct_a_second_coordinator_path():
    from inspect import getsource

    from minime.cli import main as cli_main

    source = getsource(cli_main.scheduler_run_cmd)
    assert "execute_orchestration_worker(" in source
    assert "NativeOrchestrationCoordinator(" not in source
