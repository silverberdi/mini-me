import subprocess
from pathlib import Path

import pytest

from minime.adapters.openspec import OpenSpecAdapter


def _configure_complete_official_profile(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    subprocess.run(["openspec", "config", "set", "profile", "custom"], check=True)
    subprocess.run(["openspec", "config", "set", "delivery", "both"], check=True)
    subprocess.run(
        [
            "openspec",
            "config",
            "set",
            "workflows",
            '["propose","explore","apply","update","sync","archive","verify","continue"]',
        ],
        check=True,
    )


def test_open_spec_cli_reports_version_and_native_agent_setup_support():
    evidence = OpenSpecAdapter().inspect_cli()

    assert evidence["available"] is True
    assert evidence["version"]
    assert evidence["init_tools_supported"] is True
    assert isinstance(evidence["project_scope_supported"], bool)


def test_official_init_installs_complete_codex_and_antigravity_integrations(tmp_path, monkeypatch):
    _configure_complete_official_profile(tmp_path, monkeypatch)
    project = tmp_path / "new-project"
    project.mkdir()

    evidence = OpenSpecAdapter().install_official_integrations(
        project, ["codex", "antigravity"]
    )

    assert evidence["agents"] == ["antigravity", "codex"]
    assert (project / "openspec/config.yaml").is_file()
    codex_skills = list((project / ".agents/skills").glob("openspec-*/SKILL.md"))
    assert len(codex_skills) >= 8
    codex_names = {path.parent.name.removeprefix("openspec-") for path in codex_skills}
    assert evidence["integrations"]["codex"] == sorted(codex_names)
    if evidence["formats"]["antigravity"] == "skills":
        assert evidence["integrations"]["antigravity"] == sorted(codex_names)
    else:
        codex_aliases = {
            "apply-change": "apply",
            "continue-change": "continue",
            "update-change": "update",
            "verify-change": "verify",
            "sync-specs": "sync",
            "archive-change": "archive",
        }
        normalized_codex = {codex_aliases.get(name, name) for name in codex_names}
        assert set(evidence["integrations"]["antigravity"]).issubset(normalized_codex)
    assert OpenSpecAdapter.inspect_integrations(
        project, ["codex", "antigravity"]
    )["complete"] is True


def test_official_init_preserves_existing_project_instructions(tmp_path, monkeypatch):
    _configure_complete_official_profile(tmp_path, monkeypatch)
    project = tmp_path / "existing-project"
    (project / "openspec").mkdir(parents=True)
    instructions = "# Project instructions\nKeep this content.\n"
    config = "schema: spec-driven\ncontext: existing-context.md\n"
    (project / "AGENTS.md").write_text(instructions, encoding="utf-8")
    (project / "openspec/config.yaml").write_text(config, encoding="utf-8")
    (project / "existing-context.md").write_text("Approved context.\n", encoding="utf-8")

    OpenSpecAdapter().install_official_integrations(project, ["codex", "antigravity"])

    assert (project / "AGENTS.md").read_text(encoding="utf-8") == instructions
    saved_config = (project / "openspec/config.yaml").read_text(encoding="utf-8")
    assert "schema: spec-driven" in saved_config
    assert "context: existing-context.md" in saved_config
    if OpenSpecAdapter().inspect_cli()["project_scope_supported"]:
        assert "skillsScope: project" in saved_config
    else:
        assert saved_config == config
    assert (project / "existing-context.md").read_text(encoding="utf-8") == "Approved context.\n"


def test_official_init_blocks_without_overwriting_customized_integration(tmp_path):
    project = tmp_path / "existing-project"
    skill_path = project / ".agents/skills/openspec-propose/SKILL.md"
    skill_path.parent.mkdir(parents=True)
    custom_skill = "# Existing customized skill\nKeep this content.\n"
    skill_path.write_text(custom_skill, encoding="utf-8")

    with pytest.raises(RuntimeError, match="conflicts with the installed official version"):
        OpenSpecAdapter().install_official_integrations(project, ["codex"])

    assert skill_path.read_text(encoding="utf-8") == custom_skill
    assert not (project / "openspec/config.yaml").exists()


def test_official_init_fails_closed_for_unselected_or_unsupported_agents(tmp_path):
    with pytest.raises(ValueError, match="supports only selected"):
        OpenSpecAdapter().install_official_integrations(Path(tmp_path), ["openrouter"])


def test_official_capability_discovery_uses_only_a_disposable_repository(tmp_path, monkeypatch):
    _configure_complete_official_profile(tmp_path, monkeypatch)
    adapter = OpenSpecAdapter()
    evidence = adapter.discover_official_integrations(["codex"])

    assert evidence["version"]
    assert len(evidence["integrations"]["codex"]) >= 8


def test_native_integration_inspection_fails_closed_when_extended_lifecycle_is_missing(tmp_path):
    (tmp_path / ".agents/skills/openspec-propose").mkdir(parents=True)
    (tmp_path / ".agents/skills/openspec-propose/SKILL.md").write_text("name: openspec-propose")
    (tmp_path / "openspec").mkdir()
    (tmp_path / "openspec/config.yaml").write_text("schema: spec-driven\n")

    evidence = OpenSpecAdapter.inspect_integrations(tmp_path, ["codex"])

    assert evidence["complete"] is False
    assert "verify-change" in evidence["required_operations"]["codex"]


def test_native_integration_inspection_accepts_complete_official_global_codex_scope(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "openspec").mkdir()
    (project / "openspec/config.yaml").write_text("schema: spec-driven\n")
    global_root = tmp_path / "operator-home"
    names = {
        "propose",
        "apply-change",
        "continue-change",
        "verify-change",
        "explore",
        "sync-specs",
        "update-change",
        "archive-change",
    }
    for name in names:
        skill = global_root / ".agents/skills" / f"openspec-{name}" / "SKILL.md"
        skill.parent.mkdir(parents=True, exist_ok=True)
        skill.write_text(f"name: openspec-{name}\n", encoding="utf-8")

    evidence = OpenSpecAdapter.inspect_integrations(
        project, ["codex"], global_agents_root=global_root
    )

    assert evidence["complete"] is True
    assert evidence["scopes"]["codex"] == "global"
    assert evidence["integrations"]["codex"] == sorted(names)


def test_native_integration_inspection_does_not_combine_partial_project_and_global_codex_scopes(
    tmp_path,
):
    project = tmp_path / "project"
    (project / "openspec").mkdir(parents=True)
    (project / "openspec/config.yaml").write_text("schema: spec-driven\n")
    local = project / ".agents/skills/openspec-propose/SKILL.md"
    local.parent.mkdir(parents=True)
    local.write_text("name: openspec-propose\n", encoding="utf-8")
    global_root = tmp_path / "operator-home"
    names = {
        "propose",
        "apply-change",
        "continue-change",
        "verify-change",
        "explore",
        "sync-specs",
        "update-change",
        "archive-change",
    }
    for name in names:
        skill = global_root / ".agents/skills" / f"openspec-{name}" / "SKILL.md"
        skill.parent.mkdir(parents=True, exist_ok=True)
        skill.write_text(f"name: openspec-{name}\n", encoding="utf-8")

    evidence = OpenSpecAdapter.inspect_integrations(
        project, ["codex"], global_agents_root=global_root
    )

    assert evidence["complete"] is False
    assert evidence["scopes"]["codex"] == "project"


def test_native_integration_inspection_keeps_legacy_antigravity_workflow_format(tmp_path):
    project = tmp_path / "project"
    workflows = project / ".agent/workflows"
    workflows.mkdir(parents=True)
    (project / "openspec").mkdir()
    (project / "openspec/config.yaml").write_text("schema: spec-driven\n")
    names = {"propose", "apply", "continue", "update", "verify", "sync", "archive"}
    for name in names:
        (workflows / f"opsx-{name}.md").write_text(f"# {name}\n", encoding="utf-8")

    evidence = OpenSpecAdapter.inspect_integrations(project, ["antigravity"])

    assert evidence["complete"] is True
    assert evidence["formats"]["antigravity"] == "workflows"
    assert evidence["scopes"]["antigravity"] == "project"
    assert evidence["integrations"]["antigravity"] == sorted(names)


def test_official_setup_rejects_symlinked_integration_targets_before_init(tmp_path, monkeypatch):
    project = tmp_path / "project"
    outside = tmp_path / "outside"
    project.mkdir()
    outside.mkdir()
    (project / ".agents").symlink_to(outside, target_is_directory=True)
    adapter = OpenSpecAdapter()

    monkeypatch.setattr(
        adapter,
        "inspect_cli",
        lambda: {
            "available": True,
            "version": "test-version",
            "runtime_compatible": True,
            "init_tools_supported": True,
            "no_animation_supported": True,
        },
    )
    with pytest.raises(ValueError, match="contains a symlink"):
        adapter.install_official_integrations(project, ["codex"])

    assert list(outside.iterdir()) == []


def test_official_setup_rejects_symlinked_skill_directory_before_init(tmp_path, monkeypatch):
    project = tmp_path / "project"
    outside = tmp_path / "outside"
    project.mkdir()
    outside.mkdir()
    skills = project / ".agents/skills"
    skills.mkdir(parents=True)
    (skills / "openspec-propose").symlink_to(outside, target_is_directory=True)
    adapter = OpenSpecAdapter()
    monkeypatch.setattr(
        adapter,
        "inspect_cli",
        lambda: {
            "available": True,
            "version": "test-version",
            "runtime_compatible": True,
            "init_tools_supported": True,
            "no_animation_supported": True,
        },
    )

    with pytest.raises(ValueError, match="contains a symlink"):
        adapter.install_official_integrations(project, ["codex"])

    assert list(outside.iterdir()) == []


def test_official_setup_rejects_symlinked_agent_instruction_before_init(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    outside = tmp_path / "operator-instructions.md"
    outside.write_text("Do not modify this file.\n", encoding="utf-8")
    (project / "AGENTS.md").symlink_to(outside)
    adapter = OpenSpecAdapter()
    monkeypatch.setattr(
        adapter,
        "inspect_cli",
        lambda: {
            "available": True,
            "version": "test-version",
            "runtime_compatible": True,
            "init_tools_supported": True,
            "no_animation_supported": True,
        },
    )

    with pytest.raises(ValueError, match="contains a symlink"):
        adapter.install_official_integrations(project, ["codex"])

    assert outside.read_text(encoding="utf-8") == "Do not modify this file.\n"
