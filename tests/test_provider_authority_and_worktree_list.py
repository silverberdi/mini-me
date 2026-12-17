"""Focused tests for #712: single execution provider authority and Postgres worktree list_by_run."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from minime.db.models import Base
from minime.db.repository import PostgresPersistenceUnitOfWork
from minime.domain.enums import (
    OrchestrationStage,
    ProjectStatus,
    ProviderHealthStatus,
    WorktreeCreationState,
)
from minime.domain.models import (
    OrchestrationRun,
    OrchestrationWorktreeOwnership,
    Project,
    ProjectAgentProfile,
    ProjectConfigurationPatch,
    ProviderHealth,
)
from minime.services.capacity_lifecycle_service import CapacityLifecycleService
from minime.services.project_service import ProjectService


def _sqlite_uow() -> PostgresPersistenceUnitOfWork:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    return PostgresPersistenceUnitOfWork(SessionLocal())


def test_capacity_uses_agent_profiles_execution_even_when_legacy_implementer_differs() -> None:
    uow = _sqlite_uow()
    project = Project(
        project_id="multiplo",
        display_name="Múltiplo",
        repository="Pilopia/multiplo",
        implementer="codex",  # stale legacy column
        reviewer="deepseek",
        agent_profiles={
            "thinking": {"agent_id": "antigravity", "model_id": "gemini-4-hydrogen-medium", "provider_id": "antigravity", "effort": "medium"},
            "execution": {"agent_id": "antigravity", "model_id": "gemini-4-hydrogen-medium", "provider_id": "antigravity", "effort": "medium"},
            "independent_review": {"agent_id": "opencode", "model_id": "deepseek/deepseek-flash", "provider_id": "deepseek", "effort": "medium"},
            "fallback": {"agent_id": "opencode", "model_id": "openrouter/deepseek/deepseek-v4-flash", "provider_id": "openrouter", "effort": "low"},
        },
        status=ProjectStatus.ACTIVE,
    )
    uow.projects.save(project)
    run = OrchestrationRun(
        run_id="run-157",
        project_id="multiplo",
        request_number=157,
        change_name="req-157",
        base_sha="a" * 40,
        current_stage=OrchestrationStage.IMPLEMENTING,
        is_active=True,
    )
    uow.orchestration_runs.save(run)
    uow.provider_health.save(
        ProviderHealth(provider="antigravity", model="gemini-4-hydrogen-medium", status=ProviderHealthStatus.AVAILABLE)
    )
    uow.provider_health.save(
        ProviderHealth(provider="deepseek", model="deepseek-flash", status=ProviderHealthStatus.AVAILABLE)
    )
    uow.commit()

    cls = CapacityLifecycleService(uow)
    assert cls.can_execute_inflight_apply("multiplo", "run-157", "antigravity") is True
    assert cls.can_execute_inflight_apply("multiplo", "run-157", "codex") is False


def test_project_service_syncs_implementer_and_reviewer_on_profile_update() -> None:
    uow = _sqlite_uow()
    project = Project(
        project_id="multiplo",
        display_name="Múltiplo",
        repository="Pilopia/multiplo",
        implementer="codex",
        reviewer="antigravity",
        status=ProjectStatus.ACTIVE,
    )
    uow.projects.save(project)
    uow.commit()

    svc = ProjectService(uow)
    patch = ProjectConfigurationPatch(
        agent_profiles={
            "thinking": ProjectAgentProfile(agent_id="antigravity", model_id="gemini-4-hydrogen-medium", provider_id="antigravity", effort="medium"),
            "execution": ProjectAgentProfile(agent_id="antigravity", model_id="gemini-4-hydrogen-medium", provider_id="antigravity", effort="medium"),
            "independent_review": ProjectAgentProfile(agent_id="opencode", model_id="deepseek/deepseek-flash", provider_id="deepseek", effort="medium"),
            "fallback": ProjectAgentProfile(agent_id="opencode", model_id="openrouter/deepseek/deepseek-v4-flash", provider_id="openrouter", effort="low"),
        }
    )
    updated = svc.update_configuration("multiplo", patch)
    assert updated.implementer == "antigravity"
    assert updated.reviewer == "deepseek"


def test_postgres_worktree_ownership_repository_list_by_run() -> None:
    uow = _sqlite_uow()
    wt1 = OrchestrationWorktreeOwnership(
        worktree_id="wt-1",
        project_id="multiplo",
        job_id="run-157",
        run_id="run-157",
        change_name="req-157",
        canonical_worktree_path="/tmp/wt-157",
        source_repository_identity="Pilopia/multiplo",
        source_base_sha="a" * 40,
        branch="request-157",
        creation_state=WorktreeCreationState.CREATED,
    )
    wt2 = OrchestrationWorktreeOwnership(
        worktree_id="wt-2",
        project_id="multiplo",
        job_id="run-158",
        run_id="run-158",
        change_name="req-158",
        canonical_worktree_path="/tmp/wt-158",
        source_repository_identity="Pilopia/multiplo",
        source_base_sha="b" * 40,
        branch="request-158",
        creation_state=WorktreeCreationState.CREATED,
    )
    uow.orchestration_worktree_ownerships.save(wt1)
    uow.orchestration_worktree_ownerships.save(wt2)
    uow.commit()

    found = uow.orchestration_worktree_ownerships.list_by_run("run-157")
    assert len(found) == 1
    assert found[0].worktree_id == "wt-1"
    assert found[0].canonical_worktree_path == "/tmp/wt-157"
