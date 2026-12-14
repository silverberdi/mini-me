"""Tests for Issue #683: optional project test environment & post-PR1 E2E gate."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from minime.domain.enums import (
    ExternalOutcome,
    ExternalReasonCode,
    HumanGate,
    OrchestrationStage,
    ProjectType,
    RetrySafety,
)
from minime.domain.models import (
    ExternalActionResult,
    OrchestrationRun,
    Project,
    ProjectAgentProfile,
    ProjectConfigurationInput,
    ProjectConfigurationPatch,
    ProjectDeploymentPreview,
    ProjectExecutionPolicy,
    ProjectProviderConnection,
    utc_now,
)
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator
from minime.services.project_service import ProjectService


def _make_profiles() -> dict[str, ProjectAgentProfile]:
    return {
        "thinking": ProjectAgentProfile(agent_id="codex", provider_id="codex", harness_id="codex-cli", model_id="gpt-5.6-luna", effort="medium"),
        "execution": ProjectAgentProfile(agent_id="codex", provider_id="codex", harness_id="codex-cli", model_id="gpt-5.6-luna", effort="medium"),
        "independent_review": ProjectAgentProfile(agent_id="antigravity", provider_id="antigravity", harness_id="agy-cli", model_id="claude-sonnet-5-5-medium", effort="medium"),
        "fallback": ProjectAgentProfile(agent_id="codex", provider_id="codex", harness_id="codex-cli", model_id="gpt-5.6-luna", effort="medium"),
    }


def _make_connections() -> dict[str, ProjectProviderConnection]:
    return {
        "tickets": ProjectProviderConnection(provider_id="github", repository_url="https://github.com/Pilopia/multiplo", auth_mode="environment_app"),
        "git_pr": ProjectProviderConnection(provider_id="github", repository_url="https://github.com/Pilopia/multiplo", auth_mode="environment_app"),
    }


class _InMemoryProjectsRepo:
    def __init__(self, initial: Project | None = None) -> None:
        self._items: dict[str, Project] = {}
        if initial is not None:
            self._items[initial.project_id] = initial

    def get_by_id(self, project_id: str) -> Project | None:
        return self._items.get(project_id)

    def get_by_repository(self, repository: str) -> Project | None:
        return next((p for p in self._items.values() if p.repository == repository), None)

    def list_all(self) -> list[Project]:
        return list(self._items.values())

    def save(self, project: Project) -> Project:
        self._items[project.project_id] = project
        return project


class _InMemoryRunsRepo:
    def __init__(self, run: OrchestrationRun) -> None:
        self.run = run

    def save(self, run: OrchestrationRun) -> OrchestrationRun:
        self.run = run
        return run


def _make_uow(project: Project, run: OrchestrationRun | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        projects=_InMemoryProjectsRepo(project),
        orchestration_runs=_InMemoryRunsRepo(run) if run is not None else None,
        events=SimpleNamespace(save=MagicMock()),
        orchestration_stage_events=SimpleNamespace(save=MagicMock()),
        project_managed_repository_bindings=SimpleNamespace(get_by_project_id=MagicMock(return_value=None)),
        commit=MagicMock(),
        rollback=MagicMock(),
    )


def test_project_configuration_supports_optional_deployment_preview() -> None:
    cfg_default = ProjectConfigurationInput(
        project_id="proj-a",
        display_name="Proj A",
        project_type=ProjectType.BROWNFIELD,
        repository="owner/proj-a",
        provider_connections=_make_connections(),
        agent_profiles=_make_profiles(),
    )
    assert cfg_default.deployment_preview.enabled is False
    assert cfg_default.deployment_preview.e2e_check_name == "e2e-staging"

    cfg_enabled = ProjectConfigurationInput(
        project_id="multiplo",
        display_name="Múltiplo",
        project_type=ProjectType.BROWNFIELD,
        repository="Pilopia/multiplo",
        provider_connections=_make_connections(),
        agent_profiles=_make_profiles(),
        deployment_preview=ProjectDeploymentPreview(enabled=True, e2e_check_name="deploy-and-e2e"),
    )
    uow = _make_uow(
        Project(
            project_id="placeholder",
            display_name="Placeholder",
            repository="owner/placeholder",
        )
    )
    service = ProjectService(uow)
    created = service.create_configured_project(cfg_enabled, validate_grants=False)
    assert created.deployment_preview == {
        "enabled": True,
        "environment_name": "staging",
        "e2e_check_name": "deploy-and-e2e",
    }

    patch = ProjectConfigurationPatch(
        deployment_preview=ProjectDeploymentPreview(enabled=True, e2e_check_name=""),
    )
    updated = service.update_configuration("multiplo", patch)
    payload = service.public_project_payload(updated)
    assert payload["deployment_preview"] == {
        "enabled": True,
        "environment_name": "staging",
        "e2e_check_name": "e2e-staging",
    }


def _make_coordinator(github_adapter: Any, worktree_manager: Any | None = None) -> NativeOrchestrationCoordinator:
    return NativeOrchestrationCoordinator(
        uow_factory=MagicMock(),
        github_adapter=github_adapter,
        worktree_manager=worktree_manager or MagicMock(),
        agent_runner=MagicMock(),
    )


def _make_project(enabled: bool, *, check_name: str = "e2e-staging", max_correction_attempts: int = 1) -> Project:
    return Project(
        project_id="multiplo",
        display_name="Múltiplo",
        repository="Pilopia/multiplo",
        execution_policy=ProjectExecutionPolicy(max_correction_attempts=max_correction_attempts).model_dump(mode="json"),
        deployment_preview={"enabled": enabled, "environment_name": "staging", "e2e_check_name": check_name},
    )


def _make_run(merge_sha: str | None = "a" * 40, *, merged_at: str | None = None, attempts: int = 0) -> OrchestrationRun:
    stop_details: dict[str, Any] = {
        "pr1_number": 166,
        "pr1_url": "https://github.com/Pilopia/multiplo/pull/166",
        "candidate_sha": "b" * 40,
    }
    if merge_sha is not None:
        stop_details["pr1_merge_commit_sha"] = merge_sha
    if merged_at is not None:
        stop_details["pr1_merged_at"] = merged_at
    if attempts:
        stop_details["post_pr1_e2e_correction_attempts"] = attempts
    return OrchestrationRun(
        run_id="run-683",
        project_id="multiplo",
        change_name="issue-81-test",
        issue_number=81,
        base_sha="0" * 40,
        current_stage=OrchestrationStage.POST_PR1_E2E_PENDING,
        resumable_stage=OrchestrationStage.POST_PR1_E2E_PENDING,
        candidate_sha="b" * 40,
        stop_details=stop_details,
    )


def _check_result(
    *,
    head_sha: str,
    check_name: str,
    status: str,
    conclusion: str | None = None,
    html_url: str | None = "https://github.com/Pilopia/multiplo/actions/runs/123",
) -> ExternalActionResult:
    return ExternalActionResult(
        outcome=ExternalOutcome.SUCCESS,
        source_adapter="github_rest",
        retry_safety=RetrySafety.SAFE,
        data={
            "repository": "Pilopia/multiplo",
            "head_sha": head_sha,
            "check_name": check_name,
            "status": status,
            "conclusion": conclusion,
            "check_run_id": 999,
            "html_url": html_url,
        },
    )


@pytest.mark.asyncio
async def test_post_pr1_e2e_gate_pass_advances_to_pr1_merged() -> None:
    sha = "a" * 40
    project = _make_project(True, check_name="deploy-and-e2e")
    run = _make_run(sha, merged_at=utc_now().isoformat())
    uow = _make_uow(project, run)
    gh = MagicMock()
    gh.get_check_run_status = MagicMock(
        return_value=_check_result(head_sha=sha, check_name="deploy-and-e2e", status="completed", conclusion="success")
    )
    coordinator = _make_coordinator(gh)

    res = await coordinator._evaluate_post_pr1_e2e_gate(uow, run, repository="Pilopia/multiplo")
    assert res is None
    assert run.current_stage == OrchestrationStage.PR1_MERGED
    assert run.stop_details["post_pr1_e2e_evidence"]["conclusion"] == "success"
    assert run.stop_details["post_pr1_e2e_evidence"]["sha"] == sha
    assert run.stop_details["post_pr1_e2e_evidence"]["environment"] == "staging"


@pytest.mark.asyncio
async def test_post_pr1_e2e_gate_waits_while_in_progress_or_recently_missing() -> None:
    sha = "a" * 40
    project = _make_project(True)
    run = _make_run(sha, merged_at=utc_now().isoformat())
    uow = _make_uow(project, run)
    gh = MagicMock()
    gh.get_check_run_status = MagicMock(
        return_value=_check_result(head_sha=sha, check_name="e2e-staging", status="in_progress")
    )
    coordinator = _make_coordinator(gh)

    res = await coordinator._evaluate_post_pr1_e2e_gate(uow, run, repository="Pilopia/multiplo")
    assert res is not None
    assert res.status == "PAUSED"
    assert res.current_stage == OrchestrationStage.POST_PR1_E2E_PENDING
    assert run.human_gate is None


@pytest.mark.asyncio
async def test_post_pr1_e2e_gate_fail_returns_to_implementing_and_clears_merged_pr1() -> None:
    sha = "a" * 40
    project = _make_project(True, max_correction_attempts=1)
    run = _make_run(sha, merged_at=utc_now().isoformat())
    uow = _make_uow(project, run)
    gh = MagicMock()
    gh.get_check_run_status = MagicMock(
        return_value=_check_result(head_sha=sha, check_name="e2e-staging", status="completed", conclusion="failure")
    )
    wt = MagicMock()
    wt.remove_clean_worktree_path = AsyncMock(return_value=True)
    worktree_info = SimpleNamespace(path=Path("/tmp/wt-81"), branch_name="feat/issue-81")
    coordinator = _make_coordinator(gh, wt)

    res = await coordinator._evaluate_post_pr1_e2e_gate(
        uow, run, repository="Pilopia/multiplo", worktree_info=worktree_info
    )
    assert res is not None
    assert res.status == "RUNNING"
    assert res.current_stage == OrchestrationStage.IMPLEMENTING
    assert run.current_stage == OrchestrationStage.IMPLEMENTING
    assert run.candidate_sha is None
    assert "pr1_number" not in run.stop_details
    assert "pr1_merge_commit_sha" not in run.stop_details
    assert run.stop_details["post_pr1_e2e_correction_attempts"] == 1
    assert run.stop_details["pending_corrections"][0]["severity"] == "MAJOR"
    wt.remove_clean_worktree_path.assert_awaited_once()


@pytest.mark.asyncio
async def test_post_pr1_e2e_gate_blocks_fail_closed_on_exhausted_missing_or_sha_mismatch() -> None:
    sha = "a" * 40
    project = _make_project(True, max_correction_attempts=1)

    # 1) Exhausted retries
    run_exhausted = _make_run(sha, merged_at=utc_now().isoformat(), attempts=1)
    uow = _make_uow(project, run_exhausted)
    gh = MagicMock()
    gh.get_check_run_status = MagicMock(
        return_value=_check_result(head_sha=sha, check_name="e2e-staging", status="completed", conclusion="failure")
    )
    res1 = await _make_coordinator(gh)._evaluate_post_pr1_e2e_gate(uow, run_exhausted, repository="Pilopia/multiplo")
    assert res1 is not None and res1.status == "PAUSED"
    assert run_exhausted.human_gate == HumanGate.NEEDS_HUMAN
    assert run_exhausted.current_stage == OrchestrationStage.POST_PR1_E2E_PENDING

    # 2) Missing past grace window
    old_merged_at = (utc_now() - timedelta(minutes=10)).isoformat()
    run_missing = _make_run(sha, merged_at=old_merged_at)
    uow2 = _make_uow(project, run_missing)
    gh.get_check_run_status = MagicMock(
        return_value=_check_result(head_sha=sha, check_name="e2e-staging", status="missing", html_url=None)
    )
    res2 = await _make_coordinator(gh)._evaluate_post_pr1_e2e_gate(uow2, run_missing, repository="Pilopia/multiplo")
    assert res2 is not None and res2.status == "PAUSED"
    assert run_missing.human_gate == HumanGate.NEEDS_HUMAN

    # 3) SHA mismatch
    run_mismatch = _make_run(sha, merged_at=utc_now().isoformat())
    uow3 = _make_uow(project, run_mismatch)
    gh.get_check_run_status = MagicMock(
        return_value=_check_result(head_sha="c" * 40, check_name="e2e-staging", status="completed", conclusion="success")
    )
    res3 = await _make_coordinator(gh)._evaluate_post_pr1_e2e_gate(uow3, run_mismatch, repository="Pilopia/multiplo")
    assert res3 is not None and res3.status == "PAUSED"
    assert run_mismatch.human_gate == HumanGate.NEEDS_HUMAN
    assert run_mismatch.stop_details["post_pr1_e2e_evidence"]["status"] == "sha_mismatch"


@pytest.mark.asyncio
async def test_post_pr1_e2e_gate_skips_when_disabled() -> None:
    project = _make_project(False)
    run = _make_run("a" * 40)
    uow = _make_uow(project, run)
    gh = MagicMock()
    res = await _make_coordinator(gh)._evaluate_post_pr1_e2e_gate(uow, run, repository="Pilopia/multiplo")
    assert res is None
    assert run.current_stage == OrchestrationStage.PR1_MERGED
    gh.get_check_run_status.assert_not_called()


def test_build_issue_closure_comment_includes_staging_e2e_evidence_when_present() -> None:
    candidate_sha = "b" * 40
    merged_sha = "d" * 40
    comment = NativeOrchestrationCoordinator._build_issue_closure_comment(
        issue_number=692,
        pr1_number=693,
        pr1_url="https://github.com/silverberdi/mini-me/pull/693",
        pr2_number=694,
        pr2_url="https://github.com/silverberdi/mini-me/pull/694",
        change_name="issue-692-ui-e2e-staging-evidence",
        candidate_sha=candidate_sha,
        merged_sha=merged_sha,
        post_pr1_e2e_evidence={
            "sha": merged_sha,
            "check_name": "e2e-staging",
            "conclusion": "success",
            "url": "https://github.com/Pilopia/multiplo/actions/runs/49241383847/job/151488494661",
        },
    )
    assert f"- SHA candidato pre-merge: `{candidate_sha}`" in comment
    assert f"- SHA fusionado en main: `{merged_sha}`" in comment
    assert (
        f"Validación staging (`e2e-staging`): `success` para SHA `{merged_sha}` · Run ID `49241383847` "
        "(https://github.com/Pilopia/multiplo/actions/runs/49241383847/job/151488494661)"
    ) in comment


def test_build_issue_closure_comment_preserves_base_format_without_evidence() -> None:
    comment = NativeOrchestrationCoordinator._build_issue_closure_comment(
        issue_number=692,
        pr1_number=693,
        pr1_url="https://github.com/silverberdi/mini-me/pull/693",
        pr2_number=694,
        pr2_url="https://github.com/silverberdi/mini-me/pull/694",
        change_name="issue-692-ui-e2e-staging-evidence",
        post_pr1_e2e_evidence=None,
    )
    assert "Validación staging" not in comment
    assert "- Change OpenSpec: `issue-692-ui-e2e-staging-evidence` archivado." in comment


def test_minime_real_e2e_proof_skills_enforce_ui_and_staging_entrypoint() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    for rel in (".agent/skills/minime-real-e2e-proof/SKILL.md", ".agents/skills/minime-real-e2e-proof/SKILL.md"):
        text = (root / rel).read_text(encoding="utf-8")
        assert "npm run test:e2e:staging" in text
        assert "POST_PR1_E2E_PENDING" in text
        assert "NO sustituir acciones del usuario por llamadas internas" in text


@pytest.mark.asyncio
async def test_verify_staging_e2e_wiring_flags_unwired_and_accepts_wired(tmp_path: Path) -> None:
    import json
    from unittest.mock import AsyncMock, MagicMock

    coord = NativeOrchestrationCoordinator(
        uow_factory=MagicMock(),
        github_adapter=MagicMock(),
        worktree_manager=MagicMock(),
        agent_runner=MagicMock(),
    )
    pkg = tmp_path / "package.json"
    pkg.write_text(
        json.dumps(
            {
                "scripts": {
                    "test:e2e:staging": "node --test tests/staging-smoke-e2e.test.js",
                    "test:req148:e2e": "node --test tests/request-148-a04-e2e.test.js",
                }
            }
        ),
        encoding="utf-8",
    )
    coord._git_run = AsyncMock(
        return_value=SimpleNamespace(returncode=0, stdout="tests/request-148-a04-e2e.test.js\n")
    )
    unwired = await coord._verify_staging_e2e_wiring(tmp_path, "abc123")
    assert unwired == ["tests/request-148-a04-e2e.test.js"]

    pkg.write_text(
        json.dumps(
            {
                "scripts": {
                    "test:e2e:staging": "node --test tests/staging-smoke-e2e.test.js tests/request-148-a04-e2e.test.js",
                }
            }
        ),
        encoding="utf-8",
    )
    wired = await coord._verify_staging_e2e_wiring(tmp_path, "abc123")
    assert wired == []


def test_build_issue_closure_comment_includes_suite_summary_when_present() -> None:
    merged_sha = "d" * 40
    comment = NativeOrchestrationCoordinator._build_issue_closure_comment(
        issue_number=148,
        pr1_number=196,
        pr1_url="https://github.com/Pilopia/multiplo/pull/196",
        pr2_number=197,
        pr2_url="https://github.com/Pilopia/multiplo/pull/197",
        change_name="req-148",
        merged_sha=merged_sha,
        post_pr1_e2e_evidence={
            "sha": merged_sha,
            "check_name": "e2e-staging",
            "conclusion": "success",
            "suite_summary": "9/9 staging E2E specs passed",
            "url": "https://github.com/Pilopia/multiplo/actions/runs/123/job/456",
        },
    )
    assert "9/9 staging E2E specs passed" in comment
