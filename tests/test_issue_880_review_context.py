from __future__ import annotations

from types import SimpleNamespace
import pytest

from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator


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


def test_context_manifest_contains_only_sizes_and_hashes():
    manifest = NativeOrchestrationCoordinator._context_manifest(
        {"issue": "private issue text", "diff": b"changed code"}
    )
    assert manifest["version"] == 1
    assert manifest["total_bytes"] > 0
    assert set(manifest["categories"]["issue"]) == {"bytes", "sha256"}
    assert "private issue text" not in str(manifest)
