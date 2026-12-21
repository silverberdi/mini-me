from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from minime.adapters.openspec import OpenSpecAdapter


def _completed(command: list[str], stdout: str, returncode: int = 0) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(command, returncode, stdout=stdout, stderr="")


def test_inspect_cli_reports_effective_paths_and_compatible_runtime(monkeypatch, tmp_path: Path):
    calls: list[list[str]] = []

    def run(command, **kwargs):
        calls.append(command)
        if command == ["openspec", "--version"]:
            return _completed(command, "2.4.1\n")
        if command == ["openspec", "init", "--help"]:
            return _completed(command, "--tools --scope --no-animation")
        if command == ["node", "--version"]:
            return _completed(command, "v24.18.0\n")
        raise AssertionError(command)

    monkeypatch.setattr("minime.adapters.openspec.shutil.which", lambda command: f"/bin/{command}")
    monkeypatch.setattr("minime.adapters.openspec.subprocess.run", run)

    evidence = OpenSpecAdapter().inspect_cli()

    assert evidence["runtime_compatible"] is True
    assert evidence["cli_path"] == "/bin/openspec"
    assert evidence["node_path"] == "/bin/node"
    assert evidence["version"] == "2.4.1"
    assert evidence["node_version"] == "v24.18.0"
    assert calls == [
        ["openspec", "--version"],
        ["openspec", "init", "--help"],
        ["node", "--version"],
    ]


@pytest.mark.parametrize(
    ("openspec_version", "node_version", "reason"),
    [
        ("1.9.0", "v24.18.0", "OpenSpec version"),
        ("2.4.1", "v20.11.0", "Node version"),
        ("not-a-version", "v24.18.0", "OpenSpec version"),
    ],
)
def test_inspect_cli_fails_closed_for_incompatible_or_malformed_runtime(
    monkeypatch, openspec_version: str, node_version: str, reason: str
):
    def run(command, **kwargs):
        if command == ["openspec", "--version"]:
            return _completed(command, openspec_version)
        if command == ["openspec", "init", "--help"]:
            return _completed(command, "--tools")
        if command == ["node", "--version"]:
            return _completed(command, node_version)
        raise AssertionError(command)

    monkeypatch.setattr("minime.adapters.openspec.subprocess.run", run)
    evidence = OpenSpecAdapter().inspect_cli()

    assert evidence["available"] is True
    assert evidence["runtime_compatible"] is False
    assert reason in evidence["compatibility_reason"]


def test_inspect_cli_fails_closed_when_node_is_unavailable(monkeypatch):
    def run(command, **kwargs):
        if command == ["openspec", "--version"]:
            return _completed(command, "2.4.1")
        if command == ["openspec", "init", "--help"]:
            return _completed(command, "--tools")
        raise FileNotFoundError("node")

    monkeypatch.setattr("minime.adapters.openspec.subprocess.run", run)
    evidence = OpenSpecAdapter().inspect_cli()

    assert evidence["available"] is False
    assert evidence["runtime_compatible"] is False
    assert "node" in evidence["compatibility_reason"].lower()


def test_application_node_observation_is_separate_from_openspec_runtime(monkeypatch):
    calls: list[list[str]] = []

    def run(command, **kwargs):
        calls.append(command)
        return _completed(command, "v18.19.0\n")

    monkeypatch.setattr("minime.adapters.openspec.shutil.which", lambda command: f"/bin/{command}")
    monkeypatch.setattr("minime.adapters.openspec.subprocess.run", run)

    evidence = OpenSpecAdapter().inspect_application_runtime("node")

    assert evidence == {"observed": True, "path": "/bin/node", "version": "v18.19.0"}
    assert calls == [["node", "--version"]]
    assert OpenSpecAdapter().inspect_application_runtime() == {
        "observed": False,
        "reason": "application Node command was not configured",
    }


def test_official_install_rejects_incompatible_runtime(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(
        OpenSpecAdapter,
        "inspect_cli",
        lambda _self: {
            "available": True,
            "runtime_compatible": False,
            "compatibility_reason": "OpenSpec version must be exactly 2.4.1",
            "init_tools_supported": True,
        },
    )

    with pytest.raises(RuntimeError, match="exactly 2.4.1"):
        OpenSpecAdapter().install_official_integrations(tmp_path, ["codex"])


def test_ci_pins_only_the_openspec_job_and_preserves_frontend_e2e_node_versions():
    workflow = Path(".github/workflows/pr-validation.yml").read_text(encoding="utf-8")

    assert "node-version: '22.20.0'" in workflow
    assert "@fission-ai/openspec@2.4.1" in workflow
    assert "@fission-ai/openspec@1.9.0" not in workflow
    assert workflow.count("node-version: 20") == 2


def test_runtime_evidence_uses_existing_event_ledger_and_allowlist():
    class Events:
        def __init__(self):
            self.saved = []

        def save(self, event):
            self.saved.append(event)

    class Uow:
        def __init__(self):
            self.events = Events()

    uow = Uow()
    event = OpenSpecAdapter.record_runtime_evidence(
        uow,
        project_id="project-1",
        workspace="/managed/project-1",
        change_id="issue-762-openspec-241-node-2220-alignment",
        evidence={
            "cli_path": "/opt/openspec",
            "version": "2.4.1",
            "node_version": "v24.18.0",
            "runtime_compatible": True,
            "active_agent": "codex",
            "integrations": ["propose", "apply-change", "verify-change"],
            "skills": ["openspec-propose", "openspec-apply-change"],
            "workflows": ["propose", "apply", "verify"],
            "schemas": ["spec-driven"],
            "provider": "codex",
            "model": "local-model",
            "harness": "codex-exec",
            "stdout": "secret-token-must-not-persist",
        },
    )

    assert len(uow.events.saved) == 1
    assert event.payload["diagnostic_kind"] == "OPENSPEC_RUNTIME_COMPATIBILITY"
    assert event.payload["redacted"] is True
    assert event.payload["evidence"] == {
        "cli_path": "/opt/openspec",
        "node_version": "v24.18.0",
        "runtime_compatible": True,
        "active_agent": "codex",
        "integrations": ["propose", "apply-change", "verify-change"],
        "skills": ["openspec-propose", "openspec-apply-change"],
        "workflows": ["propose", "apply", "verify"],
        "schemas": ["spec-driven"],
        "provider": "codex",
        "model": "local-model",
        "harness": "codex-exec",
        "version": "2.4.1",
    }


def test_pass_pilot_evidence_requires_observed_identity_fields():
    class Events:
        def save(self, event):
            self.event = event

    class Uow:
        def __init__(self):
            self.events = Events()

    with pytest.raises(ValueError, match="identity fields"):
        OpenSpecAdapter.record_runtime_evidence(
            Uow(),
            project_id="project-1",
            workspace="/managed/project-1",
            evidence={"pilot_status": "PASS", "runtime_compatible": True},
        )
