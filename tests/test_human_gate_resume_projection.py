"""PostgreSQL evidence for resolving gates at the durable resumption boundary."""

from __future__ import annotations

import asyncio
import hashlib
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from minime.db.repository import PostgresPersistenceUnitOfWork
from minime.domain.enums import (
    HumanGate,
    OperatorActionStatus,
    OperatorActionType,
    OrchestrationStage,
    OrchestrationStopOutcome,
)
from minime.domain.models import (
    OperatorActionRecord,
    OrchestrationRun,
    Project,
    ProjectManagedRepositoryBinding,
)
from minime.services.apply_checkpoint_recovery import human_gate_fingerprint
from minime.services.durable_sequential_dispatch import DurableSequentialDispatcher, StageDelivery
from minime.services.gate_auto_apply_policy import GateAutoApplyPolicy
from minime.services.orchestration_coordinator import (
    NativeOrchestrationCoordinator,
    OrchestrationCoordinationResult,
)

DATABASE_URL = os.environ.get("MINIME_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="MINIME_TEST_DATABASE_URL must point to the configured isolated PostgreSQL test database",
)


def _seed_gate(uow, *, accepted_response: str, action_response: str | None = None):
    project_id, run_id = str(uuid4()), str(uuid4())
    stage = OrchestrationStage.IMPLEMENTING
    gate = {
        "gate_id": str(uuid4()),
        "gate": "apply_escalation",
        "stage": stage.value,
        "run_id": run_id,
        "question": "Review the implementation evidence.",
        "options": ["Continue after evidence review", "Stop"],
    }
    project = Project(
        project_id=project_id,
        display_name="Issue 657 gate resume E2E",
        repository="org/issue-657-gate-test",
        provider_connections={
            responsibility: {
                "provider_id": "github",
                "auth_mode": "environment_app",
                "repository_url": "org/issue-657-gate-test",
            }
            for responsibility in ("tickets", "git_pr")
        },
    )
    binding = ProjectManagedRepositoryBinding(
        project_id=project_id,
        canonical_repository_identity="github.com/org/issue-657-gate-test",
        managed_repository_root="/tmp/issue-657-gate-repo",
        worktree_parent_dir="/tmp/issue-657-gate-worktrees",
    )
    run = OrchestrationRun(
        run_id=run_id,
        project_id=project_id,
        change_name="issue-657-gate-resume",
        base_sha="base-sha",
        current_stage=stage,
        resumable_stage=stage,
        is_active=True,
        human_gate=HumanGate.NEEDS_HUMAN,
        stop_outcome=OrchestrationStopOutcome.NEEDS_HUMAN,
        stop_details={
            "issue_number": 657,
            "issue_title": "Gate resume",
            "request_normalization": {"normalized_body": "## Gherkin\nScenario: resume"},
            "human_payload": gate,
        },
    )
    action_id = str(uuid4())
    response_for_action = action_response if action_response is not None else accepted_response
    action = OperatorActionRecord(
        action_request_id=action_id,
        project_id=project_id,
        change_name=run.change_name,
        run_id=run_id,
        action_type=OperatorActionType.RESOLVE_GATE,
        precondition_stage=stage.value,
        precondition_gate="apply_escalation",
        status=OperatorActionStatus.ACCEPTED,
        parameters_json={
            "gate_fingerprint": human_gate_fingerprint(run_id, stage, gate),
            "response_fingerprint": hashlib.sha256(response_for_action.encode()).hexdigest(),
            "accepted_response": response_for_action,
        },
    )
    uow.projects.save(project)
    uow.project_managed_repository_bindings.save(binding)
    uow.orchestration_runs.save(run)
    uow.operator_actions.save(action)
    uow.commit()
    return project_id, run_id, run.change_name, action_id


def test_accepted_response_clears_gate_at_durable_resume_claim(tmp_path):
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    uow = PostgresPersistenceUnitOfWork(sessions())
    project_id = run_id = action_id = None
    try:
        with engine.connect() as connection:
            database_name = connection.execute(text("select current_database()")).scalar_one()
            assert database_name == "minime_test", "Refusing to write outside the configured test database"
        project_id, run_id, change_name, action_id = _seed_gate(
            uow, accepted_response="Continue after evidence review"
        )
        worktree_manager = SimpleNamespace(
            create_request_worktree=AsyncMock(side_effect=RuntimeError("stop-after-durable-claim"))
        )
        coordinator = NativeOrchestrationCoordinator(
            uow_factory=lambda: uow,
            github_adapter=None,
            ticket_adapter=None,
            worktree_manager=worktree_manager,
            agent_runner=MagicMock(),
        )

        with pytest.raises(RuntimeError, match="stop-after-durable-claim"):
            asyncio.run(coordinator.execute_project_request(
                project_id,
                target_run_id=run_id,
                operator_clarification="Continue after evidence review",
                operator_action_id=action_id,
            ))

        persisted = uow.orchestration_runs.get_by_id(run_id)
        assert persisted.human_gate is None
        assert persisted.stop_outcome is None
        assert "human_payload" not in (persisted.stop_details or {})
        audit = (persisted.stop_details or {}).get("resolved_human_gates")
        assert audit and audit[-1]["response"] == "Continue after evidence review"
        transition = uow.orchestration_stage_events.get_by_transition_key(
            f"gate-resumption:{run_id}:{action_id}"
        )
        assert transition is not None
        assert transition.event_type == "RUN_GATE_RESUMPTION_CLAIMED"
        action = uow.operator_actions.get_by_request_id(action_id)
        assert action.status == OperatorActionStatus.ACCEPTED
        assert action.parameters_json["accepted_response"] == "Continue after evidence review"
    finally:
        if run_id:
            uow.session.rollback()
            DurableSequentialDispatcher(uow.session).release_run(run_id)
            uow.session.execute(text("delete from orchestration_stage_events where run_id=:id"), {"id": run_id})
            uow.session.execute(text("delete from operator_action_records where run_id=:id"), {"id": run_id})
            uow.session.execute(text("delete from orchestration_runs where id=:id"), {"id": run_id})
        if project_id:
            uow.session.execute(text("delete from project_managed_repository_bindings where project_id=:id"), {"id": project_id})
            uow.session.execute(text("delete from projects where id=:id"), {"id": project_id})
        uow.commit()
        uow.session.close()
        engine.dispose()


def test_unmatched_response_keeps_pending_gate_and_does_not_claim_resume(tmp_path):
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    uow = PostgresPersistenceUnitOfWork(sessions())
    project_id = run_id = action_id = None
    try:
        with engine.connect() as connection:
            database_name = connection.execute(text("select current_database()")).scalar_one()
            assert database_name == "minime_test", "Refusing to write outside the configured test database"
        project_id, run_id, _change_name, action_id = _seed_gate(
            uow,
            accepted_response="Continue after evidence review",
            action_response="Different response",
        )
        coordinator = NativeOrchestrationCoordinator(
            uow_factory=lambda: uow,
            github_adapter=MagicMock(),
            ticket_adapter=MagicMock(),
            worktree_manager=MagicMock(),
            agent_runner=MagicMock(),
        )

        result = asyncio.run(coordinator.execute_project_request(
            project_id,
            target_run_id=run_id,
            operator_clarification="Continue after evidence review",
            operator_action_id=action_id,
        ))

        assert result.status == "HUMAN_REQUIRED"
        persisted = uow.orchestration_runs.get_by_id(run_id)
        assert persisted.human_gate == HumanGate.NEEDS_HUMAN
        assert persisted.stop_outcome == OrchestrationStopOutcome.NEEDS_HUMAN
        assert persisted.stop_details["human_payload"]["gate_id"]
        assert uow.orchestration_stage_events.get_by_transition_key(
            f"gate-resumption:{run_id}:{action_id}"
        ) is None
    finally:
        if run_id:
            uow.session.rollback()
            DurableSequentialDispatcher(uow.session).release_run(run_id)
            uow.session.execute(text("delete from orchestration_stage_events where run_id=:id"), {"id": run_id})
            uow.session.execute(text("delete from operator_action_records where run_id=:id"), {"id": run_id})
            uow.session.execute(text("delete from orchestration_runs where id=:id"), {"id": run_id})
        if project_id:
            uow.session.execute(text("delete from project_managed_repository_bindings where project_id=:id"), {"id": project_id})
            uow.session.execute(text("delete from projects where id=:id"), {"id": project_id})
        uow.commit()
        uow.session.close()
        engine.dispose()


def _seed_auto_apply_gate(uow, *, prior_auto_applies=0):
    project_id, run_id = str(uuid4()), str(uuid4())
    payload = {
        "gate_id": str(uuid4()),
        "gate": "explore_clarification",
        "stage": OrchestrationStage.EXPLORING.value,
        "run_id": run_id,
        "question": "Choose the sole answer supported by the Request.",
        "options": ["Use the documented default."],
        "recommended_answer": "Use the documented default.",
        "deterministic": True,
        "requires_human_authorization": False,
        "requires_free_text": False,
    }
    project = Project(
        project_id=project_id,
        display_name="Issue 657 auto gate policy",
        repository="org/issue-657-auto-gate",
        provider_connections={
            responsibility: {
                "provider_id": "github",
                "auth_mode": "environment_app",
                "repository_url": "org/issue-657-auto-gate",
            }
            for responsibility in ("tickets", "git_pr")
        },
    )
    run = OrchestrationRun(
        run_id=run_id,
        project_id=project_id,
        change_name="issue-657-auto-gate-policy",
        base_sha="base-sha",
        current_stage=OrchestrationStage.EXPLORING,
        resumable_stage=OrchestrationStage.EXPLORING,
        is_active=True,
        human_gate=HumanGate.NEEDS_HUMAN,
        stop_outcome=OrchestrationStopOutcome.NEEDS_HUMAN,
        stop_details={
            "issue_number": 657,
            "issue_title": "Auto gate policy",
            "human_payload": payload,
            "auto_applied_gates": [
                {"gate": "explore_clarification", "stage": "EXPLORING", "attempt": n + 1}
                for n in range(prior_auto_applies)
            ],
        },
    )
    uow.projects.save(project)
    uow.orchestration_runs.save(run)
    uow.commit()
    return project_id, run_id, payload


def test_single_option_auto_apply_policy_requires_explicit_validated_eligibility():
    eligible = {
        "gate": "explore_clarification",
        "options": ["Use the documented default."],
        "recommended_answer": "Use the documented default.",
        "deterministic": True,
        "requires_human_authorization": False,
        "requires_free_text": False,
    }
    assert GateAutoApplyPolicy.option_to_apply(eligible) == "Use the documented default."
    assert GateAutoApplyPolicy.option_to_apply({**eligible, "requires_human_authorization": True}) is None
    assert GateAutoApplyPolicy.option_to_apply({**eligible, "requires_free_text": True}) is None
    assert GateAutoApplyPolicy.option_to_apply({**eligible, "gate": "physical_validation"}) is None
    assert GateAutoApplyPolicy.option_to_apply({**eligible, "options": ["A", "B"]}) is None
    assert GateAutoApplyPolicy.option_to_apply({key: value for key, value in eligible.items() if key != "deterministic"}) is None


def test_explore_human_gate_parser_keeps_only_strict_auto_apply_policy_flags():
    coordinator = NativeOrchestrationCoordinator(
        uow_factory=MagicMock(),
        github_adapter=MagicMock(),
        ticket_adapter=MagicMock(),
        worktree_manager=MagicMock(),
        agent_runner=MagicMock(),
    )
    payload = coordinator._parse_explore_human_payload(
        """```json
{"question":"Use the only supported default?","options":["Use the documented default."],"recommended_answer":"Use the documented default.","deterministic":true,"requires_human_authorization":false,"requires_free_text":false}
```""",
        0,
    )
    assert payload is not None
    assert GateAutoApplyPolicy.option_to_apply({"gate": "explore_clarification", **payload}) == "Use the documented default."

    malformed = coordinator._parse_explore_human_payload(
        """```json
{"question":"Proceed?","options":["Continue"],"recommended_answer":"Continue","deterministic":"true","requires_human_authorization":false,"requires_free_text":false}
```""",
        0,
    )
    assert malformed is None


def test_repeated_auto_gate_at_run_limit_remains_pending_in_postgres(tmp_path):
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    uow = PostgresPersistenceUnitOfWork(sessions())
    project_id = run_id = None
    try:
        with engine.connect() as connection:
            assert connection.execute(text("select current_database()")).scalar_one() == "minime_test"
        project_id, run_id, payload = _seed_auto_apply_gate(uow, prior_auto_applies=3)
        coordinator = NativeOrchestrationCoordinator(
            uow_factory=lambda: uow,
            github_adapter=MagicMock(),
            ticket_adapter=MagicMock(),
            worktree_manager=MagicMock(),
            agent_runner=MagicMock(),
            max_correction_attempts=3,
        )
        result = OrchestrationCoordinationResult(
            status="HUMAN_REQUIRED",
            run_id=run_id,
            current_stage=OrchestrationStage.EXPLORING,
            message=payload["question"],
            human_payload=payload,
        )

        assert coordinator._prepare_auto_gate_response(result) is None
        persisted = uow.orchestration_runs.get_by_id(run_id)
        assert persisted.human_gate == HumanGate.NEEDS_HUMAN
        assert persisted.stop_details["human_payload"]["gate_id"] == payload["gate_id"]
        assert len(persisted.stop_details["auto_applied_gates"]) == 3
        assert uow.operator_actions.list_by_run(run_id) == []
    finally:
        if run_id:
            uow.session.rollback()
            DurableSequentialDispatcher(uow.session).release_run(run_id)
            uow.session.execute(text("delete from operator_action_records where run_id=:id"), {"id": run_id})
            uow.session.execute(text("delete from orchestration_runs where id=:id"), {"id": run_id})
        if project_id:
            uow.session.execute(text("delete from projects where id=:id"), {"id": project_id})
        uow.commit()
        uow.session.close()
        engine.dispose()


def test_eligible_auto_gate_is_audited_before_durable_resume_claim(tmp_path):
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    uow = PostgresPersistenceUnitOfWork(sessions())
    project_id = run_id = None
    try:
        with engine.connect() as connection:
            assert connection.execute(text("select current_database()")).scalar_one() == "minime_test"
        project_id, run_id, payload = _seed_auto_apply_gate(uow)
        coordinator = NativeOrchestrationCoordinator(
            uow_factory=lambda: uow,
            github_adapter=MagicMock(),
            ticket_adapter=MagicMock(),
            worktree_manager=MagicMock(),
            agent_runner=MagicMock(),
        )
        first = OrchestrationCoordinationResult(
            status="HUMAN_REQUIRED",
            run_id=run_id,
            current_stage=OrchestrationStage.EXPLORING,
            message=payload["question"],
            human_payload=payload,
        )
        resumed = OrchestrationCoordinationResult(
            status="RUNNING",
            run_id=run_id,
            current_stage=OrchestrationStage.EXPLORING,
            message="The deterministic response resumed Explore.",
        )
        async def first_stage(*_args, **_kwargs):
            initial_run = uow.orchestration_runs.get_by_id(run_id)
            coordinator._dispatch = StageDelivery(uow.session, initial_run)
            assert coordinator._dispatch.start(None)
            return first

        coordinator._execute_project_request_once = AsyncMock(side_effect=first_stage)
        result = asyncio.run(coordinator.execute_project_request(project_id, target_run_id=run_id))
        assert result.status == "WAITING_CAPACITY"
        assert result.human_payload is None
        assert coordinator._execute_project_request_once.await_count == 1

        # A fresh process/session can recover the next delivery and its exact audited response.
        with sessions() as recovery_session:
            recovery_uow = PostgresPersistenceUnitOfWork(recovery_session)
            found = DurableSequentialDispatcher(recovery_session).reconcile_pending(
                owner_instance_id=f"auto-explore-test:{run_id}"
            )
            recovery_session.commit()
            assert len(found) == 1 and found[0].run_id == run_id and found[0].lease is not None
            assert NativeOrchestrationCoordinator.pending_auto_gate_response(
                recovery_uow, "wrong-project", run_id
            ) is None
            auto = NativeOrchestrationCoordinator.pending_auto_gate_response(
                recovery_uow, project_id, run_id
            )
            assert auto is not None
            action_id, answer = auto
            pending_run = recovery_uow.orchestration_runs.get_by_id(run_id)
            original_details = dict(pending_run.stop_details)
            pending_run.stop_details = {
                **original_details,
                "human_payload": {**original_details["human_payload"], "question": "Changed"},
            }
            recovery_uow.orchestration_runs.save(pending_run)
            recovery_uow.commit()
            assert NativeOrchestrationCoordinator.pending_auto_gate_response(
                recovery_uow, project_id, run_id
            ) is None
            pending_run.stop_details = original_details
            recovery_uow.orchestration_runs.save(pending_run)
            recovery_uow.commit()
            successor = NativeOrchestrationCoordinator(
                uow_factory=lambda: recovery_uow,
                github_adapter=MagicMock(),
                worktree_manager=MagicMock(),
                agent_runner=MagicMock(),
                dispatch_lease=found[0].lease,
            )

            async def next_stage(*_args, **kwargs):
                assert kwargs["operator_action_id"] == action_id
                assert kwargs["operator_clarification"] == answer
                successor._dispatch = StageDelivery(recovery_session, pending_run)
                assert successor._dispatch.start(found[0].lease)
                return resumed

            successor._execute_project_request_once = AsyncMock(side_effect=next_stage)
            outcome = asyncio.run(successor.execute_project_request(
                project_id, target_run_id=run_id,
                operator_action_id=action_id, operator_clarification=answer,
            ))
            assert outcome.status == "RUNNING"
            assert successor._execute_project_request_once.await_count == 1

        persisted = uow.orchestration_runs.get_by_id(run_id)
        action = uow.operator_actions.get_by_request_id(action_id)
        assert answer == payload["options"][0]
        assert persisted.stop_details["auto_applied_gates"][-1]["policy_version"] == "1"
        assert action.actor_identity == "system:gate_auto_apply_policy"
        assert action.parameters_json["auto_applied"] is True
        assert action.parameters_json["gate_fingerprint"] == human_gate_fingerprint(run_id, OrchestrationStage.EXPLORING, payload)
        assert action.parameters_json["accepted_response"] == answer
    finally:
        if run_id:
            uow.session.rollback()
            DurableSequentialDispatcher(uow.session).release_run(run_id)
            uow.session.execute(text("delete from operator_action_records where run_id=:id"), {"id": run_id})
            uow.session.execute(text("delete from orchestration_runs where id=:id"), {"id": run_id})
        if project_id:
            uow.session.execute(text("delete from projects where id=:id"), {"id": project_id})
        uow.commit()
        uow.session.close()
        engine.dispose()
