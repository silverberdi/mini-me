from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

from minime.adapters.openspec import OpenSpecAdapter


def _workspace(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / ".agents/skills/openspec-propose").mkdir(parents=True)
    (root / ".agents/skills/openspec-propose/SKILL.md").write_text("official\n")
    (root / "openspec").mkdir()
    (root / "openspec/config.yaml").write_text("schema: spec-driven\n")
    (root / "AGENTS.md").write_text("keep\n")
    return root


def test_official_update_preview_is_dry_run_and_preserves_workspace(monkeypatch, tmp_path: Path):
    root = _workspace(tmp_path)
    before = (root / ".agents/skills/openspec-propose/SKILL.md").read_bytes()
    commands: list[list[str]] = []

    def run(command, **kwargs):
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps({"changes": []}), stderr="")

    monkeypatch.setattr("minime.adapters.openspec.subprocess.run", run)
    result = OpenSpecAdapter().preview_official_update(root)

    assert result["status"] == "PASS"
    assert result["workspace_unchanged"] is True
    assert "--dry-run" in commands[0]
    assert "--force" not in commands[0]
    assert (root / ".agents/skills/openspec-propose/SKILL.md").read_bytes() == before


def test_official_update_preview_fails_if_provider_writes(monkeypatch, tmp_path: Path):
    root = _workspace(tmp_path)

    def run(command, **kwargs):
        (root / "AGENTS.md").write_text("mutated\n")
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps({"changes": []}), stderr="")

    monkeypatch.setattr("minime.adapters.openspec.subprocess.run", run)
    result = OpenSpecAdapter().preview_official_update(root)

    assert result["status"] == "FAIL"
    assert result["workspace_unchanged"] is False


def test_rollback_defers_when_run_is_active(tmp_path: Path):
    root = _workspace(tmp_path)
    target = root / "AGENTS.md"
    original = target.read_bytes()

    result = OpenSpecAdapter.rollback_verified_files(
        root,
        {"AGENTS.md": b"previous\n"},
        {"AGENTS.md": hashlib.sha256(original).hexdigest()},
        active_run=True,
    )

    assert result["status"] == "BLOCKED"
    assert target.read_bytes() == original


def test_rollback_blocks_on_concurrent_change_without_writing(tmp_path: Path):
    root = _workspace(tmp_path)
    target = root / "AGENTS.md"
    target.write_bytes(b"changed concurrently\n")

    result = OpenSpecAdapter.rollback_verified_files(
        root,
        {"AGENTS.md": b"previous\n"},
        {"AGENTS.md": hashlib.sha256(b"original\n").hexdigest()},
    )

    assert result["status"] == "BLOCKED"
    assert target.read_bytes() == b"changed concurrently\n"


def test_rollback_restores_hash_verified_predecessor(tmp_path: Path):
    root = _workspace(tmp_path)
    target = root / "AGENTS.md"
    current = target.read_bytes()

    result = OpenSpecAdapter.rollback_verified_files(
        root,
        {"AGENTS.md": b"previous\n"},
        {"AGENTS.md": hashlib.sha256(current).hexdigest()},
    )

    assert result["status"] == "PASS"
    assert target.read_bytes() == b"previous\n"


def test_pending_preparation_is_durable_without_external_effects(in_memory_uow):
    from minime.domain.models import Project
    from minime.services.project_onboarding_service import ProjectOnboardingService

    project = Project(project_id="pending", display_name="Pending", repository="example/pending")
    in_memory_uow.projects.save(project)
    in_memory_uow.commit()

    result = ProjectOnboardingService(in_memory_uow).set_openspec_preparation(
        "pending", "pending"
    )

    assert result["effects"] == []
    saved = in_memory_uow.projects.get_by_id("pending")
    assert saved.onboarding_checkpoint["preparation"]["disposition"] == "PENDING"
    assert saved.onboarding_status.value == "CONFIGURED"
