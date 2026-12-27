"""Persisted-PostgreSQL → real API projection → operator response acceptance path."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from minime.api import app as app_module
from minime.api.app import app, get_current_operator, get_uow
from minime.cli import main as cli_main
from minime.db.repository import PostgresPersistenceUnitOfWork, PostgresProjectRepository
from minime.db.models import OrchestrationStageEventModel
from minime.domain.enums import (
    ExternalOutcome,
    HumanGate,
    OrchestrationStage,
    OrchestrationStopOutcome,
)
from minime.domain.models import (
    AuthorizedOperator,
    ExternalActionResult,
    OperatorActionRecord,
    OrchestrationRun,
    Project,
    ProjectManagedRepositoryBinding,
)
from minime.services.durable_sequential_dispatch import DispatchLease, DurableSequentialDispatcher
from minime.services.orchestration_coordinator import (
    ApplyOutcome,
    ComplexityAssessment,
    NativeOrchestrationCoordinator,
)
from minime.services.worktree_manager import WorktreeInfo

DATABASE_URL = os.environ.get("MINIME_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="MINIME_TEST_DATABASE_URL must point to a disposable migrated PostgreSQL database",
)


def _project_connections(repository: str) -> dict[str, dict[str, str]]:
    return {
        responsibility: {
            "provider_id": "github",
            "auth_mode": "environment_app",
            "repository_url": repository,
        }
        for responsibility in ("tickets", "git_pr")
    }


def test_persisted_current_gate_reaches_operator_response_api(monkeypatch, tmp_path):
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    project_id = str(uuid4())
    run_id = str(uuid4())
    run_uow = None
    try:
        with engine.connect() as connection:
            database_name = connection.execute(text("select current_database()")).scalar_one()
            assert "test" in database_name.lower(), "Refusing to write outside a test database"

        session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        session = session_factory()
        run_uow = PostgresPersistenceUnitOfWork(session)
        project = Project(
            project_id=project_id,
            display_name="Human gate persisted integration",
            repository="org/human-gate-persisted-test",
            execution_policy={"max_review_rounds": 1},
        )
        binding = ProjectManagedRepositoryBinding(
            project_id=project_id,
            canonical_repository_identity="github.com/org/human-gate-persisted-test",
            managed_repository_root=str(tmp_path / "managed-repo"),
            worktree_parent_dir=str(tmp_path / "worktrees"),
        )
        run = OrchestrationRun(
            run_id=run_id,
            project_id=project_id,
            change_name="issue-300-proposal-review-gate",
            base_sha="base-sha",
            current_stage=OrchestrationStage.PROPOSAL_REVIEW,
            resumable_stage=OrchestrationStage.PROPOSAL_REVIEW,
            is_active=True,
        )
        run_uow.projects.save(project)
        run_uow.project_managed_repository_bindings.save(binding)
        run_uow.orchestration_runs.save(run)
        run_uow.commit()

        coordinator = NativeOrchestrationCoordinator(
            uow_factory=lambda: run_uow,
            github_adapter=MagicMock(),
            worktree_manager=MagicMock(),
            agent_runner=MagicMock(),
        )
        escalation = asyncio.run(
            coordinator._route_proposal_changes_required(
                uow=run_uow,
                project_id=project_id,
                run=run,
                result={
                    "status": "changes_required",
                    "summary": "Material gap in data filtering creates a reporting risk.",
                    "findings": [
                        {
                            "severity": "MAJOR",
                            "location": "Design Decision #2",
                            "violated_requirement": "preserve traceability and the ledger as financial authority",
                            "expected_correction": "include verified provider aggregates for unrecognized model entries",
                        }
                    ],
                },
                worktree_path=Path(tmp_path),
                thinker_provider="codex",
                change_name=run.change_name,
            )
        )
        assert escalation.status == "HUMAN_REQUIRED"
        current_payload = escalation.human_payload
        assert current_payload["review_findings"][0]["location"] == "Design Decision #2"

        operator = AuthorizedOperator(email="operator@example.com", name="Operator", roles=["admin"])

        def request_uow():
            with session_factory() as request_session:
                yield PostgresPersistenceUnitOfWork(request_session)

        app.dependency_overrides[get_uow] = request_uow
        app.dependency_overrides[get_current_operator] = lambda: operator
        scheduled: list[tuple[str, object, str, DispatchLease]] = []

        def record_schedule(project_id_arg, body, intent_key, dispatch_lease):
            scheduled.append((project_id_arg, body, intent_key, dispatch_lease))
            return "operation-human-gate-e2e"

        monkeypatch.setattr("minime.api.app._schedule_request_worker", record_schedule)
        try:
            with TestClient(app) as client:
                projected_response = client.get(
                    "/api/v1/orchestration/runs",
                    params={"project_id": project_id, "is_active": "true"},
                )
                projected = next(
                    row for row in projected_response.json() if row["run_id"] == run_id
                )
                response = client.post(
                    f"/api/v1/projects/{project_id}/requests/run",
                    json={"operator_clarification": "Pedir corrección y nueva revisión"},
                )
                duplicate_response = client.post(
                    f"/api/v1/projects/{project_id}/requests/run",
                    json={
                        "operator_clarification": "Pedir corrección y nueva revisión",
                        "idempotency_key": response.json().get("idempotency_key"),
                    },
                )
        finally:
            app.dependency_overrides.clear()

        assert projected_response.status_code == 200
        assert projected["status"] == "HUMAN_REQUIRED"
        assert projected["stop_details"]["human_payload"] == current_payload
        assert projected["stop_details"]["human_payload"]["reviewer_summary"].startswith("Material gap")
        assert projected["stop_details"]["human_payload"]["review_findings"][0]["severity"] == "MAJOR"
        assert response.status_code == 202
        assert response.json()["status"] == "ACCEPTED"
        assert duplicate_response.status_code == 202
        assert duplicate_response.json()["operation_id"] == response.json()["operation_id"]
        assert response.json()["idempotency_key"]
        assert len(scheduled) == 1
        assert scheduled[0][0] == project_id
        assert scheduled[0][1].operator_clarification == "Pedir corrección y nueva revisión"
        assert scheduled[0][1].idempotency_key
        assert scheduled[0][3].run_id == run_id
        accepted_actions = run_uow.operator_actions.list_by_run(run_id)
        assert len(accepted_actions) == 1
        assert accepted_actions[0].action_type.value == "RESOLVE_GATE"
        assert accepted_actions[0].parameters_json["accepted_response"] == "Pedir corrección y nueva revisión"
        still_gated = run_uow.orchestration_runs.get_by_id(run_id)
        assert still_gated.human_gate == HumanGate.NEEDS_HUMAN
        assert still_gated.stop_outcome == OrchestrationStopOutcome.NEEDS_HUMAN
        assert still_gated.current_stage == OrchestrationStage.PROPOSAL_REVIEW
        assert still_gated.stop_details.get("proposal_review", {}).get("status") != "approved"

        accepted_actions[0].status = "COMPLETED"
        accepted_actions[0].result_payload_json = {
            "status": "RUNNING", "run_id": run_id,
            "current_stage": OrchestrationStage.PROPOSAL_REVIEW.value,
            "message": "Gate response was already processed.",
        }
        run_uow.operator_actions.save(accepted_actions[0])
        persisted_run = run_uow.orchestration_runs.get_by_id(run_id)
        persisted_run.stop_details = {}
        persisted_run.human_gate = None
        persisted_run.stop_outcome = None
        run_uow.orchestration_runs.save(persisted_run)
        run_uow.commit()
        app.dependency_overrides[get_uow] = request_uow
        app.dependency_overrides[get_current_operator] = lambda: operator
        with TestClient(app) as client:
            completed_duplicate = client.post(
                f"/api/v1/projects/{project_id}/requests/run",
                json={
                    "operator_clarification": "Pedir corrección y nueva revisión",
                    "idempotency_key": response.json()["idempotency_key"],
                },
            )
        assert completed_duplicate.status_code == 202
        assert completed_duplicate.json()["message"] == "Gate response was already processed."
        assert len(scheduled) == 1
        app.dependency_overrides.clear()

        persisted = run_uow.orchestration_runs.get_by_id(run_id)
        assert "human_payload" not in persisted.stop_details
    finally:
        app.dependency_overrides.clear()
        if run_uow is not None:
            run_uow.session.rollback()
            DurableSequentialDispatcher(run_uow.session).release_run(run_id)
            run_uow.session.execute(
                text("delete from orchestration_runs where id = :run_id"), {"run_id": run_id}
            )
            run_uow.session.execute(
                text("delete from project_managed_repository_bindings where project_id = :project_id"),
                {"project_id": project_id},
            )
            run_uow.session.execute(
                text("delete from projects where id = :project_id"), {"project_id": project_id}
            )
            run_uow.commit()
            run_uow.session.close()
        engine.dispose()


def test_doc_closing_gate_api_acceptance_is_consumed_once_by_scheduler(monkeypatch, tmp_path):
    """Use PostgreSQL for the real API/action and scheduler handoff; no agent is invoked."""
    # The endpoint authorization dependency is replaced below; bypass the global
    # session middleware too, which otherwise requires a signed web session.
    monkeypatch.setenv("MINIME_AUTH_ENABLED", "false")
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    project_id = str(uuid4())
    run_id = str(uuid4())
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    setup_uow = None
    inspection_uow = None
    calls = []
    try:
        with engine.connect() as connection:
            database_name = connection.execute(text("select current_database()")).scalar_one()
            assert "test" in database_name.lower(), "Refusing to write outside a test database"

        setup_uow = PostgresPersistenceUnitOfWork(session_factory())
        setup_uow.projects.save(Project(
            project_id=project_id,
            display_name="DOC_CLOSING API Scheduler handoff",
            repository="org/doc-closing-handoff-test",
            provider_connections=_project_connections("org/doc-closing-handoff-test"),
            execution_policy={"is_executor": True},
        ))
        setup_uow.project_managed_repository_bindings.save(ProjectManagedRepositoryBinding(
            project_id=project_id,
            canonical_repository_identity="github.com/org/doc-closing-handoff-test",
            managed_repository_root=str(tmp_path / "managed-repo"),
            worktree_parent_dir=str(tmp_path / "worktrees"),
        ))
        gate_payload = {
            "gate_id": "doc-closing-test-gate",
            "gate": "doc_closing_sync",
            "stage": OrchestrationStage.DOC_CLOSING.value,
            "run_id": run_id,
            "question": "Resolve the native Sync question.",
            "options": ["Continue with the native Sync workflow"],
        }
        run = OrchestrationRun(
            run_id=run_id,
            project_id=project_id,
            change_name="issue-460-stage-transition-robustness",
            base_sha="base-sha",
            current_stage=OrchestrationStage.DOC_CLOSING,
            resumable_stage=OrchestrationStage.DOC_CLOSING,
            human_gate=HumanGate.NEEDS_HUMAN,
            stop_outcome=OrchestrationStopOutcome.NEEDS_HUMAN,
            is_active=True,
            stop_details={
                "issue_number": 460,
                "issue_title": "Stage transition robustness",
                "request_normalization": {"normalized_body": "Close the current OpenSpec change"},
                "human_payload": gate_payload,
            },
        )
        setup_uow.orchestration_runs.save(run)
        setup_uow.commit()

        operator = AuthorizedOperator(email="operator@example.com", name="Operator", roles=["admin"])

        def request_uow():
            # Match the API's request-scoped transaction lifecycle. In particular,
            # an idempotent replay can return while still holding a row lock.
            with session_factory() as request_session:
                yield PostgresPersistenceUnitOfWork(request_session)

        app.dependency_overrides[get_uow] = request_uow
        app.dependency_overrides[get_current_operator] = lambda: operator
        schedule = MagicMock(side_effect=AssertionError("DOC_CLOSING must not be dispatched by API"))
        monkeypatch.setattr("minime.api.app._schedule_request_worker", schedule)
        try:
            with TestClient(app) as client:
                response = client.post(
                    f"/api/v1/projects/{project_id}/requests/run",
                    json={
                        "operator_clarification": "Continue with the native Sync workflow",
                        "idempotency_key": "issue-460-doc-close-once",
                    },
                )
                duplicate = client.post(
                    f"/api/v1/projects/{project_id}/requests/run",
                    json={
                        "operator_clarification": "Continue with the native Sync workflow",
                        "idempotency_key": "issue-460-doc-close-once",
                    },
                )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 202
        assert response.json()["status"] == "ACCEPTED"
        assert "pendiente del Scheduler" in response.json()["message"]
        assert duplicate.status_code == 202
        assert duplicate.json()["operation_id"] == response.json()["operation_id"]
        schedule.assert_not_called()
        action = setup_uow.operator_actions.get_by_request_id(response.json()["operation_id"])
        assert action.status == "ACCEPTED"
        assert action.precondition_stage == OrchestrationStage.DOC_CLOSING.value

        @contextmanager
        def scheduler_session():
            session = session_factory()
            try:
                yield session
            finally:
                session.close()

        class FakeRunner:
            @classmethod
            def for_project_profiles(cls, *_args, **_kwargs):
                return cls()

            @staticmethod
            def provider_for_role(role):
                return f"test-{role}"

        class FakeCoordinator:
            def __init__(self, **_kwargs):
                pass

            async def execute_project_request(self, _project_id, **kwargs):
                calls.append(kwargs)
                return SimpleNamespace(
                    status="HUMAN_REQUIRED",
                    run_id=run_id,
                    current_stage=OrchestrationStage.DOC_CLOSING,
                    message="The native stage returned a later gate.",
                    human_payload={"question": "Later gate"},
                )

        monkeypatch.setattr(cli_main.db_manager, "session", scheduler_session)
        # Scope only this test's scheduler scan. The shared server test DB can
        # contain other active fixtures; never pause or rewrite their projects.
        monkeypatch.setattr(
            PostgresProjectRepository,
            "list_all",
            lambda repository: [repository.get_by_id(project_id)],
        )

        class FakeGitHubAdapter:
            @staticmethod
            def get_issue(*_args, **_kwargs):
                return ExternalActionResult(
                    outcome=ExternalOutcome.SUCCESS,
                    source_adapter="test",
                    data={"state": "open"},
                )

        monkeypatch.setattr("minime.adapters.github.GitHubAdapter", FakeGitHubAdapter)
        monkeypatch.setattr("minime.services.worktree_manager.WorktreeManager", lambda **_: object())
        monkeypatch.setattr("minime.services.capacity_lifecycle_service.CapacityLifecycleService", lambda _: object())
        monkeypatch.setattr(app_module.github_adapter_registry, "acquire", lambda *_args, **_kwargs: nullcontext(None))
        monkeypatch.setattr("minime.services.agent_runner.CliAgentRunner.for_project_profiles", FakeRunner.for_project_profiles)
        monkeypatch.setattr("minime.services.orchestration_coordinator.NativeOrchestrationCoordinator", FakeCoordinator)

        cli_main.scheduler_run_cmd(poll_interval=0, max_iterations=1)
        cli_main.scheduler_run_cmd(poll_interval=0, max_iterations=1)

        assert len(calls) == 1
        assert calls[0]["target_run_id"] == run_id
        assert calls[0]["operator_action_id"] == action.action_request_id
        assert calls[0]["operator_clarification"] == "Continue with the native Sync workflow"
        inspection_uow = PostgresPersistenceUnitOfWork(session_factory())
        saved_action = inspection_uow.operator_actions.get_by_request_id(action.action_request_id)
        assert saved_action.status == "COMPLETED"
        assert saved_action.result_payload_json["run_id"] == run_id
    finally:
        app.dependency_overrides.clear()
        if inspection_uow is not None:
            inspection_uow.session.close()
        if setup_uow is not None:
            setup_uow.session.rollback()
            DurableSequentialDispatcher(setup_uow.session).release_run(run_id)
            setup_uow.session.execute(
                text("delete from operator_action_records where run_id = :run_id"), {"run_id": run_id}
            )
            setup_uow.session.execute(
                text("delete from orchestration_runs where id = :run_id"), {"run_id": run_id}
            )
            setup_uow.session.execute(
                text("delete from project_managed_repository_bindings where project_id = :project_id"),
                {"project_id": project_id},
            )
            setup_uow.session.execute(text("delete from projects where id = :project_id"), {"project_id": project_id})
            setup_uow.commit()
            setup_uow.session.close()
        engine.dispose()


def test_api_wait_then_reconcile_consumes_manual_response_once(monkeypatch, tmp_path):
    """Exercise the real POST/WAIT path and durable recovery with a controlled executor."""
    from minime.api import app as app_module

    monkeypatch.setenv("MINIME_AUTH_ENABLED", "false")
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    project_id = str(uuid4())
    gate_run_id = str(uuid4())
    blocker_run_id = str(uuid4())
    blocker_lease = None
    action_id = None
    calls = []

    async def controlled_executor(project_id, body, **kwargs):
        calls.append((project_id, body, kwargs))
        result = SimpleNamespace(
            status="RESOLVED",
            run_id=gate_run_id,
            current_stage=OrchestrationStage.EXPLORING,
            message="controlled executor result",
            human_payload=None,
        )
        with session_factory() as session:
            worker_uow = PostgresPersistenceUnitOfWork(session)
            app_module.complete_gate_response(worker_uow, kwargs["intent_key"], result)
            dispatcher = DurableSequentialDispatcher(session)
            dispatcher.complete(kwargs["dispatch_lease"], status="COMPLETED", evidence={"controlled": True})
            dispatcher.release(kwargs["dispatch_lease"])
            session.commit()

    try:
        with session_factory() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(Project(
                project_id=project_id,
                display_name="Issue 753 API WAIT recovery",
                repository="org/issue753-api-wait",
                provider_connections=_project_connections("org/issue753-api-wait"),
            ))
            uow.project_managed_repository_bindings.save(ProjectManagedRepositoryBinding(
                project_id=project_id,
                canonical_repository_identity="github.com/org/issue753-api-wait",
                managed_repository_root=str(tmp_path / "managed-repo"),
                worktree_parent_dir=str(tmp_path / "worktrees"),
            ))
            uow.orchestration_runs.save(OrchestrationRun(
                run_id=blocker_run_id,
                project_id=project_id,
                change_name="blocker",
                base_sha="0" * 40,
                current_stage=OrchestrationStage.EXPLORING,
                resumable_stage=OrchestrationStage.EXPLORING,
                current_generation=1,
                current_candidate_sha="b" * 40,
                is_active=True,
            ))
            uow.commit()
            blocker_lease = DurableSequentialDispatcher(session).take(
                project_id=project_id,
                run_id=blocker_run_id,
                stage=OrchestrationStage.EXPLORING.value,
                generation=1,
                candidate_sha="b" * 40,
                owner_instance_id="issue753-api-blocker",
            ).lease
            assert blocker_lease is not None
            blocker = uow.orchestration_runs.get_by_id(blocker_run_id)
            blocker.is_active = False
            uow.orchestration_runs.save(blocker)
            uow.orchestration_runs.save(OrchestrationRun(
                run_id=gate_run_id,
                project_id=project_id,
                change_name="gate-run",
                base_sha="0" * 40,
                current_stage=OrchestrationStage.EXPLORING,
                resumable_stage=OrchestrationStage.EXPLORING,
                current_generation=1,
                current_candidate_sha="c" * 40,
                human_gate=HumanGate.NEEDS_HUMAN,
                stop_outcome=OrchestrationStopOutcome.NEEDS_HUMAN,
                is_active=True,
                stop_details={"human_payload": {
                    "gate_id": "issue753-gate",
                    "gate": "manual_review",
                    "stage": OrchestrationStage.EXPLORING.value,
                    "run_id": gate_run_id,
                    "question": "Continue?",
                    "options": ["Yes", "No"],
                }},
            ))
            uow.commit()

        operator = AuthorizedOperator(email="operator@example.com", name="Operator", roles=["admin"])

        def request_uow():
            with session_factory() as request_session:
                yield PostgresPersistenceUnitOfWork(request_session)

        app.dependency_overrides[get_uow] = request_uow
        app.dependency_overrides[get_current_operator] = lambda: operator
        monkeypatch.setattr(app_module.db_manager, "_sessionmaker", session_factory)
        monkeypatch.setattr(app_module, "_execute_request_in_fresh_session", controlled_executor)
        try:
            with TestClient(app) as client:
                response = client.post(
                    f"/api/v1/projects/{project_id}/requests/run",
                    json={
                        "target_run_id": gate_run_id,
                        "operator_clarification": "Yes",
                        "idempotency_key": "issue753-api-wait-response",
                    },
                )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 202
        assert response.json()["status"] == "ACCEPTED"
        assert response.json()["operation_id"].startswith("dispatch-wait:")
        with session_factory() as session:
            action_id = PostgresPersistenceUnitOfWork(session).operator_actions.list_by_run(gate_run_id)[0].action_request_id

        with session_factory() as session:
            DurableSequentialDispatcher(session).release(blocker_lease)
            session.commit()

        async def reconcile_and_drain():
            await app_module._reconcile_durable_dispatches()
            await asyncio.sleep(0.05)

        asyncio.run(reconcile_and_drain())
        asyncio.run(reconcile_and_drain())
        assert len(calls) == 1
        assert calls[0][1].operator_clarification == "Yes"
        with session_factory() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            action = uow.operator_actions.get_by_request_id(action_id)
            assert action is not None
            assert action.status == "COMPLETED"
            assert action.result_payload_json["run_id"] == gate_run_id
            events = session.scalars(select(OrchestrationStageEventModel).where(
                OrchestrationStageEventModel.run_id == gate_run_id
            )).all()
            assert [event.event_type for event in events].count("DISPATCH_COMMITTED") == 1
            assert [event.event_type for event in events].count("DISPATCH_COMPLETED") == 1
    finally:
        app.dependency_overrides.clear()
        with session_factory() as session:
            DurableSequentialDispatcher(session).release_run(gate_run_id)
            DurableSequentialDispatcher(session).release_run(blocker_run_id)
            session.execute(text("delete from operator_action_records where project_id = :project_id"), {"project_id": project_id})
            session.execute(text("delete from orchestration_stage_events where run_id in (:gate, :blocker)"), {"gate": gate_run_id, "blocker": blocker_run_id})
            session.execute(text("delete from orchestration_runs where project_id = :project_id"), {"project_id": project_id})
            session.execute(text("delete from project_managed_repository_bindings where project_id = :project_id"), {"project_id": project_id})
            session.execute(text("delete from projects where id = :project_id"), {"project_id": project_id})
            session.commit()
        engine.dispose()


def test_recreated_worker_consumes_persisted_retry_through_real_worker_closure(monkeypatch, tmp_path):
    """Recreate only the worker from persisted state; replace only external execution."""
    from minime.api import app as app_module
    from minime.domain.enums import OperatorActionType
    from minime.services.durable_sequential_dispatch import StageDelivery

    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    project_id = str(uuid4())
    run_id = str(uuid4())
    action_id = f"issue753-recreated-retry-{uuid4()}"
    calls = []

    class FakeRunner:
        @classmethod
        def for_project_profiles(cls, *_args, **_kwargs):
            return cls()

        @staticmethod
        def provider_for_role(role):
            return f"test-{role}"

    class ControlledCoordinator(NativeOrchestrationCoordinator):
        async def execute_project_request(self, project_id_arg, **kwargs):
            calls.append(kwargs)
            uow = self.uow_factory()
            run = uow.orchestration_runs.get_by_id(kwargs["target_run_id"])
            self._run = run
            self._dispatch = StageDelivery(uow.session, run)
            assert self._dispatch.start(self.dispatch_lease)
            result = SimpleNamespace(
                status="RESOLVED", run_id=run_id,
                current_stage=OrchestrationStage.EXPLORING,
                message="controlled external executor result", human_payload=None,
            )
            self._dispatch.finish("COMPLETED")
            self._dispatch.close()
            self._dispatch = None
            return result

    @contextmanager
    def fake_adapter(*_args, **_kwargs):
        yield object()

    try:
        with session_factory() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(Project(
                project_id=project_id, display_name=project_id,
                repository="org/issue753-recreated-worker",
                provider_connections=_project_connections("org/issue753-recreated-worker"),
            ))
            uow.project_managed_repository_bindings.save(ProjectManagedRepositoryBinding(
                project_id=project_id, canonical_repository_identity="github.com/org/issue753-recreated-worker",
                managed_repository_root=str(tmp_path / "managed-repo"),
                worktree_parent_dir=str(tmp_path / "worktrees"),
            ))
            uow.orchestration_runs.save(OrchestrationRun(
                run_id=run_id, project_id=project_id, change_name="recreated-worker",
                base_sha="0" * 40, current_stage=OrchestrationStage.EXPLORING,
                resumable_stage=OrchestrationStage.EXPLORING, current_generation=1,
                current_candidate_sha="c" * 40, is_active=True,
            ))
            uow.operator_actions.save(OperatorActionRecord(
                action_request_id=action_id, project_id=project_id, change_name="recreated-worker",
                run_id=run_id, action_type=OperatorActionType.RETRY, status="ACCEPTED",
                precondition_stage=OrchestrationStage.EXPLORING.value,
                parameters_json={
                    "single_use": True,
                    "stage": "explore",
                    "issue_number": 753,
                    "provider": "test-thinker",
                    "prior_attempt_id": None,
                    "legacy_missing_attempt": True,
                    "prior_context_sha256": None,
                    "prior_workflow_sha256": None,
                },
            ))
            session.flush()
            lease = DurableSequentialDispatcher(session).take(
                project_id=project_id, run_id=run_id,
                stage=OrchestrationStage.EXPLORING.value, generation=1,
                candidate_sha="c" * 40, owner_instance_id="issue753-recreated-consumer",
            ).lease
            assert lease is not None
            session.commit()

        monkeypatch.setattr(app_module.db_manager, "_sessionmaker", session_factory)
        monkeypatch.setattr(app_module.github_adapter_registry, "acquire", fake_adapter)
        monkeypatch.setattr("minime.services.agent_runner.CliAgentRunner.for_project_profiles", FakeRunner.for_project_profiles)
        monkeypatch.setattr("minime.services.worktree_manager.WorktreeManager", lambda **_: object())
        monkeypatch.setattr("minime.services.capacity_lifecycle_service.CapacityLifecycleService", lambda _: object())
        monkeypatch.setattr("minime.services.orchestration_coordinator.NativeOrchestrationCoordinator", ControlledCoordinator)

        asyncio.run(app_module._execute_request_in_fresh_session(
            project_id,
            app_module.ProjectRequestRunPayload(
                target_run_id=run_id,
                explore_recovery_authorization_id=action_id,
            ),
            intent_key=action_id,
            target_run_id=run_id,
            dispatch_lease=lease,
        ))
        assert len(calls) == 1
        with session_factory() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            action = uow.operator_actions.get_by_request_id(action_id)
            assert action.status == "COMPLETED"
            assert action.result_payload_json["run_id"] == run_id
            events = session.scalars(select(OrchestrationStageEventModel).where(
                OrchestrationStageEventModel.run_id == run_id
            )).all()
            assert [event.event_type for event in events].count("DISPATCH_COMMITTED") == 1
            assert [event.event_type for event in events].count("DISPATCH_COMPLETED") == 1
    finally:
        with session_factory() as session:
            DurableSequentialDispatcher(session).release_run(run_id)
            session.execute(text("delete from operator_action_records where action_request_id = :action_id"), {"action_id": action_id})
            session.execute(text("delete from orchestration_stage_events where run_id = :run_id"), {"run_id": run_id})
            session.execute(text("delete from orchestration_runs where id = :run_id"), {"run_id": run_id})
            session.execute(text("delete from project_managed_repository_bindings where project_id = :project_id"), {"project_id": project_id})
            session.execute(text("delete from projects where id = :project_id"), {"project_id": project_id})
            session.commit()
        engine.dispose()


def test_reconciliation_rediscovers_retry_and_delivers_without_injected_lease(monkeypatch, tmp_path):
    """The real recovery loop recreates delivery from PostgreSQL-only state."""
    from minime.api import app as app_module
    from minime.domain.enums import OperatorActionType
    from minime.services.agent_runner import AgentExecutionResult, ResolvedWorkflow

    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    project_id = str(uuid4())
    run_id = str(uuid4())
    action_id = f"issue753-reconcile-retry-{uuid4()}"
    external_calls = []

    class FakeRunner:
        @classmethod
        def for_project_profiles(cls, *_args, **_kwargs):
            return cls()

        @staticmethod
        def provider_for_role(role):
            return f"test-{role}"

        @staticmethod
        def resolve_workflow(**kwargs):
            return ResolvedWorkflow(
                provider=kwargs["provider"], operation=kwargs["operation"],
                workflow_name="controlled-external", workflow_path="controlled",
                workflow_sha256="c" * 64, change_name=kwargs["change_name"],
                dispatch_command="controlled-external",
            )

    @contextmanager
    def fake_adapter(*_args, **_kwargs):
        yield object()

    async def controlled_external_executor(self, *args, **kwargs):
        external_calls.append({"run_id": kwargs.get("run_id"), "stage": "explore"})
        return {
            "status": "READY_TO_PROPOSE",
            "execution": AgentExecutionResult(
                exit_code=0, timed_out=False, stdout=[], stderr=[], duration_ms=1,
                final_response="READY_TO_PROPOSE",
                final_response_status="COMPLETE",
            ),
        }

    async def fake_create_worktree(self, **_kwargs):
        return WorktreeInfo(
            path=Path(__file__).resolve().parents[1],
            branch_name="controlled",
            base_sha="0" * 40,
        )

    async def fake_stage_budget(self, uow, active_run, **_kwargs):
        return active_run, SimpleNamespace(
            budget=None, eligibility=None, provider_base_url=None, durable_reserver=None,
        ), None

    try:
        with session_factory() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(Project(
                project_id=project_id, display_name=project_id,
                repository="org/issue753-reconcile-worker",
                provider_connections=_project_connections("org/issue753-reconcile-worker"),
            ))
            uow.project_managed_repository_bindings.save(ProjectManagedRepositoryBinding(
                project_id=project_id, canonical_repository_identity="github.com/org/issue753-reconcile-worker",
                managed_repository_root=str(tmp_path), worktree_parent_dir=str(tmp_path / "worktrees"),
            ))
            uow.orchestration_runs.save(OrchestrationRun(
                run_id=run_id, project_id=project_id, change_name="reconcile-worker",
                base_sha="0" * 40, current_stage=OrchestrationStage.EXPLORING,
                resumable_stage=OrchestrationStage.EXPLORING, current_generation=1,
                current_candidate_sha="c" * 40, is_active=True,
                stop_details={
                    "issue_number": 753,
                    "issue_title": "Issue 753",
                    "request_normalization": {
                        "normalized": True,
                        "normalized_body": "Feature: durable retry\nScenario: recovered stage\nGiven persisted state\nWhen recovered\nThen complete once",
                    },
                },
            ))
            uow.operator_actions.save(OperatorActionRecord(
                action_request_id=action_id, project_id=project_id,
                change_name="reconcile-worker", run_id=run_id,
                action_type=OperatorActionType.RETRY, status="ACCEPTED",
                precondition_stage=OrchestrationStage.EXPLORING.value,
                parameters_json={
                    "single_use": True,
                    "stage": "explore",
                    "issue_number": 753,
                    "provider": "test-thinker",
                    "prior_attempt_id": None,
                    "legacy_missing_attempt": True,
                    "prior_context_sha256": None,
                    "prior_workflow_sha256": None,
                },
            ))
            session.add(OrchestrationStageEventModel(
                id=str(uuid4()), run_id=run_id,
                from_stage=OrchestrationStage.EXPLORING.value,
                to_stage=OrchestrationStage.EXPLORING.value,
                event_type="DISPATCH_WAITING",
                evidence_references={
                    "stage": OrchestrationStage.EXPLORING.value,
                    "generation": 1, "candidate_sha": "c" * 40,
                    "reason": "lost_notification",
                },
            ))
            session.commit()

        monkeypatch.setattr(app_module.db_manager, "_sessionmaker", session_factory)
        monkeypatch.setattr(app_module.github_adapter_registry, "acquire", fake_adapter)
        monkeypatch.setattr("minime.services.agent_runner.CliAgentRunner.for_project_profiles", FakeRunner.for_project_profiles)
        monkeypatch.setattr("minime.services.agent_runner.CliAgentRunner.resolve_workflow", FakeRunner.resolve_workflow)
        monkeypatch.setattr("minime.services.worktree_manager.WorktreeManager.create_request_worktree", fake_create_worktree)
        monkeypatch.setattr(NativeOrchestrationCoordinator, "_prepare_opencode_stage_budget_context", fake_stage_budget)
        monkeypatch.setattr(NativeOrchestrationCoordinator, "_run_explore", controlled_external_executor)
        with session_factory() as session:
            check_uow = PostgresPersistenceUnitOfWork(session)
            check_run = check_uow.orchestration_runs.get_by_id(run_id)
            check_action = check_uow.operator_actions.get_by_request_id(action_id)
            assert check_run.is_active and check_run.current_stage.value == OrchestrationStage.EXPLORING.value
            assert getattr(check_action.action_type, "value", check_action.action_type) == OperatorActionType.RETRY.value
            assert getattr(check_action.status, "value", check_action.status) == "ACCEPTED"
            assert check_action.precondition_stage == OrchestrationStage.EXPLORING.value

        async def reconcile_and_wait_for_worker():
            await app_module._reconcile_durable_dispatches()
            tasks = tuple(app_module._run_tasks)
            if tasks:
                await asyncio.gather(*tasks)

        asyncio.run(reconcile_and_wait_for_worker())
        assert external_calls == [{"run_id": run_id, "stage": "explore"}]
        with session_factory() as session:
            action = PostgresPersistenceUnitOfWork(session).operator_actions.get_by_request_id(action_id)
            assert action.status == "COMPLETED"
            first_result = dict(action.result_payload_json)
            assert first_result["run_id"] == run_id
            assert first_result["status"] == "PAUSED"
            assert first_result["message"] == "Next stage queued"
            events = session.scalars(select(OrchestrationStageEventModel).where(
                OrchestrationStageEventModel.run_id == run_id
            )).all()
            assert [event.event_type for event in events].count("DISPATCH_COMMITTED") == 1
            assert [event.event_type for event in events].count("DISPATCH_COMPLETED") == 1

        asyncio.run(reconcile_and_wait_for_worker())
        assert len(external_calls) == 1
        with session_factory() as session:
            action = PostgresPersistenceUnitOfWork(session).operator_actions.get_by_request_id(action_id)
            assert action.status == "COMPLETED"
            assert action.result_payload_json == first_result
    finally:
        with session_factory() as session:
            DurableSequentialDispatcher(session).release_run(run_id)
            session.execute(text("delete from operator_action_records where action_request_id = :action_id"), {"action_id": action_id})
            session.execute(text("delete from orchestration_stage_events where run_id = :run_id"), {"run_id": run_id})
            session.execute(text("delete from orchestration_runs where id = :run_id"), {"run_id": run_id})
            session.execute(text("delete from project_managed_repository_bindings where project_id = :project_id"), {"project_id": project_id})
            session.execute(text("delete from projects where id = :project_id"), {"project_id": project_id})
            session.commit()
        engine.dispose()


def test_doc_closing_scheduler_workers_share_one_durable_native_invocation_claim(tmp_path):
    """Concurrent scheduler processes can claim one accepted DOC_CLOSING response once."""
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    project_id, run_id = str(uuid4()), str(uuid4())
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    gate_action_id = str(uuid4())
    claim_prefix = f"stage-invocation:{run_id}:SYNC:"
    setup_uow = None
    try:
        with engine.connect() as connection:
            database_name = connection.execute(text("select current_database()")).scalar_one()
            assert "test" in database_name.lower(), "Refusing to write outside a test database"

        setup_uow = PostgresPersistenceUnitOfWork(sessions())
        setup_uow.projects.save(Project(
            project_id=project_id,
            display_name="DOC_CLOSING concurrent scheduler claim",
            repository="org/doc-closing-claim-test",
        ))
        run = OrchestrationRun(
            run_id=run_id,
            project_id=project_id,
            change_name="issue-460-doc-closing-concurrent-claim",
            base_sha="test-base",
            current_stage=OrchestrationStage.DOC_CLOSING,
            resumable_stage=OrchestrationStage.DOC_CLOSING,
            current_generation=1,
            is_active=True,
            stop_details={"current_candidate_sha": "a" * 40},
        )
        setup_uow.orchestration_runs.save(run)
        setup_uow.commit()

        # Both workers finish candidate inspection before either attempts the
        # PostgreSQL claim, reproducing the scheduler race instead of serial calls.
        candidate_barrier = threading.Barrier(2)
        candidate = {
            "run_id": run_id,
            "stage": "SYNC",
            "worktree": str(tmp_path),
            "branch": "change/issue-460",
            "generation": 1,
            "candidate_sha": "a" * 40,
            "candidate_fingerprint": "candidate-fingerprint",
            "fingerprint": "same-claim-key",
        }

        def worker():
            uow = PostgresPersistenceUnitOfWork(sessions())
            try:
                worker_run = uow.orchestration_runs.get_by_id(run_id)
                coordinator = NativeOrchestrationCoordinator(
                    uow_factory=lambda: uow,
                    github_adapter=MagicMock(),
                    worktree_manager=MagicMock(),
                    agent_runner=MagicMock(),
                )

                async def candidate_identity(*_args):
                    candidate_barrier.wait(timeout=10)
                    return candidate

                coordinator._stage_candidate_identity = candidate_identity
                return asyncio.run(coordinator._begin_stage_invocation(
                    uow,
                    worker_run,
                    tmp_path,
                    "SYNC",
                    allow_human_resume=True,
                    operator_action_id=gate_action_id,
                ))
            finally:
                uow.session.close()

        with ThreadPoolExecutor(max_workers=2) as executor:
            invocations = list(executor.map(lambda _index: worker(), range(2)))

        claimed = [invocation for invocation in invocations if invocation is not None]
        assert len(claimed) == 1

        inspection_uow = PostgresPersistenceUnitOfWork(sessions())
        try:
            starts = [
                event for event in inspection_uow.orchestration_stage_events.list_by_run(run_id)
                if event.event_type == "STAGE_INVOCATION_STARTED"
                and str((event.evidence_references or {}).get("claim_key", "")).startswith(claim_prefix)
            ]
            assert len(starts) == 1
            assert starts[0].evidence_references["operator_action_id"] == gate_action_id
        finally:
            inspection_uow.session.close()
    finally:
        if setup_uow is not None:
            setup_uow.session.execute(
                text("delete from orchestration_stage_events where run_id = :run_id"),
                {"run_id": run_id},
            )
            setup_uow.session.execute(
                text("delete from recovery_claims where claim_key like :prefix"),
                {"prefix": f"{claim_prefix}%"},
            )
            setup_uow.session.execute(
                text("delete from orchestration_runs where id = :run_id"),
                {"run_id": run_id},
            )
            setup_uow.session.execute(text("delete from projects where id = :project_id"), {"project_id": project_id})
            setup_uow.commit()
            setup_uow.session.close()
        engine.dispose()


def test_cli_gate_response_uses_durable_postgres_action_and_replays_idempotently(
    monkeypatch, tmp_path, capsys
):
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    project_id, run_id = str(uuid4()), str(uuid4())
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    setup_uow = None
    inspection_uow = None
    calls = []
    try:
        with engine.connect() as connection:
            database_name = connection.execute(text("select current_database()")).scalar_one()
            assert "test" in database_name.lower(), "Refusing to write outside a test database"

        setup_uow = PostgresPersistenceUnitOfWork(session_factory())
        project = Project(
            project_id=project_id,
            display_name="CLI gate response PostgreSQL integration",
            repository="org/cli-gate-response-test",
            provider_connections=_project_connections("org/cli-gate-response-test"),
        )
        binding = ProjectManagedRepositoryBinding(
            project_id=project_id,
            canonical_repository_identity="github.com/org/cli-gate-response-test",
            managed_repository_root=str(tmp_path / "managed-repo"),
            worktree_parent_dir=str(tmp_path / "worktrees"),
        )
        run = OrchestrationRun(
            run_id=run_id,
            project_id=project_id,
            change_name="req-407-cli-gate-response-test",
            base_sha="test-base",
            current_stage=OrchestrationStage.VALIDATING,
            resumable_stage=OrchestrationStage.VALIDATING,
            is_active=True,
        )
        setup_uow.projects.save(project)
        setup_uow.project_managed_repository_bindings.save(binding)
        setup_uow.orchestration_runs.save(run)
        setup_uow.commit()
        gate_payload = NativeOrchestrationCoordinator(
            uow_factory=lambda: setup_uow,
            github_adapter=MagicMock(),
            worktree_manager=MagicMock(),
            agent_runner=MagicMock(),
        )._record_current_human_gate(
            setup_uow,
            run,
            gate="proposal_feasibility",
            question="Choose how to proceed",
            options=["Continue after evidence review"],
        )

        class FakeCoordinator:
            async def execute_project_request(self, **kwargs):
                calls.append(kwargs)
                return SimpleNamespace(
                    status="HUMAN_REQUIRED",
                    run_id=run_id,
                    current_stage=OrchestrationStage.VALIDATING,
                    message="The current gate remains active.",
                    human_payload=gate_payload,
                    pr1_url=None,
                    pr2_url=None,
                )

        class FakeRunner:
            @staticmethod
            def provider_for_role(role):
                return role

        monkeypatch.setattr(cli_main.db_manager, "session", session_factory)
        monkeypatch.setattr("minime.adapters.github.GitHubAdapter", lambda: object())
        monkeypatch.setattr(
            "minime.services.worktree_manager.WorktreeManager", lambda **_: object()
        )
        monkeypatch.setattr(
            "minime.services.capacity_lifecycle_service.CapacityLifecycleService",
            lambda _: object(),
        )
        monkeypatch.setattr(
            "minime.services.agent_runner.CliAgentRunner.for_project_profiles",
            lambda *_, **__: FakeRunner(),
        )
        monkeypatch.setattr(
            "minime.services.orchestration_coordinator.NativeOrchestrationCoordinator",
            lambda **_: FakeCoordinator(),
        )

        for _ in range(2):
            cli_main.request_run_cmd(
                project_id,
                operator_ack=False,
                operator_response="Continue after evidence review",
                explore_recovery_authorization_id=None,
                propose_recovery_authorization_id=None,
                json_output=False,
            )
        capsys.readouterr()

        assert len(calls) == 1
        assert calls[0]["target_run_id"] == run_id
        assert calls[0]["operator_clarification"] == "Continue after evidence review"
        assert calls[0]["operator_action_id"]

        inspection_uow = PostgresPersistenceUnitOfWork(session_factory())
        actions = inspection_uow.operator_actions.list_by_run(run_id)
        assert len(actions) == 1
        assert actions[0].action_type.value == "RESOLVE_GATE"
        assert actions[0].status == "COMPLETED"
        assert actions[0].parameters_json["accepted_response"] == "Continue after evidence review"
        assert actions[0].result_payload_json["run_id"] == run_id
    finally:
        if inspection_uow is not None:
            inspection_uow.session.close()
        if setup_uow is not None:
            setup_uow.session.rollback()
            DurableSequentialDispatcher(setup_uow.session).release_run(run_id)
            setup_uow.session.execute(
                text("delete from operator_action_records where run_id = :run_id"),
                {"run_id": run_id},
            )
            setup_uow.session.execute(
                text("delete from orchestration_runs where id = :run_id"), {"run_id": run_id}
            )
            setup_uow.session.execute(
                text("delete from project_managed_repository_bindings where project_id = :project_id"),
                {"project_id": project_id},
            )
            setup_uow.session.execute(
                text("delete from projects where id = :project_id"), {"project_id": project_id}
            )
            setup_uow.commit()
            setup_uow.session.close()
        engine.dispose()


@pytest.mark.asyncio
async def test_validating_reassesses_changed_context_without_proposal_feasibility_in_postgres_api(tmp_path):
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    project_id = str(uuid4())
    run_id = str(uuid4())
    run_uow = None
    repo_path = tmp_path / "candidate"
    repo_path.mkdir()
    subprocess.run(["git", "init", "-q", str(repo_path)], check=True)
    subprocess.run(["git", "-C", str(repo_path), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(repo_path), "config", "user.name", "Test"], check=True)
    (repo_path / "seed.txt").write_text("seed")
    subprocess.run(["git", "-C", str(repo_path), "add", "seed.txt"], check=True)
    subprocess.run(["git", "-C", str(repo_path), "commit", "-qm", "seed"], check=True)
    change_name = "req-101-add-caching-layer"
    change_dir = repo_path / "openspec" / "changes" / change_name
    (change_dir / "specs" / "feature").mkdir(parents=True)
    (change_dir / "proposal.md").write_text("# Proposal\nBounded cache behavior.")
    (change_dir / "design.md").write_text("# Design\nUse the existing cache boundary.")
    (change_dir / "tasks.md").write_text("## Verification\n- [ ] 1.1 Validate candidate behavior")
    (change_dir / "specs" / "feature" / "spec.md").write_text(
        "## Requirement: Cache behavior\n### Scenario: Candidate is verifiable\n- WHEN checked\n- THEN evidence is recorded"
    )
    try:
        with engine.connect() as connection:
            database_name = connection.execute(text("select current_database()")).scalar_one()
            assert "test" in database_name.lower(), "Refusing to write outside a test database"
        session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        run_uow = PostgresPersistenceUnitOfWork(session_factory())
        project = Project(
            project_id=project_id,
            display_name="Proposal feasibility gate E2E",
            repository="org/proposal-feasibility-test",
            provider_connections=_project_connections("org/proposal-feasibility-test"),
        )
        binding = ProjectManagedRepositoryBinding(
            project_id=project_id,
            canonical_repository_identity="github.com/org/proposal-feasibility-test",
            managed_repository_root=str(repo_path),
            worktree_parent_dir=str(tmp_path / "worktrees"),
        )
        run = OrchestrationRun(
            run_id=run_id,
            project_id=project_id,
            change_name=change_name,
            base_sha=subprocess.run(
                ["git", "-C", str(repo_path), "rev-parse", "HEAD"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip(),
            current_stage=OrchestrationStage.VALIDATING,
            resumable_stage=OrchestrationStage.VALIDATING,
            is_active=True,
            stop_details={
                "issue_number": 101,
                "issue_title": "Add caching layer",
                "request_normalization": {
                    "normalized_body": "We need redis caching layer",
                    "original_body": "We need redis caching layer",
                },
                "propose_attempt": {"attempt_id": "propose-1", "status": "COMPLETE"},
            },
        )
        run_uow.projects.save(project)
        run_uow.project_managed_repository_bindings.save(binding)
        run_uow.orchestration_runs.save(run)
        run_uow.commit()

        github = MagicMock()
        from minime.domain.enums import ExternalOutcome, ExternalReasonCode, RetrySafety

        issue = {
            "number": 101,
            "title": "Add caching layer",
            "body": "We need redis caching layer",
            "labels": [],
            "created_at": "2026-11-10T10:00:00Z",
            "updated_at": "2026-11-10T10:00:00Z",
            "html_url": "https://github.com/org/proposal-feasibility-test/issues/101",
        }
        github.list_issues.return_value = ExternalActionResult(
            outcome=ExternalOutcome.SUCCESS,
            source_adapter="github",
            reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
            retry_safety=RetrySafety.SAFE,
            data=[issue],
        )
        github.get_issue.return_value = ExternalActionResult(
            outcome=ExternalOutcome.SUCCESS,
            source_adapter="github",
            reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
            retry_safety=RetrySafety.SAFE,
            data=issue,
        )
        worktree_manager = MagicMock()
        worktree_manager.create_request_worktree = AsyncMock(
            return_value=WorktreeInfo(
                path=repo_path,
                branch_name="request-101-add-caching-layer",
                base_sha=run.base_sha,
            )
        )
        coordinator = NativeOrchestrationCoordinator(
            uow_factory=lambda: run_uow,
            github_adapter=github,
            worktree_manager=worktree_manager,
            agent_runner=MagicMock(),
        )
        artifact_hashes = {"proposal.md": "artifact-sha"}
        context_hashes = {"request": "old-request-sha"}
        assessment = ComplexityAssessment(
            status="INVALID",
            evidence="Previous assessment failed.",
        )
        coordinator._persist_complexity_assessment(
            run,
            assessment,
            attempt_id="assessment-1",
            model_identity="thinking-profile",
            artifact_hashes=artifact_hashes,
            context_hashes=context_hashes,
        )

        persisted = run_uow.orchestration_runs.get_by_id(run_id)
        assert persisted is not None
        assert coordinator._stored_complexity_assessment(
            persisted,
            artifact_hashes,
            {"request": "new-request-sha"},
        ) is None

        coordinator.openspec_adapter.planning_status = MagicMock(
            return_value={"status": "PASS", "pending": []}
        )
        coordinator.openspec_adapter.validate_change_strict = MagicMock(
            return_value={"status": "PASS"}
        )
        coordinator._proposal_artifact_hashes = MagicMock(return_value=artifact_hashes)
        coordinator._classification_context_hashes = MagicMock(
            return_value={"request": "new-request-sha"}
        )
        coordinator._assess_complexity = AsyncMock(
            return_value=ComplexityAssessment(
                status="VALID",
                complexity="moderate",
                evidence="Updated context was assessed without parallel feasibility gate.",
            )
        )
        coordinator._run_apply = AsyncMock(
            return_value={"status": "PAUSED", "message": "apply stopped in test"}
        )

        result = await coordinator.execute_project_request(
            project_id,
            operator_clarification="Clarified scope.",
            thinker_provider="antigravity",
            implementer_provider="antigravity",
            reviewer_provider="antigravity",
        )
        assert result.status != "HUMAN_REQUIRED"
        coordinator._assess_complexity.assert_awaited_once()
        assert "feasibility_inputs" not in coordinator._assess_complexity.await_args.kwargs

        persisted = run_uow.orchestration_runs.get_by_id(run_id)
        assert persisted is not None
        assert persisted.stop_details.get("complexity") == "moderate"

        app.dependency_overrides[get_uow] = lambda: run_uow
        with TestClient(app) as client:
            response = client.get(
                "/api/v1/orchestration/runs",
                params={"project_id": project_id, "is_active": "true"},
            )
        assert response.status_code == 200
        projected = next(row for row in response.json() if row["run_id"] == run_id)
        assert projected["stop_details"]["complexity"] == "moderate"
    finally:
        app.dependency_overrides.clear()
        if run_uow is not None:
            run_uow.session.rollback()
            DurableSequentialDispatcher(run_uow.session).release_run(run_id)
            run_uow.session.execute(
                text("delete from orchestration_runs where id = :run_id"), {"run_id": run_id}
            )
            run_uow.session.execute(
                text("delete from project_managed_repository_bindings where project_id = :project_id"),
                {"project_id": project_id},
            )
            run_uow.session.execute(
                text("delete from projects where id = :project_id"), {"project_id": project_id}
            )
            run_uow.commit()
            run_uow.session.close()
        engine.dispose()


def test_postgres_apply_gate_continuation_reuses_validated_disposition(monkeypatch, tmp_path):
    """PostgreSQL/API/coordinator E2E with a simulated Apply agent."""
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    with engine.connect() as connection:
        database_name = connection.execute(text("select current_database()")).scalar_one()
        assert "test" in database_name.lower(), "Refusing to write outside a test database"
    project_id = str(uuid4())
    run_id = str(uuid4())
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    subprocess.run(["git", "init", "-q", str(candidate)], check=True)
    subprocess.run(["git", "-C", str(candidate), "checkout", "-qb", "feature/issue-375"], check=True)
    subprocess.run(["git", "-C", str(candidate), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(candidate), "config", "user.name", "Test"], check=True)
    change_name = "issue-375-reset-apply-attempt-cycle"
    change_dir = candidate / "openspec" / "changes" / change_name
    source_change = (
        Path(__file__).resolve().parents[1]
        / "openspec"
        / "changes"
        / "archive"
        / "2026-11-10-req-378-human-directed-validation-deferral"
    )
    shutil.copytree(source_change, change_dir)
    tasks_path = change_dir / "tasks.md"
    tasks_text = tasks_path.read_text(encoding="utf-8")
    tasks_path.write_text(
        tasks_text.replace(
            "- [x] 1.1 Trace the accepted gate response",
            "- [ ] 1.1 Trace the accepted gate response [DEFERRED] Operator supplied published-version evidence; candidate-specific evidence remains pending.",
        ),
        encoding="utf-8",
    )
    subprocess.run(["git", "-C", str(candidate), "add", "."], check=True)
    subprocess.run(["git", "-C", str(candidate), "commit", "-qm", "seed candidate"], check=True)
    candidate_sha = subprocess.check_output(
        ["git", "-C", str(candidate), "rev-parse", "HEAD"], text=True
    ).strip()

    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = session_factory()
    uow = PostgresPersistenceUnitOfWork(session)
    run = OrchestrationRun(
        run_id=run_id,
        project_id=project_id,
        change_name=change_name,
        base_sha="base-sha",
        current_stage=OrchestrationStage.IMPLEMENTING,
        resumable_stage=OrchestrationStage.IMPLEMENTING,
        human_gate=HumanGate.NEEDS_HUMAN,
        stop_outcome=OrchestrationStopOutcome.NEEDS_HUMAN,
        current_candidate_sha=candidate_sha,
        stop_details={
            "issue_number": 375,
            "issue_title": "Reset Apply recovery cycle after operator response",
            "request_normalization": {"normalized_body": "Implement the authorized Issue #375 change."},
            "complexity_assessment": {
                "status": "VALID",
                "complexity": "moderate",
                "evidence": "The proposal tasks have an executable path for this project.",
                "feasibility_status": "EXECUTABLE",
                "task_feasibility": [{"task_id": "1.1", "status": "EXECUTABLE"}],
                "scenario_coverage": [{"scenario_id": "req-375:1", "status": "EXECUTABLE"}],
                "artifact_hashes": {"proposal.md": "proposal-hash", "tasks.md": "tasks-hash"},
                "context_hashes": {"request": "request-hash", "capabilities": "capabilities-hash"},
            },
            "apply_total_attempts": 3,
            "apply_no_progress": 2,
            "apply_limits": {"max_attempts": 3, "max_no_progress": 2},
            "apply_snapshot": {
                "run_id": run_id, "sha": candidate_sha,
                "branch": "feature/issue-375", "worktree": str(candidate.resolve()),
                "completed": ["1.1"], "pending": ["1.3"],
                "files": [], "tests_passed": None,
            },
            "apply_gate_update": {
                "status": "VALIDATED",
                "operator_action_id": "prior-disposition-action",
                "change_name": change_name,
                "before": {
                    "run_id": run_id, "candidate_sha": candidate_sha,
                    "branch": "feature/issue-375", "worktree": str(candidate.resolve()),
                    "generation": 1,
                },
                "after": {
                    "run_id": run_id, "candidate_sha": candidate_sha,
                    "branch": "feature/issue-375", "worktree": str(candidate.resolve()),
                    "generation": 1,
                },
                "reclassified_tasks": ["1.1"],
                "task_dispositions_before": {"1.1": "completed"},
                "task_dispositions_after": {"1.1": "deferred"},
            },
            "human_payload": {
                "gate_id": "gate-apply-375",
                "gate": "apply_escalation",
                "stage": "IMPLEMENTING",
                "attempts": 3,
                "hard_limit": 3,
                "no_progress": 2,
                "candidate_sha": candidate_sha,
                "question": "Continue Apply recovery?",
                "options": [{"id": "retry", "label": "Continue"}],
            },
        },
    )
    uow.projects.save(Project(
        project_id=project_id,
        display_name="Apply cycle E2E",
        repository="org/issue-375-apply-cycle-test",
        provider_connections=_project_connections("org/issue-375-apply-cycle-test"),
        execution_policy={},
    ))
    uow.project_managed_repository_bindings.save(ProjectManagedRepositoryBinding(
        project_id=project_id,
        canonical_repository_identity="github.com/org/issue-375-apply-cycle-test",
        managed_repository_root=str(tmp_path / "managed-repo"),
        worktree_parent_dir=str(tmp_path / "worktrees"),
    ))
    uow.orchestration_runs.save(run)
    uow.commit()

    operator = AuthorizedOperator(email="operator@example.com", name="Operator", roles=["admin"])

    def request_uow():
        with session_factory() as request_session:
            yield PostgresPersistenceUnitOfWork(request_session)

    app.dependency_overrides[get_uow] = request_uow
    app.dependency_overrides[get_current_operator] = lambda: operator
    scheduled: list[DispatchLease] = []

    def schedule_apply(project, body, key, dispatch_lease):
        assert dispatch_lease.run_id == run_id
        scheduled.append(dispatch_lease)
        return "apply-cycle-operation"

    monkeypatch.setattr("minime.api.app._schedule_request_worker", schedule_apply)
    try:
        with TestClient(app) as client:
            response = client.post(
                f"/api/v1/projects/{project_id}/requests/run",
                json={"target_run_id": run_id, "operator_clarification": "Continue Apply recovery"},
            )
            duplicate_response = client.post(
                f"/api/v1/projects/{project_id}/requests/run",
                json={
                    "target_run_id": run_id,
                    "operator_clarification": "Continue Apply recovery",
                    "idempotency_key": response.json().get("idempotency_key"),
                },
            )
        assert response.status_code == 202
        assert duplicate_response.status_code == 202
        assert duplicate_response.json()["operation_id"] == response.json()["operation_id"]
        assert len(scheduled) == 1
        action_id = response.json()["idempotency_key"]
        accepted_action = uow.operator_actions.get_by_request_id(action_id)
        assert accepted_action is not None
        assert accepted_action.status == "ACCEPTED"

        coordinator = NativeOrchestrationCoordinator(
            uow_factory=lambda: uow,
            github_adapter=MagicMock(),
            worktree_manager=MagicMock(),
            agent_runner=MagicMock(),
            dispatch_lease=scheduled[0],
        )
        coordinator.worktree_manager.create_request_worktree = AsyncMock(
            return_value=WorktreeInfo(
                path=candidate, branch_name="feature/issue-375", base_sha="base-sha"
            )
        )
        coordinator.agent_runner.resolve_workflow = MagicMock(return_value=MagicMock())
        coordinator.agent_runner.run = AsyncMock()
        coordinator._run_apply = AsyncMock(return_value=ApplyOutcome(
            status="FAILED", completed_tasks=(), pending_tasks=("Simulated pending task",),
            candidate_sha=candidate_sha, changed_files=(), diff_fingerprint=None,
            tests_passed=None, test_evidence="", error="deterministic simulated failure",
            branch="feature/issue-375", worktree=str(candidate.resolve()), run_id=run_id,
        ))
        result = asyncio.run(coordinator.execute_project_request(
            project_id,
            target_run_id=run_id,
            operator_clarification="Continue Apply recovery",
            operator_action_id=action_id,
        ))

        persisted = uow.orchestration_runs.get_by_id(run_id)
        events = uow.orchestration_stage_events.list_by_run(run_id)
        starts = [event for event in events if event.event_type == "STAGE_INVOCATION_STARTED"]
        finishes = [
            event for event in events
            if event.event_type in {
                "STAGE_INVOCATION_COMPLETED", "STAGE_INVOCATION_FAILED",
                "STAGE_INVOCATION_HUMAN_REQUIRED",
            }
        ]
        assert result.status == "HUMAN_REQUIRED"
        assert result.run_id == run_id
        next_gate = (persisted.stop_details or {}).get("human_payload")
        assert persisted.human_gate == HumanGate.NEEDS_HUMAN
        assert next_gate and next_gate.get("gate") == "apply_escalation"
        assert next_gate.get("gate_id") != "gate-apply-375"
        assert persisted.stop_details["apply_total_attempts"] == 1
        assert persisted.stop_details["apply_cycle_started_by_action_id"] == action_id
        assert persisted.stop_details["apply_snapshot"]["sha"] == candidate_sha
        assert persisted.stop_details["apply_gate_update"]["operator_action_id"] == "prior-disposition-action"
        assert persisted.stop_details["apply_gate_update"]["reclassified_tasks"] == ["1.1"]
        assert persisted.stop_details["apply_snapshot"]["pending"] == ["Simulated pending task"]
        assert persisted.stop_details["apply_snapshot"]["completed"] == []
        update_starts = [event for event in starts if ":UPDATE:" in event.evidence_references["claim_key"]]
        apply_starts = [event for event in starts if ":APPLY:" in event.evidence_references["claim_key"]]
        assert len(update_starts) == 0
        assert len(apply_starts) == 1
        assert len(finishes) == 1
        assert any(
            event.event_type == "STAGE_INVOCATION_FAILED"
            and ":APPLY:" in event.evidence_references["claim_key"]
            for event in finishes
        )
        assert all(event.evidence_references["operator_action_id"] == action_id for event in starts)
        assert all(event.evidence_references["candidate"]["candidate_sha"] == candidate_sha for event in starts)
        assert all(event.evidence_references["candidate"]["candidate_sha"] == candidate_sha for event in finishes)
    finally:
        app.dependency_overrides.clear()
        session.rollback()
        DurableSequentialDispatcher(session).release_run(run_id)
        session.execute(
            text("DELETE FROM recovery_claims WHERE claim_key LIKE :prefix"),
            {"prefix": f"stage-invocation:{run_id}:%"},
        )
        session.execute(text("DELETE FROM projects WHERE id = :project_id"), {"project_id": project_id})
        session.commit()
        session.close()
        engine.dispose()
