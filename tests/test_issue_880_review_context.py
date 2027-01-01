from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock
from datetime import datetime, timezone
import json
from pathlib import Path
import pytest

from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator
from minime.services.opencode_adapter import extract_execution_usage
from minime.services.opencode_budget_gateway import OpenCodeBudgetGateway
from conftest import InMemoryPersistenceUnitOfWork


def test_sanitized_issue_880_baseline_preserves_unknown_attribution():
    fixture = Path(__file__).parent / "fixtures" / "issue-880-review-baseline.json"
    baseline = json.loads(fixture.read_text(encoding="utf-8"))
    assert baseline["runs"]["837"]["proposal_review"] == {"started": 7, "failed": 6, "completed": 1}
    assert baseline["runs"]["837"]["code_review"] == {"started": 3, "failed": 2, "completed": 1}
    assert baseline["runs"]["836"]["proposal_review"] == {"started": 5, "failed": 3, "completed": 2}
    assert baseline["provider_cost"]["tokens"] == "unknown_per_run"
    assert baseline["provider_cost"]["ledger_entries"] == "absent_in_audited_interval"


def _coordinator(captured: list[dict]) -> NativeOrchestrationCoordinator:
    async def run(**kwargs):
        captured.append(kwargs)
        return SimpleNamespace(
            exit_code=0,
            timed_out=False,
            stdout=[],
            stderr=[],
            response_output='{"verdict":"READY_TO_MERGE","summary":"ok","findings":[]}',
            final_response_status="COMPLETE",
        )

    coordinator = object.__new__(NativeOrchestrationCoordinator)
    coordinator.agent_runner = SimpleNamespace(run=run)
    coordinator._configured_model = lambda *_args: "reviewer-model"
    coordinator._execution_is_successful = lambda result: result.exit_code == 0
    return coordinator


def _durable_run():
    return SimpleNamespace(run_id="review-run-880", current_generation=2)


def test_review_request_identity_adopts_completed_result_once_and_blocks_inflight_replay():
    coordinator = object.__new__(NativeOrchestrationCoordinator)
    uow = InMemoryPersistenceUnitOfWork()
    run = _durable_run()
    common = dict(
        uow=uow,
        run=run,
        stage="CODE_REVIEW",
        dispatch_seed="attempt-1",
        review_round=0,
        partition_index=1,
        target_identity="codex:reviewer",
        request_fingerprint="f" * 64,
        candidate_sha="c" * 40,
    )

    first = coordinator._prepare_review_request_dispatch(**common)
    assert first["mode"] == "execute"
    second = coordinator._prepare_review_request_dispatch(**common)
    assert second["mode"] == "ambiguous"
    coordinator._finish_review_request_dispatch(
        uow,
        first,
        result={"status": "approved", "verdict": "READY_TO_MERGE", "findings": []},
        success=True,
    )
    adopted = coordinator._prepare_review_request_dispatch(**common)
    assert adopted == {
        "mode": "adopt",
        "result": {"status": "approved", "verdict": "READY_TO_MERGE", "findings": []},
    }
    assert len(uow.external_action_attempts.list_by_action_key(first["action_key"])) == 1


def test_review_request_new_round_reuses_completed_partition_but_retries_confirmed_failure():
    coordinator = object.__new__(NativeOrchestrationCoordinator)
    uow = InMemoryPersistenceUnitOfWork()
    run = _durable_run()

    def reserve(partition: int, round_number: int):
        return coordinator._prepare_review_request_dispatch(
            uow=uow,
            run=run,
            stage="CODE_REVIEW",
            dispatch_seed="attempt-1",
            review_round=round_number,
            partition_index=partition,
            target_identity="codex:reviewer",
            request_fingerprint=f"{partition}" * 64,
            candidate_sha="c" * 40,
            base_sha="b" * 40,
        )

    p1 = reserve(1, 0)
    coordinator._finish_review_request_dispatch(
        uow, p1, result={"status": "approved", "verdict": "READY_TO_MERGE", "findings": []}, success=True
    )
    p2 = reserve(2, 0)
    coordinator._finish_review_request_dispatch(
        uow,
        p2,
        result={"status": "provider_error", "verdict": None, "findings": [], "error": "timeout"},
        success=False,
    )

    assert reserve(1, 1)["mode"] == "adopt"
    assert reserve(2, 1)["mode"] == "execute"


def test_review_request_settles_explicit_observed_cost_once():
    coordinator = object.__new__(NativeOrchestrationCoordinator)
    uow = InMemoryPersistenceUnitOfWork()
    run = SimpleNamespace(
        run_id="review-run-cost",
        current_generation=1,
        project_id="mini-me",
        active_job_id="job-cost",
        change_name="issue-880-independent-review",
    )
    reservation = coordinator._prepare_review_request_dispatch(
        uow=uow,
        run=run,
        stage="CODE_REVIEW",
        dispatch_seed="attempt-cost",
        review_round=0,
        partition_index=1,
        target_identity="codex:reviewer",
        request_fingerprint="a" * 64,
        candidate_sha="c" * 40,
        base_sha="b" * 40,
    )
    evidence = {
        "amount_usd": "0.12",
        "usage_identity": "provider-request-880-1",
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "provider": "codex",
        "model": "sanitized-model",
        "source": "provider-receipt",
        "prompt_tokens": 100,
        "completion_tokens": 20,
        "total_tokens": 120,
    }
    coordinator._finish_review_request_dispatch(
        uow,
        reservation,
        result={"status": "approved", "verdict": "READY_TO_MERGE", "findings": [], "cost_evidence": evidence},
        success=True,
        run=run,
        stage="CODE_REVIEW",
    )
    ledger = uow.budget_ledger.list_by_project("mini-me")
    assert len(ledger) == 1
    assert ledger[0].usage_identity == "provider-request-880-1"
    assert str(ledger[0].amount_usd) == "0.12"
    stored = uow.orchestration_external_actions.get_by_action_key(reservation["action_key"])
    assert stored.result_payload["review_result"]["settlement"]["status"] == "SETTLED"


@pytest.mark.asyncio
async def test_code_review_recovery_uses_real_producer_status_and_does_not_repeat_p1(tmp_path):
    coordinator = object.__new__(NativeOrchestrationCoordinator)
    calls = []
    responses = [
        SimpleNamespace(
            exit_code=0, timed_out=False, stdout=[], stderr=[],
            response_output='{"verdict":"READY_TO_MERGE","summary":"p1","findings":[]}',
            final_response_status="COMPLETE",
        ),
        SimpleNamespace(
            exit_code=1, timed_out=False, stdout=[], stderr=["provider rejected"],
            response_output="provider rejected before send", final_response_status="FAILED",
        ),
        SimpleNamespace(
            exit_code=0, timed_out=False, stdout=[], stderr=[],
            response_output='{"verdict":"READY_TO_MERGE","summary":"p2","findings":[]}',
            final_response_status="COMPLETE",
        ),
    ]

    async def run(**kwargs):
        calls.append(kwargs)
        return responses.pop(0)

    coordinator.agent_runner = SimpleNamespace(run=run)
    coordinator._configured_model = lambda *_args: "reviewer-model"
    coordinator._execution_is_successful = lambda result: result.exit_code == 0
    coordinator._configured_review_context_tokens = lambda *_args: 1000
    coordinator._code_review_input = AsyncMock(
        return_value=(
            "diff --git a/a b/a\n+one\n",
            {
                "changed_files": 1,
                "source_coverage_complete": True,
                "included_paths": ["a"],
                "coverage_manifest": NativeOrchestrationCoordinator._context_manifest({"paths": "a"}),
                "payload_manifest": NativeOrchestrationCoordinator._context_manifest({"diff": "one"}),
                "context_manifest": NativeOrchestrationCoordinator._context_manifest({"diff": "one"}),
            },
        )
    )
    coordinator._partition_review_diff = lambda *_args: (["partition-one", "partition-two"], None)
    budget_ctx = SimpleNamespace(
        budget=None, eligibility=None, provider_base_url=None, durable_reserver=None
    )
    coordinator._prepare_opencode_stage_budget_context = AsyncMock(
        side_effect=lambda uow, run, **_kwargs: (run, budget_ctx, None)
    )
    uow = InMemoryPersistenceUnitOfWork()
    run = SimpleNamespace(run_id="review-run-real-path", current_generation=3)

    first = await coordinator._run_code_review(
        tmp_path, "codex", "change", project_id="mini-me", candidate_sha="c" * 40,
        uow=uow, run=run, base_sha="b" * 40, dispatch_seed="attempt-1", review_round=0,
    )
    assert first["status"] == "provider_error"
    assert len(calls) == 2

    second = await coordinator._run_code_review(
        tmp_path, "codex", "change", project_id="mini-me", candidate_sha="c" * 40,
        uow=uow, run=run, base_sha="b" * 40, prior_review_input=first["review_input"],
        dispatch_seed="attempt-2", review_round=1,
    )
    assert second["status"] == "approved"
    assert len(calls) == 3  # P1 was adopted; only P2 ran again.


@pytest.mark.asyncio
async def test_proposal_context_manifest_reuses_unchanged_artifact(tmp_path):
    change = tmp_path / "openspec" / "changes" / "change"
    change.mkdir(parents=True)
    (change / "proposal.md").write_text("proposal", encoding="utf-8")
    (change / "design.md").write_text("design-v1", encoding="utf-8")
    (change / "tasks.md").write_text("tasks", encoding="utf-8")
    calls: list[dict] = []
    coordinator = _coordinator(calls)

    first = await coordinator._run_proposal_review(tmp_path, "codex", "change")
    (change / "design.md").write_text("design-v2", encoding="utf-8")
    second = await coordinator._run_proposal_review(
        tmp_path,
        "codex",
        "change",
        prior_review_record=dict(first),
    )

    assert second["review_input"]["context_mode"] == "incremental"
    prompt = calls[-1]["prompt_context"]
    assert "Proposal Artifacts: unchanged since the last complete review" in prompt
    assert "Design Artifacts:\ndesign-v2" in prompt
    assert second["review_input"]["context_manifest"]["total_bytes"] > 0
    assert second["review_input"]["executor_transport"] == "unknown"
    assert second["review_input"]["request_attribution"][0]["request_index"] == 1


@pytest.mark.asyncio
async def test_proposal_contract_change_forces_complete_context(tmp_path):
    change = tmp_path / "openspec" / "changes" / "change"
    change.mkdir(parents=True)
    (change / "proposal.md").write_text("proposal", encoding="utf-8")
    (change / "design.md").write_text("design-v1", encoding="utf-8")
    (change / "tasks.md").write_text("tasks", encoding="utf-8")
    (tmp_path / "AGENTS.md").write_text("rule-v1", encoding="utf-8")
    (tmp_path / "openspec").mkdir(exist_ok=True)
    (tmp_path / "openspec" / "config.yaml").write_text("config-v1", encoding="utf-8")
    calls: list[dict] = []
    coordinator = _coordinator(calls)
    first = await coordinator._run_proposal_review(tmp_path, "codex", "change")
    (tmp_path / "AGENTS.md").write_text("rule-v2", encoding="utf-8")
    (change / "design.md").write_text("design-v2", encoding="utf-8")

    second = await coordinator._run_proposal_review(
        tmp_path, "codex", "change", prior_review_record=dict(first)
    )

    assert second["review_input"]["context_mode"] == "complete"
    assert "Proposal Artifacts:\nproposal" in calls[-1]["prompt_context"]
    assert "Design Artifacts:\ndesign-v2" in calls[-1]["prompt_context"]


@pytest.mark.asyncio
async def test_code_review_uses_delta_only_after_verified_relation(tmp_path):
    calls: list[dict] = []
    coordinator = _coordinator(calls)
    git_calls: list[list[str]] = []

    async def git_run(_worktree, args):
        git_calls.append(list(args))
        if args[:3] == ["diff", "--name-only", "-z"]:
            return SimpleNamespace(returncode=0, stdout="src/a.py\0")
        if args[:3] == ["merge-base", "--is-ancestor", "candidate-1", "HEAD"]:
            return SimpleNamespace(returncode=0, stdout="")
        return SimpleNamespace(returncode=0, stdout="diff --git a/src/a.py b/src/a.py\n+new")

    coordinator._git_run = git_run
    first = await coordinator._run_code_review(
        tmp_path, "codex", "change", candidate_sha="candidate-1", base_sha="base"
    )
    second_input = dict(first["review_input"])
    second = await coordinator._run_code_review(
        tmp_path,
        "codex",
        "change",
        candidate_sha="candidate-2",
        base_sha="base",
        prior_findings=[{"path": "src/a.py", "summary": "prior finding"}],
        prior_review_input=second_input,
    )

    assert second["review_input"]["context_mode"] == "incremental"
    assert second["review_input"]["previous_candidate_sha"] == "candidate-1"
    assert second["review_input"]["request_attribution"][0]["partition_index"] == 1
    assert "prior finding" in calls[-1]["prompt_context"]
    payload_manifest = second["review_input"]["request_attribution"][0]["payload_manifest"]
    assert payload_manifest["categories"]["prompt"]["bytes"] == len(
        calls[-1]["prompt_context"].encode()
    )
    assert payload_manifest["categories"]["prompt"]["sha256"]
    assert any(
        args[:3] == ["diff", "--name-only", "-z"]
        and args[3] == "candidate-1..HEAD"
        for args in git_calls
    )


@pytest.mark.asyncio
async def test_code_review_falls_back_to_complete_when_contract_is_uncertain(tmp_path):
    calls: list[dict] = []
    coordinator = _coordinator(calls)
    git_calls: list[list[str]] = []

    async def git_run(_worktree, args):
        git_calls.append(list(args))
        if args[:3] == ["diff", "--name-only", "-z"]:
            return SimpleNamespace(returncode=0, stdout="src/a.py\0")
        return SimpleNamespace(returncode=0, stdout="diff --git a/src/a.py b/src/a.py\n+new")

    coordinator._git_run = git_run
    first = await coordinator._run_code_review(
        tmp_path, "codex", "change", candidate_sha="candidate-1", base_sha="base"
    )
    prior = dict(first["review_input"])
    prior["review_contract_hash"] = "not-the-same-contract"
    second = await coordinator._run_code_review(
        tmp_path,
        "codex",
        "change",
        candidate_sha="candidate-2",
        base_sha="base",
        prior_review_input=prior,
    )

    assert second["review_input"]["context_mode"] == "complete"
    assert second["review_input"]["previous_candidate_sha"] is None
    assert any(
        args[:3] == ["diff", "--name-only", "-z"] and args[3] == "base..HEAD"
        for args in git_calls
    )


@pytest.mark.asyncio
async def test_code_review_fails_closed_when_git_cannot_prove_coverage(tmp_path):
    calls: list[dict] = []
    coordinator = _coordinator(calls)

    async def git_run(_worktree, _args):
        return SimpleNamespace(returncode=1, stdout="", stderr="git failure")

    coordinator._git_run = git_run
    result = await coordinator._run_code_review(
        tmp_path, "codex", "change", candidate_sha="candidate-1", base_sha="base"
    )

    assert result["status"] == "coverage_incomplete"
    assert result["review_input"]["source_coverage_complete"] is False
    assert calls == []


@pytest.mark.asyncio
async def test_code_review_fails_closed_when_main_base_cannot_be_resolved(tmp_path):
    coordinator = _coordinator([])

    async def git_run(_worktree, args):
        if args[:2] == ["merge-base", "origin/main"]:
            return SimpleNamespace(returncode=1, stdout="", stderr="no base")
        raise AssertionError("diff must not run without a resolved base")

    coordinator._git_run = git_run
    result = await coordinator._run_code_review(
        tmp_path, "codex", "change", candidate_sha="candidate-1", base_sha="main"
    )

    assert result["status"] == "coverage_incomplete"
    assert "origin/main" in result["error"]


def test_context_manifest_contains_only_sizes_and_hashes():
    manifest = NativeOrchestrationCoordinator._context_manifest(
        {"issue": "private issue text", "diff": b"changed code"}
    )
    assert manifest["version"] == 1
    assert manifest["total_bytes"] > 0
    assert set(manifest["categories"]["issue"]) == {"bytes", "sha256"}
    assert "private issue text" not in str(manifest)


def test_provider_usage_preserves_cache_breakdown_and_unknown_cost():
    usage = extract_execution_usage(
        [
            '{"id":"gen-1","usage":{"prompt_tokens":100,"completion_tokens":20,"total_tokens":120,"prompt_tokens_details":{"cached_tokens":40,"cache_creation_input_tokens":15}}}'
        ],
        provider="deepseek",
        model="model",
    )
    assert usage["input_tokens"] == 100
    assert usage["cache_read_input_tokens"] == 40
    assert usage["cache_creation_input_tokens"] == 15
    assert usage["cache_miss_input_tokens"] is None
    assert usage["observed_cost_usd"] is None

    cache = OpenCodeBudgetGateway._cache_usage(
        {
            "prompt_tokens_details": {"cached_tokens": 8},
            "input_tokens_details": {"cache_creation_input_tokens": 3},
        }
    )
    assert cache == {
        "cache_read_input_tokens": 8,
        "cache_creation_input_tokens": 3,
        "cache_miss_input_tokens": None,
    }

    direct = OpenCodeBudgetGateway._cache_usage(
        {"cache_hit_tokens": 6, "cache_miss_tokens": 9}
    )
    assert direct["cache_read_input_tokens"] == 6
    assert direct["cache_miss_input_tokens"] == 9


def test_gateway_requires_terminal_stream_before_trusting_usage():
    assert OpenCodeBudgetGateway._terminal_observed(
        b'data: {"id":"gen-1","usage":{"prompt_tokens":10}}\n'
    ) is False
    assert OpenCodeBudgetGateway._terminal_observed(
        b'data: {"id":"gen-1","choices":[{"finish_reason":"stop"}]}\n'
    ) is True
    assert OpenCodeBudgetGateway._terminal_observed(b'data: [DONE]\n') is True

    gateway = object.__new__(OpenCodeBudgetGateway)
    gateway._observed_generations = {}
    gateway._unidentified_usage_seq = 0
    gateway._record_provider_usage(
        b'data: {"id":"gen-1","usage":{"prompt_tokens":10,"cache_hit_tokens":6,"cache_miss_tokens":4}}\n'
        b'data: [DONE]\n'
    )
    first = gateway.observed_usage_lines()
    assert len(first) == 1
    assert '"terminal_observed":true' in first[0]
    assert '"cache_read_input_tokens":6' in first[0]
    assert '"cache_miss_input_tokens":4' in first[0]

    gateway._record_provider_usage(
        b'data: {"id":"gen-1","usage":{"prompt_tokens":10,"cache_hit_tokens":6,"cache_miss_tokens":4}}\n'
    )
    assert len(gateway.observed_usage_lines()) == 1
    assert '"usage_missing":true' in gateway.observed_usage_lines()[0]
