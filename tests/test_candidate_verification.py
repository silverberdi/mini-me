"""Focused candidate verification tests for offline migration validation."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from minime.domain.enums import EvidenceDiagnosticStatus, ExternalOutcome
from minime.services.agent_confinement import AgentProcessConfinement
from minime.services.checks_runner import ChecksRunner


def test_migration_changeset_detection_normalizes_positive_and_negative_paths():
    paths, error = ChecksRunner._normalize_changed_paths(
        ["./alembic\\versions\\new_revision.py", "src/service.py", "alembic/versions/old.py"]
    )

    assert error is None
    assert ChecksRunner._migration_paths(paths) == [
        "alembic/versions/new_revision.py",
        "alembic/versions/old.py",
    ]
    assert ChecksRunner._migration_paths(["alembic/README.md", "src/alembic/versions/no.py"]) == []


def test_ambiguous_changeset_path_fails_closed():
    paths, error = ChecksRunner._normalize_changed_paths(["../alembic/versions/bad.py"])

    assert paths == []
    assert error is not None


class _FakeProcess:
    pid = 12345

    def __init__(self, exit_code: int, output: bytes):
        self.returncode = exit_code
        self._output = output

    async def communicate(self):
        return self._output, b""


@pytest.mark.asyncio
async def test_migration_gate_invokes_exact_command_and_records_evidence(monkeypatch, tmp_path: Path):
    commands: list[str] = []

    monkeypatch.setattr(AgentProcessConfinement, "is_confinement_available", lambda self: True)
    monkeypatch.setattr(
        AgentProcessConfinement,
        "validate_command_preflight",
        lambda self, cwd: SimpleNamespace(outcome=ExternalOutcome.SUCCESS, error_message=None),
    )
    monkeypatch.setattr(
        AgentProcessConfinement,
        "wrap_command",
        lambda self, command, **kwargs: (commands.append(command) or ["alembic", "upgrade", "head", "--sql"]),
    )

    async def fake_create_subprocess(*args, **kwargs):
        return _FakeProcess(0, b"CREATE TABLE compatible;")

    monkeypatch.setattr("asyncio.create_subprocess_exec", fake_create_subprocess)

    result = await ChecksRunner().run(
        job_id="job-migration",
        checks=[{"name": "later", "command": "echo later"}],
        worktree_path=tmp_path,
        candidate_sha="candidate-sha",
        changed_paths=["alembic/versions/compatible.py"],
    )

    assert commands == ["alembic upgrade head --sql", "echo later"]
    assert result.passed is True
    migration = result.results[0]
    assert migration.check_name == ChecksRunner.ALEMBIC_CHECK_NAME
    assert migration.command == ChecksRunner.ALEMBIC_CHECK_COMMAND
    assert migration.exit_code == 0
    assert migration.candidate_sha == "candidate-sha"
    assert "CREATE TABLE compatible" in migration.output_snippet


@pytest.mark.asyncio
async def test_incompatible_migration_blocks_later_checks_and_preserves_diagnostic(
    monkeypatch, tmp_path: Path
):
    commands: list[str] = []
    monkeypatch.setattr(AgentProcessConfinement, "is_confinement_available", lambda self: True)
    monkeypatch.setattr(
        AgentProcessConfinement,
        "validate_command_preflight",
        lambda self, cwd: SimpleNamespace(outcome=ExternalOutcome.SUCCESS, error_message=None),
    )
    monkeypatch.setattr(
        AgentProcessConfinement,
        "wrap_command",
        lambda self, command, **kwargs: (commands.append(command) or ["alembic", "upgrade", "head", "--sql"]),
    )

    async def fake_create_subprocess(*args, **kwargs):
        return _FakeProcess(1, b"sqlalchemy.exc.InvalidRequestError: active connection required")

    monkeypatch.setattr("asyncio.create_subprocess_exec", fake_create_subprocess)

    result = await ChecksRunner().run(
        job_id="job-incompatible",
        checks=[{"name": "must-not-run", "command": "echo later"}],
        worktree_path=tmp_path,
        candidate_sha="candidate-sha",
        changed_paths=["alembic/versions/incompatible.py"],
    )

    assert result.passed is False
    assert commands == ["alembic upgrade head --sql"]
    assert [item.check_name for item in result.results] == [ChecksRunner.ALEMBIC_CHECK_NAME]
    assert result.results[0].exit_code == 1
    assert "active connection required" in result.results[0].output_snippet
    assert result.diagnostics[0].diagnostic_status == EvidenceDiagnosticStatus.FAIL
    assert "alembic upgrade head --sql" in result.diagnostics[0].reason


@pytest.mark.asyncio
async def test_non_migration_candidate_does_not_invoke_alembic(monkeypatch, tmp_path: Path):
    commands: list[str] = []
    monkeypatch.setattr(AgentProcessConfinement, "is_confinement_available", lambda self: True)
    monkeypatch.setattr(
        AgentProcessConfinement,
        "validate_command_preflight",
        lambda self, cwd: SimpleNamespace(outcome=ExternalOutcome.SUCCESS, error_message=None),
    )
    monkeypatch.setattr(
        AgentProcessConfinement,
        "wrap_command",
        lambda self, command, **kwargs: (commands.append(command) or ["check"]),
    )

    async def fake_create_subprocess(*args, **kwargs):
        return _FakeProcess(0, b"ok")

    monkeypatch.setattr("asyncio.create_subprocess_exec", fake_create_subprocess)
    result = await ChecksRunner().run(
        job_id="job-no-migration",
        checks=[{"name": "normal", "command": "echo normal"}],
        worktree_path=tmp_path,
        candidate_sha="candidate-sha",
        changed_paths=["src/service.py"],
    )

    assert result.passed is True
    assert commands == ["echo normal"]
    assert all("alembic" not in command for command in commands)
