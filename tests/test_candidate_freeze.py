"""Tests for candidate freeze and git boundary handling in NativeOrchestrationCoordinator."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from minime.services.orchestration_coordinator import (
    GitOperationError,
    NativeOrchestrationCoordinator,
)


def _init_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True)


def _make_coordinator() -> NativeOrchestrationCoordinator:
    return NativeOrchestrationCoordinator(
        uow_factory=lambda: None,
        github_adapter=SimpleNamespace(),
        worktree_manager=SimpleNamespace(),
        agent_runner=SimpleNamespace(),
    )


@pytest.mark.asyncio
async def test_ensure_candidate_commit_unstages_pre_staged_changes_and_blocks_unsafe(
    tmp_path: Path,
) -> None:
    candidate = tmp_path / "candidate"
    _init_repo(candidate)
    source = candidate / "src" / "app.py"
    source.parent.mkdir()
    source.write_text("answer = 1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(candidate), "add", "src/app.py"], check=True)
    subprocess.run(["git", "-C", str(candidate), "commit", "-qm", "seed candidate"], check=True)

    coordinator = _make_coordinator()

    # Pre-staged safe change is unstaged and committed cleanly.
    source.write_text("answer = 2\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(candidate), "add", "src/app.py"], check=True)
    await coordinator._ensure_candidate_commit(candidate, 461)
    assert source.read_text(encoding="utf-8") == "answer = 2\n"
    status = subprocess.run(
        ["git", "-C", str(candidate), "status", "--porcelain", "--untracked-files=all"],
        check=True,
        capture_output=True,
        text=True,
    )
    assert status.stdout.strip() == ""

    # Pre-staged unsafe path still fails closed after unstaging.
    env_file = candidate / ".env"
    env_file.write_text("SECRET=1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(candidate), "add", ".env"], check=True)
    with pytest.raises(GitOperationError, match="sensitive or local-state paths"):
        await coordinator._ensure_candidate_commit(candidate, 461)


@pytest.mark.asyncio
async def test_ensure_candidate_commit_check_ignore_uses_no_index(tmp_path: Path) -> None:
    candidate = tmp_path / "candidate"
    _init_repo(candidate)
    tracked_ignored = candidate / ".agent" / "skill.md"
    tracked_ignored.parent.mkdir(parents=True)
    tracked_ignored.write_text("v1\n", encoding="utf-8")
    (candidate / ".gitignore").write_text(".agent/\n", encoding="utf-8")
    subprocess.run(
        ["git", "-C", str(candidate), "add", "-f", ".agent/skill.md", ".gitignore"],
        check=True,
    )
    subprocess.run(["git", "-C", str(candidate), "commit", "-qm", "seed"], check=True)

    # Modify tracked-but-gitignored file; check-ignore --no-index must filter it
    # so git add -A does not fail with exit code 1.
    tracked_ignored.write_text("v2\n", encoding="utf-8")
    coordinator = _make_coordinator()
    await coordinator._ensure_candidate_commit(candidate, 462)


@pytest.mark.asyncio
async def test_ensure_candidate_commit_removes_untracked_bytecode_from_test_runner(
    tmp_path: Path,
) -> None:
    candidate = tmp_path / "candidate"
    _init_repo(candidate)
    source = candidate / "app.py"
    source.write_text("answer = 1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(candidate), "add", "app.py"], check=True)
    subprocess.run(["git", "-C", str(candidate), "commit", "-qm", "seed"], check=True)
    source.write_text("answer = 2\n", encoding="utf-8")
    cache = candidate / "__pycache__"
    cache.mkdir()
    (cache / "app.cpython-312.pyc").write_bytes(b"generated")

    await _make_coordinator()._ensure_candidate_commit(candidate, 463)

    assert not cache.exists()
    status = subprocess.run(
        ["git", "-C", str(candidate), "status", "--porcelain", "--untracked-files=all"],
        check=True,
        capture_output=True,
        text=True,
    )
    assert status.stdout.strip() == ""


@pytest.mark.asyncio
async def test_remove_untracked_bytecode_cleans_verify_artifacts(tmp_path: Path) -> None:
    candidate = tmp_path / "candidate"
    _init_repo(candidate)
    source = candidate / "app.py"
    source.write_text("answer = 1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(candidate), "add", "app.py"], check=True)
    subprocess.run(["git", "-C", str(candidate), "commit", "-qm", "seed"], check=True)
    cache = candidate / "__pycache__"
    cache.mkdir()
    (cache / "app.cpython-312.pyc").write_bytes(b"generated")

    await _make_coordinator()._remove_untracked_bytecode(candidate)

    assert not cache.exists()
