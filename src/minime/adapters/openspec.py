"""OpenSpec adapter for discovering active changes and checking artifacts."""

from __future__ import annotations

import json
import hashlib
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import yaml

from minime.domain.enums import ChangeStatus, EventType, ReadinessState
from minime.domain.interfaces import OpenSpecAdapterInterface
from minime.domain.models import Change, Event, Project, utc_now
from minime.logging import get_logger

logger = get_logger("adapters.openspec")


class OpenSpecConfigurationIncomplete(RuntimeError):
    """Official CLI is present, but its configured delivery is insufficient."""


class OpenSpecAdapter(OpenSpecAdapterInterface):
    """Adapter for interacting with OpenSpec CLI and structured files."""

    REQUIRED_OPENSPEC_VERSION = (2, 4, 1)
    MIN_NODE_VERSION = (22, 20, 0)

    def __init__(self, cli_command: str = "openspec", node_command: str = "node"):
        self.cli_command = cli_command
        self.node_command = node_command

    def prepare_change(
        self,
        change_name: str,
        project_root: str | Path,
        *,
        openspec_path: str = "openspec",
        schema_name: str | None = None,
    ) -> dict[str, Any]:
        """Ensure a missing Change is scaffolded by the official OpenSpec CLI.

        This deliberately does not create any OpenSpec artifact itself.  An
        existing directory is an idempotent success and is never inspected or
        rewritten by the preflight.
        """
        root = Path(project_root).absolute()
        try:
            if not root.is_dir() or root.is_symlink():
                raise ValueError("OpenSpec preflight worktree must be an existing non-symlink directory")
            if (
                not change_name
                or Path(change_name).is_absolute()
                or Path(change_name).name != change_name
                or change_name in {".", ".."}
            ):
                raise ValueError("OpenSpec change name must be a single safe path segment")
            relative_root = Path(openspec_path)
            if (
                relative_root.is_absolute()
                or ".." in relative_root.parts
                or not openspec_path
            ):
                raise ValueError("OpenSpec path must remain relative to the worktree")
            openspec_root = root / relative_root
            changes_root = openspec_root / "changes"
            if any(path.is_symlink() for path in (openspec_root, changes_root)):
                raise ValueError("OpenSpec preflight path contains a symlink")
            change_dir = changes_root / change_name
            if root not in change_dir.resolve().parents:
                raise ValueError("OpenSpec preflight path escapes the worktree")
            if change_dir.is_symlink() or (
                change_dir.exists() and not change_dir.is_dir()
            ):
                raise ValueError("OpenSpec change path must be a non-symlink directory")

            if change_dir.is_dir():
                return {
                    "status": "EXISTS",
                    "created": False,
                    "change_name": change_name,
                    "change_path": str(change_dir),
                    "schema": schema_name or self._configured_schema(root, relative_root) or "spec-driven",
                    "command": [],
                    "returncode": 0,
                    "stdout": "",
                    "stderr": "",
                }

            schema = schema_name or self._configured_schema(root, relative_root) or "spec-driven"
            command = [
                self.cli_command,
                "new",
                "change",
                change_name,
                "--schema",
                schema,
            ]
            result = subprocess.run(
                command,
                cwd=str(root),
                capture_output=True,
                text=True,
                check=False,
                timeout=60,
            )
            return {
                "status": "CREATED" if result.returncode == 0 else "FAIL",
                "created": result.returncode == 0,
                "change_name": change_name,
                "change_path": str(change_dir),
                "schema": schema,
                "command": command,
                "returncode": result.returncode,
                "stdout": result.stdout,
                "stderr": result.stderr,
            }
        except (OSError, subprocess.TimeoutExpired, ValueError, yaml.YAMLError) as exc:
            return {
                "status": "FAIL",
                "created": False,
                "change_name": change_name,
                "change_path": str(root / openspec_path / "changes" / change_name),
                "schema": schema_name or "spec-driven",
                "command": [],
                "returncode": None,
                "stdout": "",
                "stderr": str(exc),
            }

    @staticmethod
    def _configured_schema(root: Path, openspec_path: Path = Path("openspec")) -> str | None:
        config_path = root / openspec_path / "config.yaml"
        if not config_path.is_file() or config_path.is_symlink():
            return None
        config = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        schema = config.get("schema") if isinstance(config, dict) else None
        return schema.strip() if isinstance(schema, str) and schema.strip() else None

    def inspect_cli(self) -> dict[str, Any]:
        """Observe the effective CLI/Node runtime and advertised setup options."""
        cli_path = shutil.which(self.cli_command) or self.cli_command
        node_path = shutil.which(self.node_command) or self.node_command
        try:
            version = subprocess.run(
                [self.cli_command, "--version"], capture_output=True, text=True, timeout=10
            )
            init_help = subprocess.run(
                [self.cli_command, "init", "--help"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            node_version = subprocess.run(
                [self.node_command, "--version"],
                capture_output=True,
                text=True,
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return self._unavailable_runtime(cli_path, node_path, str(exc))
        output = f"{init_help.stdout}\n{init_help.stderr}"
        version_text = version.stdout.strip() if version.returncode == 0 else None
        node_version_text = node_version.stdout.strip() if node_version.returncode == 0 else None
        parsed_openspec = self._parse_version(version_text)
        parsed_node = self._parse_version(node_version_text)
        openspec_compatible = parsed_openspec == self.REQUIRED_OPENSPEC_VERSION
        node_compatible = parsed_node is not None and parsed_node >= self.MIN_NODE_VERSION
        available = (
            version.returncode == 0
            and init_help.returncode == 0
            and node_version.returncode == 0
        )
        reason = None
        if not available:
            reason = "OpenSpec or Node command failed"
        elif not openspec_compatible:
            reason = "OpenSpec version must be exactly 2.4.1"
        elif not node_compatible:
            reason = "Node version must be at least 22.20.0"
        return {
            "available": available,
            "cli_path": cli_path,
            "node_path": node_path,
            "version": version_text,
            "node_version": node_version_text,
            "required_openspec_version": "2.4.1",
            "minimum_node_version": "22.20.0",
            "openspec_version_compatible": openspec_compatible,
            "node_version_compatible": node_compatible,
            "runtime_compatible": available and openspec_compatible and node_compatible,
            "compatibility_reason": reason,
            "init_tools_supported": "--tools" in output,
            "project_scope_supported": "--scope" in output,
            "no_animation_supported": "--no-animation" in output,
            "help": output,
        }

    def inspect_application_runtime(self, application_node_command: str | None = None) -> dict[str, Any]:
        """Observe an application's Node separately from the OpenSpec runtime.

        The default is intentionally empty: mini me must not infer an
        application's toolchain from the isolated OpenSpec probe. Callers with
        an explicit application command may use this read-only observation.
        """
        command = (application_node_command or "").strip()
        if not command:
            return {"observed": False, "reason": "application Node command was not configured"}
        path = shutil.which(command) or command
        try:
            result = subprocess.run(
                [command, "--version"], capture_output=True, text=True, timeout=10
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"observed": False, "path": path, "reason": str(exc)}
        return {
            "observed": result.returncode == 0,
            "path": path,
            "version": result.stdout.strip() if result.returncode == 0 else None,
        }

    @staticmethod
    def _parse_version(value: str | None) -> tuple[int, int, int] | None:
        if not isinstance(value, str):
            return None
        match = re.search(r"(?<!\d)(\d+)\.(\d+)\.(\d+)(?!\d)", value)
        return tuple(int(part) for part in match.groups()) if match else None

    @staticmethod
    def _unavailable_runtime(cli_path: str, node_path: str, reason: str) -> dict[str, Any]:
        return {
            "available": False,
            "cli_path": cli_path,
            "node_path": node_path,
            "version": None,
            "node_version": None,
            "required_openspec_version": "2.4.1",
            "minimum_node_version": "22.20.0",
            "openspec_version_compatible": False,
            "node_version_compatible": False,
            "runtime_compatible": False,
            "compatibility_reason": reason,
            "init_tools_supported": False,
            "project_scope_supported": False,
            "no_animation_supported": False,
            "help": "",
        }

    def install_official_integrations(
        self, project_root: str | Path, agents: list[str]
    ) -> dict[str, Any]:
        """Run the official OpenSpec initializer for selected supported agents."""
        allowed = {"codex", "antigravity", "opencode"}
        selected = sorted({agent.strip().lower() for agent in agents})
        if not selected or not set(selected).issubset(allowed):
            raise ValueError(
                "OpenSpec setup supports only selected Codex, Antigravity and OpenCode agents"
            )
        capabilities = self.inspect_cli()
        if not capabilities.get("available") or not capabilities.get("runtime_compatible"):
            reason = capabilities.get("compatibility_reason") or "runtime is incompatible"
            raise RuntimeError(f"Installed OpenSpec CLI runtime is incompatible: {reason}")
        if not capabilities.get("init_tools_supported"):
            raise RuntimeError("Installed OpenSpec CLI does not advertise complete agent setup support")
        requested_root = Path(project_root).absolute()
        if requested_root.is_symlink():
            raise ValueError("OpenSpec setup target must not be a symlink")
        root = requested_root.resolve()
        if not root.is_dir():
            raise ValueError("OpenSpec setup target must be an existing project directory")
        self._assert_integration_paths_are_not_symlinks(root, selected)
        with tempfile.TemporaryDirectory(prefix="minime-openspec-official-reference-") as temporary:
            reference_root = Path(temporary) / "project"
            reference_root.mkdir(mode=0o700)
            self._initialize_official_integrations(reference_root, selected, capabilities)
            reference = self.inspect_integrations(reference_root, selected)
            if not reference["complete"]:
                raise OpenSpecConfigurationIncomplete(
                    "Official OpenSpec setup is incomplete for the selected agents; configure "
                    "delivery=both and workflows including Verify and Continue before retrying."
                )
            self._assert_no_incompatible_official_files(root, reference_root, reference, selected)
            self._initialize_official_integrations(root, selected, capabilities)
            self._assert_integration_paths_are_not_symlinks(root, selected)
            installed = self.inspect_integrations(root, selected)
            if not installed["complete"] or any(
                installed["integrations"].get(agent) != reference["integrations"].get(agent)
                for agent in selected
            ):
                raise RuntimeError(
                    "Target workspace does not contain the full official OpenSpec integration "
                    "set available for the verified CLI version"
                )
            for relative in self._official_integration_paths(reference, selected, reference_root):
                if (root / relative).read_bytes() != (reference_root / relative).read_bytes():
                    raise RuntimeError(
                        "Target workspace integration content differs from official setup"
                    )
        return {
            "version": capabilities["version"],
            "cli_path": capabilities.get("cli_path"),
            "node_path": capabilities.get("node_path"),
            "node_version": capabilities.get("node_version"),
            "runtime_compatible": capabilities.get("runtime_compatible", False),
            "compatibility_reason": capabilities.get("compatibility_reason"),
            "agents": selected,
            "integrations": installed["integrations"],
            "scopes": installed["scopes"],
            "formats": installed["formats"],
            "stdout": "Official initializer output omitted",
            "stderr": "",
        }

    @staticmethod
    def _official_integration_paths(
        reference: dict[str, Any], selected: list[str], reference_root: Path | None = None
    ) -> tuple[Path, ...]:
        paths: list[Path] = []
        for agent in selected:
            names = reference.get("integrations", {}).get(agent, [])
            if agent in {"codex", "opencode"} or reference.get("formats", {}).get(agent) == "skills":
                paths.extend(
                    Path(".agents/skills") / f"openspec-{name}" / "SKILL.md" for name in names
                )
            else:
                workflow_root = OpenSpecAdapter._workflow_integration_root(
                    reference_root or Path(".")
                )
                paths.extend(
                    workflow_root / f"opsx-{name}.md" for name in names
                )
        return tuple(paths)

    @staticmethod
    def _workflow_integration_root(root: Path) -> Path:
        """Return the workflow directory emitted by the installed OpenSpec CLI.

        OpenSpec releases have used both `.agent/workflows` and
        `.agents/workflows`.  The CLI is authoritative; this resolver accepts
        either native location without copying or synthesizing workflows.
        """
        for relative in (Path(".agent/workflows"), Path(".agents/workflows")):
            directory = root / relative
            if directory.is_dir() and any(directory.glob("opsx-*.md")):
                return relative
        return Path(".agent/workflows")

    @classmethod
    def _assert_no_incompatible_official_files(
        cls, root: Path, reference_root: Path, reference: dict[str, Any], selected: list[str]
    ) -> None:
        """Never let official setup silently replace a modified native integration."""
        for relative in cls._official_integration_paths(reference, selected, reference_root):
            target = root / relative
            if target.is_symlink():
                raise ValueError("OpenSpec integration target contains a symlink")
            if not target.exists():
                continue
            if not target.is_file() or target.read_bytes() != (reference_root / relative).read_bytes():
                raise RuntimeError(
                    "Existing OpenSpec agent integration conflicts with the installed official version; "
                    "it was preserved and requires explicit resolution"
                )

    def _initialize_official_integrations(
        self, root: Path, selected: list[str], capabilities: dict[str, Any]
    ) -> None:
        """Invoke only the verified, installed CLI initializer with advertised options."""
        args = [self.cli_command, "init", str(root), "--tools", ",".join(selected)]
        if capabilities.get("project_scope_supported"):
            args.extend(["--scope", "project"])
        if capabilities["no_animation_supported"]:
            args.append("--no-animation")
        result = subprocess.run(
            args, cwd=str(root.parent), capture_output=True, text=True, timeout=120, check=False
        )
        if result.returncode:
            raise RuntimeError("Official OpenSpec initialization failed; workspace remains unprepared")

    @staticmethod
    def _assert_integration_paths_are_not_symlinks(root: Path, agents: list[str]) -> None:
        for relative in (
            ".agents",
            ".agents/skills",
            ".agent",
            ".agent/workflows",
            ".agents/workflows",
            "AGENTS.md",
            ".agents/AGENTS.md",
            ".agent/AGENTS.md",
            "openspec",
            "openspec/config.yaml",
        ):
            if (root / relative).is_symlink():
                raise ValueError("OpenSpec integration target contains a symlink")
        selected = set(agents)
        if selected:
            skills = root / ".agents/skills"
            if skills.is_dir():
                for skill in skills.glob("openspec-*"):
                    if skill.is_symlink() or (skill / "SKILL.md").is_symlink():
                        raise ValueError("OpenSpec integration target contains a symlink")
        if "antigravity" in selected:
            for workflow_root in (root / ".agent/workflows", root / ".agents/workflows"):
                if workflow_root.is_dir() and any(
                    workflow.is_symlink() for workflow in workflow_root.glob("opsx-*.md")
                ):
                    raise ValueError("OpenSpec integration target contains a symlink")

    def discover_official_integrations(self, agents: list[str]) -> dict[str, Any]:
        """Observe the complete native set by running official setup in a disposable repo."""
        with tempfile.TemporaryDirectory(prefix="minime-openspec-capability-") as temporary:
            project_root = Path(temporary) / "project"
            project_root.mkdir(mode=0o700)
            return self.install_official_integrations(project_root, agents)

    def preview_official_update(self, project_root: str | Path) -> dict[str, Any]:
        """Run the official OpenSpec update preview without writing the workspace."""
        root = Path(project_root).resolve()
        if not root.is_dir() or Path(project_root).is_symlink():
            return {"status": "FAIL", "reason": "preview target must be an existing non-symlink directory"}
        before = self._workspace_digest(root)
        command = [self.cli_command, "update", str(root), "--dry-run", "--json"]
        try:
            result = subprocess.run(
                command,
                cwd=str(root),
                capture_output=True,
                text=True,
                check=False,
                timeout=120,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"status": "UNKNOWN", "command": command, "reason": str(exc)}
        after = self._workspace_digest(root)
        if before != after:
            return {
                "status": "FAIL",
                "command": command,
                "reason": "official preview modified the workspace",
                "workspace_unchanged": False,
            }
        try:
            plan = json.loads(result.stdout) if result.stdout.strip() else None
        except (TypeError, ValueError):
            plan = None
        return {
            "status": "PASS" if result.returncode == 0 and isinstance(plan, (dict, list)) else "FAIL",
            "command": command,
            "returncode": result.returncode,
            "plan": plan,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "workspace_unchanged": True,
        }

    @staticmethod
    def _workspace_digest(root: Path) -> str:
        digest = hashlib.sha256()
        included = (".agents", ".agent", "openspec/config.yaml", "AGENTS.md")
        paths: list[Path] = []
        for relative in included:
            candidate = root / relative
            if candidate.is_file() and not candidate.is_symlink():
                paths.append(candidate)
            elif candidate.is_dir() and not candidate.is_symlink():
                paths.extend(path for path in candidate.rglob("*") if path.is_file() and not path.is_symlink())
        for path in sorted(paths):
            digest.update(str(path.relative_to(root)).encode("utf-8"))
            digest.update(path.read_bytes())
        return digest.hexdigest()

    @staticmethod
    def rollback_verified_files(
        project_root: str | Path,
        predecessor_files: dict[str, bytes],
        expected_current_hashes: dict[str, str],
        *,
        active_run: bool = False,
    ) -> dict[str, Any]:
        """Restore only hash-matched files; never mutate an active workspace run."""
        root = Path(project_root).resolve()
        if active_run:
            return {"status": "BLOCKED", "reason": "workspace has an active run", "restored": []}
        if set(predecessor_files) != set(expected_current_hashes):
            return {"status": "FAIL", "reason": "rollback file set is incomplete", "restored": []}
        resolved: list[tuple[Path, bytes]] = []
        for relative, content in predecessor_files.items():
            path = root / relative
            if root not in path.resolve().parents or path.is_symlink() or not path.is_file():
                return {"status": "FAIL", "reason": f"rollback target is unsafe: {relative}", "restored": []}
            current_hash = hashlib.sha256(path.read_bytes()).hexdigest()
            if current_hash != expected_current_hashes[relative]:
                return {"status": "BLOCKED", "reason": f"rollback target changed: {relative}", "restored": []}
            resolved.append((path, content))
        for path, content in resolved:
            temporary = path.with_name(f".{path.name}.minime-rollback")
            temporary.write_bytes(content)
            temporary.replace(path)
        return {"status": "PASS", "restored": sorted(predecessor_files)}

    @staticmethod
    def record_runtime_evidence(
        uow: Any,
        *,
        project_id: str,
        workspace: str,
        evidence: dict[str, Any],
        change_id: str | None = None,
        operation_id: str | None = None,
    ) -> Event:
        """Persist only allowlisted runtime evidence through the existing event ledger."""
        allowed = {
            "cli_path",
            "node_path",
            "version",
            "node_version",
            "required_openspec_version",
            "minimum_node_version",
            "openspec_version_compatible",
            "node_version_compatible",
            "runtime_compatible",
            "compatibility_reason",
            "preview_status",
            "rollback_status",
            "pilot_status",
            "workflow_operations",
            "workflow_results",
            "effects",
            # These fields are identities and names only.  Keep them explicit so
            # runtime evidence can prove the observed native surface without
            # persisting prompts, logs, credentials, or model responses.
            "active_agent",
            "agents",
            "integrations",
            "skills",
            "workflows",
            "schemas",
            "provider",
            "model",
            "harness",
        }
        sanitized = {key: evidence[key] for key in sorted(allowed) if key in evidence}
        if evidence.get("pilot_status") == "PASS":
            required_pilot_fields = {
                "active_agent",
                "integrations",
                "skills",
                "workflows",
                "schemas",
                "provider",
                "model",
                "harness",
            }
            missing = sorted(required_pilot_fields.difference(sanitized))
            if missing:
                raise ValueError(
                    "PASS pilot evidence is incomplete; missing identity fields: "
                    + ", ".join(missing)
                )
        event = Event(
            event_type=EventType.EVIDENCE_DIAGNOSTIC_RECORDED,
            project_id=project_id,
            change_id=change_id,
            operation_id=operation_id,
            payload={
                "diagnostic_kind": "OPENSPEC_RUNTIME_COMPATIBILITY",
                "workspace": workspace,
                "evidence": sanitized,
                "redacted": True,
            },
        )
        uow.events.save(event)
        return event

    @staticmethod
    def inspect_integrations(
        project_root: str | Path,
        agents: list[str],
        *,
        global_agents_root: str | Path | None = None,
    ) -> dict[str, Any]:
        """Report native OpenSpec artifacts actually installed for selected agents.

        The official initializer is responsible for choosing the complete set for
        its version. This check verifies the generated files on disk and the
        lifecycle operations required by this product; it does not generate or
        emulate any workflow.
        """
        requested_root = Path(project_root).absolute()
        root = requested_root.resolve()
        selected = sorted({agent.strip().lower() for agent in agents})
        aliases = {"agy": "antigravity"}
        selected = sorted({aliases.get(agent, agent) for agent in selected})
        if not selected or not set(selected).issubset({"codex", "antigravity", "opencode"}):
            raise ValueError("OpenSpec integration inspection supports Codex, Antigravity and OpenCode")

        integrations: dict[str, list[str]] = {}
        scopes: dict[str, str | None] = {}
        required = {
            "codex": {
                "propose",
                "apply-change",
                "continue-change",
                "update-change",
                "verify-change",
                "sync-specs",
                "archive-change",
            },
            "opencode": {
                "propose",
                "apply",
                "continue",
                "update",
                "verify",
                "sync",
                "archive",
            },
            "antigravity": {
                "propose",
                "apply",
                "continue",
                "update",
                "verify",
                "sync",
                "archive",
            },
        }
        codex_skill_operations = {
            "apply-change": "apply",
            "continue-change": "continue",
            "update-change": "update",
            "verify-change": "verify",
            "sync-specs": "sync",
            "archive-change": "archive",
        }
        required_operations = {"propose", "apply", "continue", "update", "verify", "sync", "archive"}
        # Earlier official Codex integrations exposed the lifecycle commands
        # through the installed CLI without separate Continue/Verify skill files.
        codex_cli_minimum_operations = {"propose", "apply", "update", "sync", "archive"}
        antigravity_skill_minimum = {
            "propose",
            "apply-change",
            "continue-change",
            "update-change",
            "verify-change",
            "sync-specs",
            "archive-change",
        }
        complete = not requested_root.is_symlink()
        formats: dict[str, str | None] = {}
        try:
            OpenSpecAdapter._assert_integration_paths_are_not_symlinks(root, selected)
        except ValueError:
            complete = False
        for agent in selected:
            if agent in {"codex", "opencode"}:
                project_skills = root / ".agents/skills"
                project_files = sorted(project_skills.glob("openspec-*/SKILL.md"))
                project_names = {
                    path.parent.name.removeprefix("openspec-")
                    for path in project_files
                    if path.is_file() and not path.is_symlink()
                }
                project_operations = {
                    codex_skill_operations.get(name, name) for name in project_names
                }
                project_complete = (
                    required_operations.issubset(project_operations)
                    or codex_cli_minimum_operations.issubset(project_operations)
                )
                if project_complete:
                    names = project_names
                    scopes[agent] = "project"
                    formats[agent] = "skills"
                elif project_files:
                    # A partial project installation can contain deliberate edits or
                    # version conflicts; never fill it in using unrelated global files.
                    names = project_names
                    scopes[agent] = "project"
                    formats[agent] = "skills"
                else:
                    machine_root = (
                        Path(global_agents_root).expanduser()
                        if global_agents_root
                        else Path.home()
                    )
                    global_skills = machine_root / ".agents/skills"
                    global_files = sorted(global_skills.glob("openspec-*/SKILL.md"))
                    global_names = {
                        path.parent.name.removeprefix("openspec-")
                        for path in global_files
                        if path.is_file() and not path.is_symlink()
                    }
                    if (
                        not global_skills.is_symlink()
                        and required_operations.issubset(
                            codex_skill_operations.get(name, name) for name in global_names
                        )
                        or (
                            not global_skills.is_symlink()
                            and codex_cli_minimum_operations.issubset(
                                codex_skill_operations.get(name, name) for name in global_names
                            )
                        )
                    ):
                        names = global_names
                        scopes[agent] = "global"
                        formats[agent] = "skills"
                    else:
                        names = project_names
                        scopes[agent] = None
                        formats[agent] = "skills"
            else:
                workflow_root = OpenSpecAdapter._workflow_integration_root(root)
                files = sorted((root / workflow_root).glob("opsx-*.md"))
                workflow_names = {
                    path.stem.removeprefix("opsx-")
                    for path in files
                    if path.is_file() and not path.is_symlink()
                }
                if required[agent].issubset(workflow_names):
                    names = workflow_names
                    formats[agent] = "workflows"
                    scopes[agent] = "project"
                else:
                    project_skills = root / ".agents/skills"
                    project_files = sorted(project_skills.glob("openspec-*/SKILL.md"))
                    project_names = {
                        path.parent.name.removeprefix("openspec-")
                        for path in project_files
                        if path.is_file() and not path.is_symlink()
                    }
                    project_complete = antigravity_skill_minimum.issubset(project_names)
                    if project_complete:
                        names = project_names
                        formats[agent] = "skills"
                        scopes[agent] = "project"
                    elif project_files or workflow_names:
                        names = workflow_names or project_names
                        formats[agent] = "workflows" if workflow_names else "skills"
                        scopes[agent] = "project"
                    else:
                        machine_root = (
                            Path(global_agents_root).expanduser()
                            if global_agents_root
                            else Path.home()
                        )
                        global_skills = machine_root / ".agents/skills"
                        global_files = sorted(global_skills.glob("openspec-*/SKILL.md"))
                        global_names = {
                            path.parent.name.removeprefix("openspec-")
                            for path in global_files
                            if path.is_file() and not path.is_symlink()
                        }
                        if (
                            not global_skills.is_symlink()
                            and antigravity_skill_minimum.issubset(global_names)
                        ):
                            names = global_names
                            formats[agent] = "skills"
                            scopes[agent] = "global"
                        else:
                            names = workflow_names
                            formats[agent] = "workflows"
                            scopes[agent] = None
            integrations[agent] = sorted(names)
            if agent in {"codex", "opencode"}:
                operations = {codex_skill_operations.get(name, name) for name in names}
                agent_complete = (
                    required_operations.issubset(operations)
                    or codex_cli_minimum_operations.issubset(operations)
                )
            elif formats.get(agent) == "skills":
                agent_complete = antigravity_skill_minimum.issubset(names)
            else:
                agent_complete = required[agent].issubset(names)
            complete = complete and agent_complete

        config = root / "openspec/config.yaml"
        complete = complete and config.is_file() and not config.is_symlink()
        return {
            "complete": complete,
            "integrations": integrations,
            "scopes": scopes,
            "formats": formats,
            "required_operations": {agent: sorted(required[agent]) for agent in selected},
            "config_present": config.is_file() and not config.is_symlink(),
        }

    def _run_cli(self, args: list[str], cwd: Path) -> dict[str, Any] | None:
        """Run an OpenSpec CLI command and parse JSON output if possible."""
        try:
            cmd = [self.cli_command] + args + ["--json"]
            result = subprocess.run(
                cmd,
                cwd=str(cwd),
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode == 0 and result.stdout.strip():
                return json.loads(result.stdout)
        except Exception as e:
            logger.debug(f"OpenSpec CLI execution error: {e}")
        return None

    def validate_workspace(self, project_root: str | Path) -> dict[str, Any]:
        """Run an official read-only workspace check without inventing artifacts."""
        root = Path(project_root).resolve()
        if not (root / "openspec" / "config.yaml").is_file():
            return {"status": "FAIL", "reason": "official OpenSpec config is missing"}
        listing = self._run_cli(["list"], root)
        if listing is None:
            return {"status": "UNKNOWN", "reason": "official OpenSpec list was unobservable"}
        return {"status": "PASS", "changes": listing.get("changes", [])}

    def planning_status(self, change_name: str, project_root: str | Path) -> dict[str, Any]:
        """Ask the installed OpenSpec CLI whether its planning workflow is complete.

        A file existing on disk is not an authoritative planning-complete verdict.
        Never implement OpenSpec's artifact dependency graph inside mini me.
        """
        try:
            result = subprocess.run(
                [self.cli_command, "status", "--change", change_name, "--json"],
                cwd=str(project_root),
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"status": "UNKNOWN", "reason": str(exc), "pending": []}
        if result.returncode != 0:
            return {"status": "UNKNOWN", "reason": "OpenSpec status command failed", "pending": []}
        try:
            payload = json.loads(result.stdout)
        except (ValueError, TypeError):
            return {"status": "UNKNOWN", "reason": "OpenSpec status is not valid JSON", "pending": []}
        if not isinstance(payload, dict):
            return {"status": "UNKNOWN", "reason": "OpenSpec status is not an object", "pending": []}
        complete = payload.get("isPlanningComplete", payload.get("isComplete"))
        if type(complete) is not bool:
            return {"status": "UNKNOWN", "reason": "OpenSpec planning completeness is unavailable", "pending": []}
        artifacts = payload.get("artifacts", [])
        pending = (
            [str(item.get("id") or item.get("name") or "unknown") for item in artifacts
             if isinstance(item, dict) and item.get("status") not in {"done", "skipped"}]
            if isinstance(artifacts, list)
            else []
        )
        return {
            "status": "PASS" if complete else "INCOMPLETE",
            "reason": "OpenSpec reports planning complete" if complete else "OpenSpec reports pending planning",
            "pending": pending,
        }

    def show_change(self, change_name: str, project_root: str | Path) -> dict[str, Any] | None:
        """Read a Change through the installed OpenSpec CLI's native JSON view."""
        return self._run_cli(
            ["show", change_name, "--type", "change"], Path(project_root).resolve()
        )

    def validate_change_strict(self, change_name: str, project_root: str | Path) -> dict[str, Any]:
        """Return raw, truthful evidence for canonical strict change validation."""
        try:
            result = subprocess.run(
                [self.cli_command, "validate", change_name, "--strict", "--type", "change"],
                cwd=str(project_root),
                capture_output=True,
                text=True,
                check=False,
            )
        except OSError as exc:
            return {"status": "UNKNOWN", "error": str(exc), "stdout": "", "stderr": ""}
        evidence = {
            "returncode": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
        }
        return {"status": "PASS" if result.returncode == 0 else "FAIL", **evidence}

    def discover_changes(self, project: Project, project_root: str) -> list[Change]:
        """Discover active OpenSpec changes for a registered project."""
        root = Path(project_root)
        changes_dir = root / project.openspec_path / "changes"

        if not changes_dir.exists() or not changes_dir.is_dir():
            logger.debug(f"No OpenSpec changes directory found at {changes_dir}")
            return []

        discovered: list[Change] = []
        now = utc_now()

        for item in sorted(changes_dir.iterdir()):
            if item.is_dir() and item.name != "archive" and not item.name.startswith("."):
                change_name = item.name
                artifacts = self._inspect_artifacts_on_disk(item)

                # Determine schema and stage if available
                cli_status = self._run_cli(["status", "--change", change_name], root)
                schema_name = (
                    cli_status.get("schemaName", "spec-driven") if cli_status else "spec-driven"
                )

                change = Change(
                    project_id=project.project_id,
                    name=change_name,
                    status=ChangeStatus.DISCOVERED,
                    schema_name=schema_name,
                    proposal_path=str(artifacts["proposal"]) if artifacts["proposal"] else None,
                    tasks_path=str(artifacts["tasks"]) if artifacts["tasks"] else None,
                    design_path=str(artifacts["design"]) if artifacts["design"] else None,
                    specs_paths=[str(p) for p in artifacts["specs"]],
                    last_readiness_status=ReadinessState.NOT_READY,
                    last_readiness_reasons=[],
                    discovered_at=now,
                    updated_at=now,
                )
                discovered.append(change)

        return discovered

    def evaluate_artifacts(
        self, project: Project, change_name: str, project_root: str
    ) -> dict[str, Any]:
        """Evaluate artifact presence and validity for a change."""
        root = Path(project_root)
        change_dir = root / project.openspec_path / "changes" / change_name

        if not change_dir.exists():
            return {
                "exists": False,
                "proposal_present": False,
                "tasks_present": False,
                "design_present": False,
                "specs_present": False,
                "specs_count": 0,
                "tasks_count": 0,
                "tasks_remaining": 0,
                "artifacts": {},
            }

        artifacts = self._inspect_artifacts_on_disk(change_dir)
        proposal_present = artifacts["proposal"] is not None
        tasks_present = artifacts["tasks"] is not None
        design_present = artifacts["design"] is not None
        specs_present = len(artifacts["specs"]) > 0

        # Extract tasks metrics if tasks file exists
        tasks_count = 0
        tasks_remaining = 0
        if artifacts["tasks"] and artifacts["tasks"].exists():
            try:
                content = artifacts["tasks"].read_text(encoding="utf-8")
                for line in content.splitlines():
                    trimmed = line.strip()
                    if trimmed.startswith("- [ ]") or trimmed.startswith("- [x]"):
                        tasks_count += 1
                        if trimmed.startswith("- [ ]"):
                            tasks_remaining += 1
            except Exception as e:
                logger.warning(f"Error reading tasks file for {change_name}: {e}")

        return {
            "exists": True,
            "proposal_present": proposal_present,
            "tasks_present": tasks_present,
            "design_present": design_present,
            "specs_present": specs_present,
            "specs_count": len(artifacts["specs"]),
            "tasks_count": tasks_count,
            "tasks_remaining": tasks_remaining,
            "artifacts": {
                "proposal": str(artifacts["proposal"]) if artifacts["proposal"] else None,
                "tasks": str(artifacts["tasks"]) if artifacts["tasks"] else None,
                "design": str(artifacts["design"]) if artifacts["design"] else None,
                "specs": [str(p) for p in artifacts["specs"]],
            },
        }

    def _inspect_artifacts_on_disk(self, change_dir: Path) -> dict[str, Any]:
        """Inspect artifact files directly on the filesystem."""
        proposal_file = change_dir / "proposal.md"
        tasks_file = change_dir / "tasks.md"
        design_file = change_dir / "design.md"
        specs_dir = change_dir / "specs"

        specs_files: list[Path] = []
        if specs_dir.exists() and specs_dir.is_dir():
            for s in specs_dir.rglob("*.md"):
                if s.is_file():
                    specs_files.append(s)

        return {
            "proposal": proposal_file if proposal_file.exists() else None,
            "tasks": tasks_file if tasks_file.exists() else None,
            "design": design_file if design_file.exists() else None,
            "specs": specs_files,
        }
