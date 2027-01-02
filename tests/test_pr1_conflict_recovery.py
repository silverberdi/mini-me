"""Tests for PR1 merge conflict detection and automatic return to IMPLEMENTING (#716)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from minime.domain.enums import (
    ExternalOutcome,
    ExternalReasonCode,
    HumanGate,
    OrchestrationStage,
    OrchestrationStopOutcome,
    RetrySafety,
)
from minime.domain.models import ExternalActionResult, OrchestrationRun
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator
from minime.services.watchdog_service import WatchdogObservationService, is_pr_ci_failing, is_pr_conflicting


class _MemoryRepo:
    def __init__(self, runs: list[OrchestrationRun] | None = None) -> None:
        self.runs = {r.run_id: r for r in (runs or [])}
        self.saved: list[OrchestrationRun] = []

    def get_by_id(self, run_id: str) -> OrchestrationRun | None:
        return self.runs.get(run_id)

    def save(self, run: OrchestrationRun) -> None:
        self.runs[run.run_id] = run
        self.saved.append(run)


class _MemoryStageEventRepo:
    def __init__(self) -> None:
        self.events: list[Any] = []

    def add(self, event: Any) -> None:
        self.events.append(event)

    def save(self, event: Any) -> None:
        self.events.append(event)

    def list_by_run(self, run_id: str) -> list[Any]:
        return [e for e in self.events if getattr(e, "run_id", None) == run_id]


class _FakeUow:
    def __init__(self, run: OrchestrationRun) -> None:
        self.orchestration_runs = _MemoryRepo([run])
        self.orchestration_stage_events = _MemoryStageEventRepo()
        self.committed = 0

    def commit(self) -> None:
        self.committed += 1


class _FakeGitHubAdapter:
    def __init__(self, pr_data: dict[str, Any]) -> None:
        self.pr_data = pr_data
        self.calls: list[tuple[str, int]] = []

    def get_pull_request_details(self, *, repository: str, pr_number: int) -> ExternalActionResult:
        self.calls.append((repository, pr_number))
        return ExternalActionResult(
            outcome=ExternalOutcome.SUCCESS,
            source_adapter="github_rest",
            reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
            retry_safety=RetrySafety.SAFE,
            data=self.pr_data,
        )


def _make_run(*, stop_details: dict[str, Any] | None = None) -> OrchestrationRun:
    now = datetime.now(UTC)
    return OrchestrationRun(
        run_id="ce3be24c-95de-4277-bab6-40780a9ff274",
        project_id="multiplo",
        change_name="req-248-aventura",
        current_stage=OrchestrationStage.PR1_PENDING,
        is_active=True,
        created_at=now - timedelta(minutes=15),
        updated_at=now - timedelta(minutes=11),
        base_sha="def5678" * 5 + "def56",
        candidate_sha="abc1234" * 5 + "abc12",
        stop_details=stop_details
        if stop_details is not None
        else {
            "pr1_number": 256,
            "pr1_url": "https://github.com/Pilopia/multiplo/pull/256",
            "required_project_ci_checks": {"staging": {"status": "queued"}},
        },
    )


def test_is_pr_conflicting_variants() -> None:
    assert is_pr_conflicting({"mergeable": False, "mergeable_state": "dirty"}) is True
    assert is_pr_conflicting({"mergeable": "CONFLICTING", "mergeStateStatus": "DIRTY"}) is True
    assert is_pr_conflicting({"mergeable": None, "mergeStateStatus": "DIRTY"}) is True
    assert is_pr_conflicting({"mergeable": True, "mergeable_state": "clean"}) is False
    assert is_pr_conflicting({"mergeable": None, "mergeable_state": "unknown"}) is False
    assert is_pr_conflicting(None) is False


@pytest.mark.asyncio
async def test_pr1_conflict_returns_transactionally_to_implementing() -> None:
    run = _make_run()
    uow = _FakeUow(run)
    adapter = _FakeGitHubAdapter(
        {
            "number": 256,
            "state": "open",
            "mergeable": False,
            "mergeable_state": "dirty",
            "base_branch": "main",
            "head_branch": "request-248-aventura",
        }
    )
    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: uow,
        github_adapter=adapter,
        worktree_manager=SimpleNamespace(project_root=Path("/tmp")),
        agent_runner=SimpleNamespace(),
    )

    result = await coordinator._handle_pr1_conflict_if_any(
        uow,
        run,
        repository="Pilopia/multiplo",
        pr1_number=256,
        pr1_url="https://github.com/Pilopia/multiplo/pull/256",
        head_branch="request-248-aventura",
        base_branch="main",
        candidate_sha=run.candidate_sha,
    )

    assert result is not None
    assert result.status == "RUNNING"
    assert result.current_stage == OrchestrationStage.IMPLEMENTING
    assert run.current_stage == OrchestrationStage.IMPLEMENTING
    assert uow.committed >= 1
    assert adapter.calls == [("Pilopia/multiplo", 256)]
    assert "required_project_ci_checks" not in (run.stop_details or {})
    assert run.stop_details["pr1_conflict_correction_attempts"] == 1
    corrections = run.stop_details["pending_corrections"]
    assert len(corrections) == 1
    assert "origin/main" in corrections[0]["expected_correction"]
    assert run.stop_details["code_review"]["status"] == "changes_required"
    assert run.stop_details["code_review"]["source"] == "pr1_merge_conflict"


@pytest.mark.asyncio
async def test_pr1_conflict_escalates_when_limit_exhausted() -> None:
    run = _make_run(
        stop_details={
            "pr1_number": 256,
            "pr1_url": "https://github.com/Pilopia/multiplo/pull/256",
            "pr1_conflict_correction_attempts": 3,
            "pr1_conflict_max_attempts": 3,
        }
    )
    uow = _FakeUow(run)
    adapter = _FakeGitHubAdapter(
        {
            "number": 256,
            "state": "open",
            "mergeable": "CONFLICTING",
            "mergeStateStatus": "DIRTY",
            "base_branch": "main",
        }
    )
    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: uow,
        github_adapter=adapter,
        worktree_manager=SimpleNamespace(project_root=Path("/tmp")),
        agent_runner=SimpleNamespace(),
    )

    result = await coordinator._handle_pr1_conflict_if_any(
        uow,
        run,
        repository="Pilopia/multiplo",
        pr1_number=256,
        pr1_url="https://github.com/Pilopia/multiplo/pull/256",
        head_branch="request-248-aventura",
        base_branch="main",
        candidate_sha=run.candidate_sha,
    )

    assert result is not None
    assert result.status == "HUMAN_REQUIRED"
    assert result.current_stage == OrchestrationStage.PR1_PENDING
    assert run.current_stage == OrchestrationStage.PR1_PENDING
    assert run.human_gate == HumanGate.NEEDS_HUMAN
    assert run.stop_outcome == OrchestrationStopOutcome.NEEDS_HUMAN


@pytest.mark.asyncio
async def test_pr1_clean_or_unknown_does_not_trigger_conflict_return() -> None:
    run = _make_run()
    uow = _FakeUow(run)
    adapter = _FakeGitHubAdapter(
        {
            "number": 256,
            "state": "open",
            "mergeable": None,
            "mergeable_state": "unknown",
            "base_branch": "main",
        }
    )
    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: uow,
        github_adapter=adapter,
        worktree_manager=SimpleNamespace(project_root=Path("/tmp")),
        agent_runner=SimpleNamespace(),
    )

    result = await coordinator._handle_pr1_conflict_if_any(
        uow,
        run,
        repository="Pilopia/multiplo",
        pr1_number=256,
        pr1_url="https://github.com/Pilopia/multiplo/pull/256",
        head_branch="request-248-aventura",
        base_branch="main",
        candidate_sha=run.candidate_sha,
    )

    assert result is None
    assert run.current_stage == OrchestrationStage.PR1_PENDING


@pytest.mark.asyncio
async def test_watchdog_detects_pr1_conflict_without_structural_escalation() -> None:
    run = _make_run()
    service = WatchdogObservationService()
    observation = service.observe(
        run,
        events=[],
        job_logs=[],
        threshold_minutes=10,
        force=False,
        now=datetime.now(UTC),
        pr_state={
            "number": 256,
            "mergeable": False,
            "mergeable_state": "dirty",
            "base_branch": "main",
            "head_branch": "request-248-aventura",
        },
    )

    assert observation is not None
    assert observation["root_cause"] == "pr1_merge_conflict"
    assert observation["evidence"]["pr1_conflict"]["pr_number"] == 256

    diagnosed = await service.add_semantic_diagnosis(
        observation,
        settings={"enabled": True},
        worktree_path=None,
    )
    assert diagnosed["evidence"]["semantic_structured"]["classification"] == "runtime_remediation"
    blocked, _ = WatchdogObservationService.is_semantic_recovery_blocked(diagnosed)
    assert blocked is False
    eligible, _ = WatchdogObservationService.mechanical_recovery_eligibility(run, diagnosed)
    assert eligible is True


def test_is_pr_ci_failing_variants() -> None:
    assert is_pr_ci_failing({"ci_checks": [{"status": "completed", "conclusion": "failure"}]}) is True
    assert is_pr_ci_failing({"ci_checks": [{"status": "completed", "conclusion": "timed_out"}]}) is True
    assert is_pr_ci_failing({"ci_checks": [{"status": "completed", "conclusion": "success"}]}) is False
    assert is_pr_ci_failing({"ci_checks": [{"status": "in_progress", "conclusion": None}]}) is False
    assert is_pr_ci_failing(None) is False


@pytest.mark.asyncio
async def test_pr1_ci_failure_returns_transactionally_to_implementing() -> None:
    run = _make_run()
    uow = _FakeUow(run)
    github = SimpleNamespace(
        list_check_runs=lambda repository, head_sha: SimpleNamespace(
            outcome=ExternalOutcome.SUCCESS,
            data=[
                {
                    "check_name": "E2E browser validation (Playwright)",
                    "head_sha": head_sha,
                    "status": "completed",
                    "conclusion": "failure",
                    "html_url": "https://github.com/Pilopia/multiplo/actions/runs/1/job/2",
                }
            ],
        )
    )
    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: uow,
        github_adapter=github,
        worktree_manager=SimpleNamespace(project_root=Path("/tmp")),
        agent_runner=SimpleNamespace(),
    )

    result = await coordinator._handle_pr1_ci_failure_if_any(
        uow,
        run,
        repository="Pilopia/multiplo",
        pr1_number=256,
        pr1_url="https://github.com/Pilopia/multiplo/pull/256",
        head_branch="request-248-aventura",
        candidate_sha=run.candidate_sha,
    )

    assert result is not None
    assert result.status == "RUNNING"
    assert result.current_stage == OrchestrationStage.IMPLEMENTING
    assert run.current_stage == OrchestrationStage.IMPLEMENTING
    assert run.stop_details["pr1_ci_correction_attempts"] == 1
    assert run.stop_details["code_review"]["source"] == "pr1_ci_failure"
    assert "Playwright" in run.stop_details["pending_corrections"][0]["location"]


@pytest.mark.asyncio
async def test_pr1_ci_failure_escalates_when_limit_exhausted() -> None:
    run = _make_run(
        stop_details={
            "pr1_number": 256,
            "pr1_url": "https://github.com/Pilopia/multiplo/pull/256",
            "pr1_ci_correction_attempts": 3,
            "pr1_ci_max_attempts": 3,
        }
    )
    uow = _FakeUow(run)
    github = SimpleNamespace(
        list_check_runs=lambda repository, head_sha: SimpleNamespace(
            outcome=ExternalOutcome.SUCCESS,
            data=[
                {
                    "check_name": "E2E browser validation (Playwright)",
                    "head_sha": head_sha,
                    "status": "completed",
                    "conclusion": "failure",
                    "html_url": "https://github.com/Pilopia/multiplo/actions/runs/1/job/2",
                }
            ],
        )
    )
    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: uow,
        github_adapter=github,
        worktree_manager=SimpleNamespace(project_root=Path("/tmp")),
        agent_runner=SimpleNamespace(),
    )

    result = await coordinator._handle_pr1_ci_failure_if_any(
        uow,
        run,
        repository="Pilopia/multiplo",
        pr1_number=256,
        pr1_url="https://github.com/Pilopia/multiplo/pull/256",
        head_branch="request-248-aventura",
        candidate_sha=run.candidate_sha,
    )

    assert result is not None
    assert result.status == "HUMAN_REQUIRED"
    assert run.human_gate == HumanGate.NEEDS_HUMAN
    assert run.stop_details["human_payload"]["gate"] == "pr1_ci_limit_reached"


def test_execution_cost_evidence_serializes_datetime_observed_at() -> None:
    import json

    now = datetime.now(UTC)
    ev1 = NativeOrchestrationCoordinator._execution_cost_evidence(
        SimpleNamespace(
            observed_cost_usd=0.0012,
            usage_identity="usage-1",
            observed_at=now,
            provider_used="deepseek",
            model_used="deepseek/deepseek-v4-pro",
        )
    )
    assert ev1 is not None
    assert ev1["observed_at"] == now.isoformat()
    json.dumps(ev1)

    ev2 = NativeOrchestrationCoordinator._execution_cost_evidence(
        SimpleNamespace(observed_cost={"amount_usd": 0.002, "observed_at": now})
    )
    assert ev2 is not None
    assert ev2["observed_at"] == now.isoformat()
    json.dumps(ev2)


def test_should_redispatch_returned_stage_covers_proposing_changes_required() -> None:
    from minime.cli.main import _should_redispatch_returned_stage

    assert _should_redispatch_returned_stage(
        SimpleNamespace(
            current_stage=OrchestrationStage.PROPOSING,
            human_gate=None,
            stop_details={"proposal_review": {"status": "changes_required"}},
        )
    ) is True
    assert _should_redispatch_returned_stage(
        SimpleNamespace(
            current_stage=OrchestrationStage.PROPOSING,
            human_gate=HumanGate.NEEDS_HUMAN,
            stop_details={"proposal_review": {"status": "changes_required"}},
        )
    ) is False
    assert _should_redispatch_returned_stage(
        SimpleNamespace(
            current_stage=OrchestrationStage.IMPLEMENTING,
            human_gate=None,
            stop_details={"pending_corrections": [{"location": "x"}]},
        )
    ) is True


def test_find_accepted_recovery_action_includes_verifying_and_validating() -> None:
    from minime.cli.main import _find_accepted_recovery_action
    from minime.domain.enums import OperatorActionStatus, OperatorActionType

    verifying_retry = SimpleNamespace(
        action_type=OperatorActionType.RETRY,
        status=OperatorActionStatus.ACCEPTED,
        parameters_json={"stage": "verifying"},
    )
    validating_retry = SimpleNamespace(
        action_type=OperatorActionType.RETRY,
        status=OperatorActionStatus.ACCEPTED,
        parameters_json={"stage": "validating"},
    )
    completed_retry = SimpleNamespace(
        action_type=OperatorActionType.RETRY,
        status=OperatorActionStatus.COMPLETED,
        parameters_json={"stage": "verifying"},
    )

    assert _find_accepted_recovery_action([completed_retry, verifying_retry]) is verifying_retry
    assert _find_accepted_recovery_action([validating_retry]) is validating_retry

