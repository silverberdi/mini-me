from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from minime.api import app as app_module
from minime.domain.enums import OrchestrationStage
from minime.domain.models import (
    OrchestrationRun,
    OrchestrationStageEvent,
    Project,
    ProjectManagedRepositoryBinding,
)
from tests.conftest import InMemoryPersistenceUnitOfWork


class _FakeCoordinator:
    def __init__(self, results):
        self._results = list(results)

    async def execute_project_request(self, *args, **kwargs):
        return self._results.pop(0)


class _DummySession:
    def __init__(self, uow: InMemoryPersistenceUnitOfWork):
        self._uow = uow

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


def _seed_project(uow: InMemoryPersistenceUnitOfWork, project_id: str = "picas-fijas") -> None:
    uow.projects.save(
        Project(
            project_id=project_id,
            display_name="Picas y Fijas",
            repository="silverberdi/picas-fijas",
        )
    )
    uow.project_managed_repository_bindings.save(
        ProjectManagedRepositoryBinding(
            project_id=project_id,
            managed_repository_root="/tmp/picas-fijas",
            worktree_parent_dir="/tmp/picas-fijas-wt",
            canonical_repository_identity="github.com/silverberdi/picas-fijas",
        )
    )


def _setup_worker_env(monkeypatch, uow: InMemoryPersistenceUnitOfWork, results):
    _seed_project(uow)
    coordinator = _FakeCoordinator(results)

    monkeypatch.setattr(app_module, "db_manager", SimpleNamespace(sessionmaker=lambda: _DummySession(uow)))
    monkeypatch.setattr(app_module, "PostgresPersistenceUnitOfWork", lambda _session: uow)
    monkeypatch.setattr(
        app_module.github_adapter_registry,
        "acquire",
        lambda *_args, **_kwargs: nullcontext(object()),
    )

    import minime.services.agent_runner as agent_runner_mod
    import minime.services.orchestration_coordinator as coord_mod
    import minime.services.worktree_manager as wt_mod

    class _DummyRunner:
        def provider_for_role(self, _role: str) -> str:
            return "codex"

    monkeypatch.setattr(coord_mod, "NativeOrchestrationCoordinator", lambda **_kwargs: coordinator)
    monkeypatch.setattr(agent_runner_mod.CliAgentRunner, "for_project_profiles", staticmethod(lambda *_a, **_kw: _DummyRunner()))
    monkeypatch.setattr(wt_mod, "WorktreeManager", lambda **_kwargs: object())


@pytest.mark.asyncio
async def test_sweeps_without_persisted_run_emit_no_stage_transition_push(monkeypatch):
    uow = InMemoryPersistenceUnitOfWork()
    uow.push_subscriptions.save(
        operator_id="op-1",
        endpoint="https://push.example.com/sub-1",
        p256dh="p256dh",
        auth="auth",
        categories={"stage_transitions": True},
    )
    sweeps = [
        SimpleNamespace(
            status="IDLE",
            run_id=None,
            current_stage=OrchestrationStage.ADMITTED,
            message="No eligible open requests found in remote repository.",
            human_payload=None,
        ),
        SimpleNamespace(
            status="PAUSED",
            run_id=None,
            current_stage=OrchestrationStage.ADMITTED,
            message="Project paused.",
            human_payload=None,
        ),
        SimpleNamespace(
            status="PAUSED",
            run_id="missing-run-id",
            current_stage=OrchestrationStage.ADMITTED,
            message="Missing run.",
            human_payload=None,
        ),
    ]
    _setup_worker_env(monkeypatch, uow, sweeps)

    sent_pushes = []
    monkeypatch.setattr(
        app_module.web_push_service,
        "send_to_subscription",
        lambda **kwargs: sent_pushes.append(kwargs) or True,
    )

    for _ in sweeps:
        await app_module._execute_request_in_fresh_session(
            "picas-fijas",
            app_module.ProjectRequestRunPayload(),
        )

    assert sent_pushes == []


@pytest.mark.asyncio
async def test_persisted_admission_deduplicates_across_sweeps_and_restart_and_uses_admision_label(monkeypatch):
    uow = InMemoryPersistenceUnitOfWork()
    uow.push_subscriptions.save(
        operator_id="op-1",
        endpoint="https://push.example.com/sub-1",
        p256dh="p256dh",
        auth="auth",
        categories={"stage_transitions": True},
    )
    run = OrchestrationRun(
        project_id="picas-fijas",
        run_id="run-admitted-1",
        change_name="issue-1-change",
        base_sha="main",
        current_stage=OrchestrationStage.ADMITTED,
    )
    uow.orchestration_runs.save(run)

    # First delivery + repeated delivery + simulated restart (new UoW sharing persisted run state) + new stage
    results_before_restart = [
        SimpleNamespace(
            status="PAUSED",
            run_id="run-admitted-1",
            current_stage=OrchestrationStage.ADMITTED,
            message="Admitted",
            human_payload=None,
        ),
        SimpleNamespace(
            status="PAUSED",
            run_id="run-admitted-1",
            current_stage=OrchestrationStage.ADMITTED,
            message="Admitted again with slightly different note",
            human_payload=None,
        ),
    ]
    _setup_worker_env(monkeypatch, uow, results_before_restart)

    sent_pushes = []
    monkeypatch.setattr(
        app_module.web_push_service,
        "send_to_subscription",
        lambda **kwargs: sent_pushes.append(kwargs) or True,
    )

    await app_module._execute_request_in_fresh_session(
        "picas-fijas",
        app_module.ProjectRequestRunPayload(),
    )
    await app_module._execute_request_in_fresh_session(
        "picas-fijas",
        app_module.ProjectRequestRunPayload(),
    )

    # Simulated restart: fresh UoW instance seeded with persisted run & subscription
    restarted_uow = InMemoryPersistenceUnitOfWork()
    restarted_uow.push_subscriptions.save(
        operator_id="op-1",
        endpoint="https://push.example.com/sub-1",
        p256dh="p256dh",
        auth="auth",
        categories={"stage_transitions": True},
    )
    restarted_uow.orchestration_runs.save(uow.orchestration_runs.get_by_id("run-admitted-1"))
    _setup_worker_env(
        monkeypatch,
        restarted_uow,
        [
            SimpleNamespace(
                status="PAUSED",
                run_id="run-admitted-1",
                current_stage=OrchestrationStage.ADMITTED,
                message="Redelivered after restart",
                human_payload=None,
            ),
        ],
    )
    await app_module._execute_request_in_fresh_session(
        "picas-fijas",
        app_module.ProjectRequestRunPayload(),
    )

    assert len(sent_pushes) == 1
    assert sent_pushes[0]["title"] == "Avance de Etapa — mini me"
    assert sent_pushes[0]["body"] == "[picas-fijas] Etapa actual: Admisión"
    assert "OrchestrationStage.ADMITTED" not in sent_pushes[0]["body"]

    # Advance to a genuinely new stage -> generates its own stage_transitions push
    persisted_run = restarted_uow.orchestration_runs.get_by_id("run-admitted-1")
    persisted_run.current_stage = OrchestrationStage.EXPLORING
    restarted_uow.orchestration_runs.save(persisted_run)
    restarted_uow.orchestration_stage_events.save(
        OrchestrationStageEvent(
            run_id="run-admitted-1",
            from_stage=OrchestrationStage.ADMITTED,
            to_stage=OrchestrationStage.EXPLORING,
            event_type="STAGE_TRANSITION",
            transition_key="tx-exploring-1",
        )
    )
    _setup_worker_env(
        monkeypatch,
        restarted_uow,
        [
            SimpleNamespace(
                status="PAUSED",
                run_id="run-admitted-1",
                current_stage=OrchestrationStage.EXPLORING,
                message="Entered exploring",
                human_payload=None,
            ),
        ],
    )
    await app_module._execute_request_in_fresh_session(
        "picas-fijas",
        app_module.ProjectRequestRunPayload(),
    )

    assert len(sent_pushes) == 2
    assert sent_pushes[1]["body"] == "[picas-fijas] Etapa actual: Explore"


@pytest.mark.asyncio
async def test_human_required_and_terminal_outcomes_preserve_existing_notifications(monkeypatch):
    uow = InMemoryPersistenceUnitOfWork()
    uow.push_subscriptions.save(
        operator_id="op-1",
        endpoint="https://push.example.com/sub-1",
        p256dh="p256dh",
        auth="auth",
        categories={
            "stage_transitions": True,
            "human_required": True,
            "terminal_outcomes": True,
        },
    )
    uow.orchestration_runs.save(
        OrchestrationRun(
            project_id="picas-fijas",
            run_id="run-other-cats",
            change_name="issue-2-change",
            base_sha="main",
            current_stage=OrchestrationStage.PROPOSING,
        )
    )
    results = [
        SimpleNamespace(
            status="PAUSED",
            run_id="run-other-cats",
            current_stage=OrchestrationStage.PROPOSING,
            message="Needs clarification",
            human_payload={"prompt": "¿Confirmar alcance?"},
        ),
        SimpleNamespace(
            status="COMPLETED",
            run_id="run-other-cats",
            current_stage=OrchestrationStage.DOC_CLOSING,
            message="Done",
            human_payload=None,
        ),
    ]
    _setup_worker_env(monkeypatch, uow, results)

    sent_pushes = []
    monkeypatch.setattr(
        app_module.web_push_service,
        "send_to_subscription",
        lambda **kwargs: sent_pushes.append(kwargs) or True,
    )

    with patch.object(app_module.event_broker, "publish", return_value=None):
        await app_module._execute_request_in_fresh_session(
            "picas-fijas",
            app_module.ProjectRequestRunPayload(),
        )
        await app_module._execute_request_in_fresh_session(
            "picas-fijas",
            app_module.ProjectRequestRunPayload(),
        )

    assert [p["category"] for p in sent_pushes] == ["human_required", "terminal_outcomes"]
    assert sent_pushes[0]["title"] == "Atención Requerida — mini me"
    assert sent_pushes[1]["title"] == "Ejecución COMPLETED — mini me"
