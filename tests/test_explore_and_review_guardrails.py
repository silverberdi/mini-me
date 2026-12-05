from pathlib import Path
from unittest.mock import MagicMock

import pytest

from minime.services.agent_runner import AgentExecutionResult
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator


class _CapturingRunner:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    def resolve_workflow(self, *, worktree_path: Path, provider: str, operation: str, change_name: str):
        wf = MagicMock()
        wf.operation = operation
        wf.dispatch_command = f"/opsx-{operation} {change_name}"
        wf.workflow_sha256 = "sha"
        return wf

    def _profile_for(self, role: str, provider: str):
        return None

    async def run(self, **kwargs):
        self.prompts.append(kwargs.get("prompt_context", ""))
        return AgentExecutionResult(
            exit_code=0,
            stdout='{"verdict": "READY_TO_MERGE", "summary": "ok", "findings": []}',
            stderr="",
            timed_out=False,
            duration_ms=10,
            final_response_status="COMPLETE",
        )


@pytest.mark.asyncio
async def test_explore_and_review_prompts_enforce_scope_and_no_live_prod_checks(tmp_path: Path):
    runner = _CapturingRunner()
    coord = NativeOrchestrationCoordinator(
        uow_factory=lambda: MagicMock(),
        github_adapter=MagicMock(),
        worktree_manager=MagicMock(),
        agent_runner=runner,
    )

    await coord._run_explore(
        worktree_path=tmp_path,
        provider="codex",
        issue_number=1,
        issue_title="Test",
        issue_body="Body",
    )
    await coord._run_proposal_review(
        worktree_path=tmp_path,
        provider="deepseek",
        change_name="test-change",
    )

    assert "internal contradictions" in runner.prompts[0]
    assert "HUMAN_REQUIRED" in runner.prompts[0]
    assert "NEVER emit findings requiring live verification against public production URLs before merge" in runner.prompts[1]


def test_parse_explore_human_payload_prefers_json_and_preserves_original_question():
    output = (
        "HUMAN_REQUIRED\n\n"
        "- No hay cambios activos; el worktree está limpio.\n\n"
        '```json\n'
        '{"question":"Verifiable consent mechanism and age rules?",'
        '"question_es":"¿Qué mecanismo verificable de consentimiento y reglas de edad aplica?",'
        '"options":["Email + micro-payment","Parent ID check"],'
        '"options_es":["Correo + micropago","Verificación de documento"]}\n'
        '```'
    )
    parsed = NativeOrchestrationCoordinator._parse_explore_human_payload(output, 0)
    assert parsed == {
        "question": "Verifiable consent mechanism and age rules?",
        "question_es": "¿Qué mecanismo verificable de consentimiento y reglas de edad aplica?",
        "options": ["Email + micro-payment", "Parent ID check"],
        "options_es": ["Correo + micropago", "Verificación de documento"],
    }


def test_parse_explore_human_payload_does_not_capture_status_bullets_as_options():
    output = (
        "HUMAN_REQUIRED\n\n"
        "- No hay cambios activos; el worktree está limpio.\n"
        "- A2, A3 y A4 están disponibles localmente.\n\n"
        "Pregunta original: «Mecanismo verificable de consentimiento y reglas de edad/jurisdicción».\n"
    )
    parsed = NativeOrchestrationCoordinator._parse_explore_human_payload(output, 0)
    assert parsed is not None
    assert parsed["question"] == "Mecanismo verificable de consentimiento y reglas de edad/jurisdicción"
    assert parsed["options"] == []


def test_parse_explore_human_payload_fails_closed_without_real_question():
    output = "HUMAN_REQUIRED\n\n- El worktree está limpio.\n"
    assert NativeOrchestrationCoordinator._parse_explore_human_payload(output, 0) is None
