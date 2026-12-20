"""Unit test for committing tracked files that also match .gitignore."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator


@pytest.mark.asyncio
async def test_commit_candidate_changes_stages_tracked_file_matching_gitignore(
    tmp_path: Path,
) -> None:
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )

    report = tmp_path / "playwright-report" / "index.html"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("<html>old</html>", encoding="utf-8")
    (tmp_path / ".gitignore").write_text("playwright-report/\n", encoding="utf-8")

    subprocess.run(["git", "add", "-f", "playwright-report/index.html", ".gitignore"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=tmp_path, check=True, capture_output=True)

    # Simulate Playwright modifying the tracked report file plus a new code file.
    report.write_text("<html>new</html>", encoding="utf-8")
    (tmp_path / "logo.svg").write_text("<svg/>", encoding="utf-8")

    coordinator = NativeOrchestrationCoordinator(
        uow_factory=MagicMock(),
        github_adapter=None,
        worktree_manager=MagicMock(),
        agent_runner=MagicMock(),
    )

    await coordinator._ensure_candidate_commit(tmp_path, 26)

    status = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
    assert status.stdout.strip() == ""
