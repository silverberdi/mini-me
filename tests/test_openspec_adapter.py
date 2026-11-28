import subprocess
from pathlib import Path

import pytest

from minime.adapters.openspec import OpenSpecAdapter


def test_prepare_change_uses_configured_schema_for_missing_change(monkeypatch, tmp_path: Path):
    (tmp_path / "openspec").mkdir()
    (tmp_path / "openspec" / "config.yaml").write_text("schema: custom-schema\n")
    calls = []

    def run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        change_dir = tmp_path / "openspec" / "changes" / "new-change"
        change_dir.mkdir(parents=True)
        (change_dir / ".openspec.yaml").write_text("schema: custom-schema\n")
        return subprocess.CompletedProcess(cmd, 0, stdout="created", stderr="")

    monkeypatch.setattr("minime.adapters.openspec.subprocess.run", run)
    result = OpenSpecAdapter().prepare_change("new-change", tmp_path)

    assert result["status"] == "CREATED"
    assert result["schema"] == "custom-schema"
    assert calls == [(
        ["openspec", "new", "change", "new-change", "--schema", "custom-schema"],
        {"cwd": str(tmp_path), "capture_output": True, "text": True, "check": False, "timeout": 60},
    )]


def test_prepare_change_falls_back_to_spec_driven(monkeypatch, tmp_path: Path):
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("minime.adapters.openspec.subprocess.run", run)
    result = OpenSpecAdapter().prepare_change("fallback-change", tmp_path)

    assert result["status"] == "CREATED"
    assert result["schema"] == "spec-driven"
    assert calls[0][-2:] == ["--schema", "spec-driven"]


def test_prepare_change_existing_is_idempotent_and_preserves_tree(monkeypatch, tmp_path: Path):
    change_dir = tmp_path / "openspec" / "changes" / "existing-change"
    change_dir.mkdir(parents=True)
    (change_dir / "proposal.md").write_text("original")

    def fail_if_called(*args, **kwargs):
        raise AssertionError("the official initializer must not run for an existing Change")

    monkeypatch.setattr("minime.adapters.openspec.subprocess.run", fail_if_called)
    result = OpenSpecAdapter().prepare_change("existing-change", tmp_path)

    assert result["status"] == "EXISTS"
    assert result["command"] == []
    assert (change_dir / "proposal.md").read_text() == "original"


@pytest.mark.parametrize("unsafe_name", ["../escape", "/absolute", "nested/change"])
def test_prepare_change_rejects_unsafe_path(monkeypatch, tmp_path: Path, unsafe_name: str):
    monkeypatch.setattr(
        "minime.adapters.openspec.subprocess.run",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("CLI must not run")),
    )
    result = OpenSpecAdapter().prepare_change(unsafe_name, tmp_path)
    assert result["status"] == "FAIL"
    assert "safe path segment" in result["stderr"]


def test_prepare_change_exposes_nonzero_cli_diagnostic(monkeypatch, tmp_path: Path):
    def run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 7, stdout="out", stderr="bad schema")

    monkeypatch.setattr("minime.adapters.openspec.subprocess.run", run)
    result = OpenSpecAdapter().prepare_change("broken-change", tmp_path)
    assert result["status"] == "FAIL"
    assert result["returncode"] == 7
    assert result["stderr"] == "bad schema"


def test_prepare_change_rejects_symlinked_openspec_root(tmp_path: Path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / "openspec").symlink_to(outside, target_is_directory=True)
    result = OpenSpecAdapter().prepare_change("unsafe-change", tmp_path)
    assert result["status"] == "FAIL"
    assert "symlink" in result["stderr"]


def test_official_openspec_complete_status(monkeypatch, tmp_path: Path):
    def run(cmd, **kwargs):
        return subprocess.CompletedProcess(
            cmd, 0,
            stdout='{"isPlanningComplete": true, "artifacts": []}',
            stderr="",
        )

    monkeypatch.setattr("minime.adapters.openspec.subprocess.run", run)
    assert OpenSpecAdapter().planning_status("example-change", tmp_path)["status"] == "PASS"


def test_missing_or_ambiguous_openspec_status_fails_closed(monkeypatch, tmp_path: Path):
    for body in ("", "{bad", '{"isPlanningComplete":"true"}'):
        monkeypatch.setattr(
            "minime.adapters.openspec.subprocess.run",
            lambda cmd, **kwargs: subprocess.CompletedProcess(cmd, 0, stdout=body, stderr=""),
        )
        assert OpenSpecAdapter().planning_status("example-change", tmp_path)["status"] == "UNKNOWN"


def test_openspec_status_timeout_fails_closed(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(
        "minime.adapters.openspec.subprocess.run",
        lambda cmd, **kwargs: (_ for _ in ()).throw(subprocess.TimeoutExpired(cmd, 30)),
    )
    result = OpenSpecAdapter().planning_status("example-change", tmp_path)
    assert result["status"] == "UNKNOWN"
    assert "timed out" in result["reason"]
