"""Unit tests for Change-scoped initial E2E policy (Ref #736)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from minime.services.candidate_test_resolver import (
    CandidateTestResolver,
    CandidateTestStrategyKind,
)
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator


def _write_tasks_md(tmp_path: Path, change_name: str, body: str) -> Path:
    change_dir = tmp_path / "openspec" / "changes" / change_name
    change_dir.mkdir(parents=True, exist_ok=True)
    tasks_path = change_dir / "tasks.md"
    tasks_path.write_text(body, encoding="utf-8")
    return tasks_path


def test_validate_tasks_md_scope_rejects_unscoped_suites(tmp_path: Path) -> None:
    change = "issue-736-test"
    _write_tasks_md(
        tmp_path,
        change,
        "\n".join(
            [
                "# Tasks",
                "- [ ] 3.1 Ejecutar npm run test",
                "- [ ] 3.2 Ejecutar npm run test:e2e",
                "- [ ] 3.3 Ejecutar npm test",
                "- [ ] 3.4 Ejecutar pytest -q",
                "- [ ] 3.5 Ejecutar npx playwright test",
            ]
        ),
    )

    err = NativeOrchestrationCoordinator._validate_tasks_md_scope(tmp_path, change)

    assert err is not None
    assert "npm run test" in err
    assert "npm run test:e2e" in err
    assert "npm test" in err
    assert "pytest" in err
    assert "npx playwright test" in err


def test_validate_tasks_md_scope_accepts_scoped_commands(tmp_path: Path) -> None:
    change = "issue-736-test"
    _write_tasks_md(
        tmp_path,
        change,
        "\n".join(
            [
                "# Tasks",
                "- [ ] 1.1 Conectar soporte en npm run test:e2e:staging",
                "- [ ] 3.1 Ejecutar npm --prefix frontend run test:e2e -- tests/request-254.spec.ts",
                "- [ ] 3.2 Ejecutar npm run test -- tests/request-254-footer.test.js",
                "- [ ] 3.3 Ejecutar node --test tests/request-254-footer.test.js",
                "- [ ] 3.4 Ejecutar .venv/bin/pytest tests/test_change_scoped_e2e_policy.py -q",
                "- [ ] 3.5 Ejecutar npx playwright test tests/request-254.spec.ts",
            ]
        ),
    )

    err = NativeOrchestrationCoordinator._validate_tasks_md_scope(tmp_path, change)

    assert err is None


def test_candidate_test_resolver_scopes_root_playwright_specs(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text(
        json.dumps({"scripts": {"test": "node --test", "test:e2e": "playwright test"}}),
        encoding="utf-8",
    )
    spec = tmp_path / "tests" / "feature-736.spec.ts"
    spec.parent.mkdir(parents=True, exist_ok=True)
    spec.write_text("// spec", encoding="utf-8")

    plan = CandidateTestResolver.resolve(
        tmp_path,
        {"src/app.ts", "tests/feature-736.spec.ts"},
    )

    assert plan.is_executable is True
    assert plan.kind == CandidateTestStrategyKind.NODE_ROOT
    assert plan.command == ["npm", "run", "test:e2e", "--", "tests/feature-736.spec.ts"]
    assert plan.selected_tests == ["tests/feature-736.spec.ts"]


def test_candidate_test_resolver_scopes_node_unit_tests_over_playwright(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text(
        json.dumps({"scripts": {"test": "node --test", "test:e2e": "playwright test"}}),
        encoding="utf-8",
    )
    unit = tmp_path / "tests" / "request-254-footer.test.js"
    unit.parent.mkdir(parents=True, exist_ok=True)
    unit.write_text("// unit test", encoding="utf-8")

    plan = CandidateTestResolver.resolve(
        tmp_path,
        {"public/index.html", "tests/request-254-footer.test.js"},
    )

    assert plan.is_executable is True
    assert plan.kind == CandidateTestStrategyKind.NODE_ROOT
    assert plan.command == ["npm", "run", "test", "--", "tests/request-254-footer.test.js"]
    assert plan.selected_tests == ["tests/request-254-footer.test.js"]


def test_candidate_test_resolver_scopes_monorepo_frontend_specs(tmp_path: Path) -> None:
    (tmp_path / "frontend").mkdir(parents=True, exist_ok=True)
    (tmp_path / "frontend" / "package.json").write_text(
        json.dumps({"scripts": {"test:e2e": "playwright test"}}),
        encoding="utf-8",
    )
    spec = tmp_path / "frontend" / "tests" / "ui.spec.ts"
    spec.parent.mkdir(parents=True, exist_ok=True)
    spec.write_text("// spec", encoding="utf-8")

    plan = CandidateTestResolver.resolve(
        tmp_path,
        {"frontend/src/App.tsx", "frontend/tests/ui.spec.ts"},
    )

    assert plan.is_executable is True
    assert plan.kind == CandidateTestStrategyKind.NODE_SUBDIRECTORY
    assert plan.command == ["npm", "--prefix", "frontend", "run", "test:e2e", "--", "tests/ui.spec.ts"]
    assert plan.selected_tests == ["tests/ui.spec.ts"]


def test_candidate_test_resolver_preserves_project_checks_precedence(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text(
        json.dumps({"scripts": {"test:e2e": "playwright test"}}),
        encoding="utf-8",
    )
    spec = tmp_path / "tests" / "feature.spec.ts"
    spec.parent.mkdir(parents=True, exist_ok=True)
    spec.write_text("// spec", encoding="utf-8")
    custom = [{"name": "custom", "command": ["echo", "ok"]}]

    plan = CandidateTestResolver.resolve(
        tmp_path,
        {"tests/feature.spec.ts"},
        project_checks=custom,
    )

    assert plan.kind == CandidateTestStrategyKind.PROJECT_CHECKS
    assert plan.custom_checks == custom


@pytest.mark.asyncio
async def test_propose_apply_verify_prompts_enforce_change_scoped_e2e(tmp_path: Path) -> None:
    captured_prompts: list[str] = []

    async def fake_run(**kwargs):
        captured_prompts.append(kwargs["prompt_context"])
        return SimpleNamespace(
            exit_code=0,
            timed_out=False,
            preflight_error=None,
            environment_error=False,
            final_response_status="COMPLETE",
            response_output='{"verdict":"READY_TO_MERGE","summary":"ok","findings":[]}',
            workflow_handoff=SimpleNamespace(
                status="COMPLETE",
                summary="done",
                summary_es="listo",
                pending=(),
                pending_es=(),
                options=(),
                options_es=(),
            ),
            cost_usd=0.0,
            usage={},
        )

    agent_runner = MagicMock()
    agent_runner.resolve_workflow.return_value = SimpleNamespace(
        dispatch_command="/opsx-propose",
        provider="codex",
    )
    agent_runner.run = AsyncMock(side_effect=fake_run)

    openspec_adapter = MagicMock()
    openspec_adapter.planning_status.return_value = {"status": "PASS", "pending": []}

    coordinator = NativeOrchestrationCoordinator(
        uow_factory=MagicMock(),
        github_adapter=None,
        worktree_manager=MagicMock(),
        agent_runner=agent_runner,
        openspec_adapter=openspec_adapter,
    )
    coordinator._git_run = AsyncMock(return_value=SimpleNamespace(stdout=""))
    coordinator._run_automated_tests = AsyncMock(return_value=(True, "ok"))

    _write_tasks_md(tmp_path, "issue-736-test", "- [x] 1.1 Done\n")

    await coordinator._run_propose(
        tmp_path,
        "codex",
        "issue-736-test",
        736,
        "Issue 736",
        "Body",
    )
    await coordinator._run_apply(tmp_path, "codex", "issue-736-test")
    await coordinator._run_verify(tmp_path, "codex", "issue-736-test", candidate_sha="abc123")

    propose_prompt, apply_prompt, verify_prompt = captured_prompts
    assert "NEVER declare unscoped repository-wide test suites" in propose_prompt
    assert "scoped strictly to what was requested in this Change" in apply_prompt
    assert "do NOT run full-repository regression suites" in apply_prompt
    assert "scoped strictly to what was requested in this Change" in verify_prompt
    assert "do NOT run full-repository regression suites" in verify_prompt


def test_agents_md_and_openspec_config_align_with_general_scoped_e2e_rule() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    agents_text = (repo_root / "AGENTS.md").read_text(encoding="utf-8")
    config_text = (repo_root / "openspec" / "config.yaml").read_text(encoding="utf-8")

    assert "Changes verticales acotados" not in agents_text
    assert "toda E2E inicial de implementación" in agents_text
    assert "toda E2E inicial de implementación" in config_text
