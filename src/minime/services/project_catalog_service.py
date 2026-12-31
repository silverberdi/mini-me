"""Read-only metadata and locally verifiable project capability catalogs."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from typing import Any

from minime.adapters.openspec import OpenSpecAdapter, OpenSpecConfigurationIncomplete
from minime.adapters.provider_adapter import get_provider_adapter
from minime.config import (
    SUPPORTED_PROVIDER_EFFORTS,
    SUPPORTED_PROVIDER_MODELS,
    AppConfig,
    agy_model_effort_variant,
    load_config,
    resolve_cli_invocation,
)
from minime.services.project_profile_independence import validate_independent_project_profiles


class ProjectCatalogService:
    """Expose selectable metadata without persisting connections or probing inference."""

    @classmethod
    def clear_cache(cls) -> None:
        """Compatibility no-op; selection catalogs are no longer cached."""
        return None

    PROVIDERS = (
        {
            "id": "github",
            "responsibilities": ["tickets", "git_pr"],
            "capabilities": {
                "tickets": ["issues.list", "issues.read", "issues.create", "issues.comment", "issues.close"],
                "git_pr": ["repository.verify", "branch.read", "branch.create", "git.push", "pull_request.create", "pull_request.read", "pull_request.merge_observe"],
            },
            "auth_modes": ["environment_app", "project_app"],
            "fields": [
                {
                    "name": "repository_url",
                    "type": "https_repository_url",
                    "required_for": ["tickets", "git_pr"],
                },
                {
                    "name": "auth_mode",
                    "type": "enum",
                    "values": ["environment_app", "project_app"],
                    "required_for": ["tickets", "git_pr"],
                },
                {
                    "name": "app_id",
                    "type": "string",
                    "required_when": {"auth_mode": "project_app"},
                    "write_only": True,
                },
                {
                    "name": "installation_id",
                    "type": "string",
                    "required_when": {"auth_mode": "project_app"},
                    "write_only": True,
                },
                {
                    "name": "private_key",
                    "type": "pem_private_key",
                    "required_when": {"auth_mode": "project_app"},
                    "write_only": True,
                },
            ],
            "available": True,
        },
        {
            "id": "ado",
            "responsibilities": [],
            "capabilities": {"tickets": [], "git_pr": []},
            "auth_modes": [],
            "required_fields": [],
            "available": False,
        },
    )

    def __init__(self, config: AppConfig | None = None, openspec: OpenSpecAdapter | None = None):
        self.config = config or load_config()
        self.openspec = openspec or OpenSpecAdapter()

    @staticmethod
    def _canonical_openspec_operations(
        provider_id: str, integration_format: str | None, names: set[str]
    ) -> set[str]:
        if provider_id == "antigravity" and integration_format != "skills":
            return names
        skill_operations = {
            "apply-change": "apply",
            "continue-change": "continue",
            "update-change": "update",
            "verify-change": "verify",
            "sync-specs": "sync",
            "archive-change": "archive",
        }
        return {skill_operations.get(name, name) for name in names}

    @classmethod
    def _has_required_openspec_operations(
        cls, provider_id: str, integration_format: str | None, names: set[str]
    ) -> bool:
        required = {"propose", "apply", "continue", "update", "verify", "sync", "archive"}
        operations = cls._canonical_openspec_operations(provider_id, integration_format, names)
        if required.issubset(operations):
            return True
        codex_cli_minimum = {"propose", "apply", "update", "sync", "archive"}
        return provider_id == "codex" and codex_cli_minimum.issubset(operations)

    def provider_catalog(self) -> list[dict[str, Any]]:
        """Return provider definitions only; no project connection can enter this response."""
        return [dict(item) for item in self.PROVIDERS]

    def selection_catalog(self, registry_models: list[Any]) -> dict[str, Any]:
        """Build the project selector from persisted observations only.

        Explicit administrative refresh is the only path allowed to invoke
        provider discovery.  Opening a project modal must remain a bounded
        PostgreSQL/configuration read, so this method deliberately does not
        call adapters, OpenSpec discovery, or external services.
        """
        agents: list[dict[str, Any]] = []
        rows_by_harness: dict[str, list[Any]] = {}
        for row in registry_models:
            harness_id = str(getattr(row, "harness_id", "")).strip().lower()
            if harness_id:
                rows_by_harness.setdefault(harness_id, []).append(row)

        for provider_id, provider in sorted(self.config.providers.items()):
            if not provider.enabled or provider.type != "cli":
                continue
            canonical_provider = "antigravity" if provider_id == "agy" else provider_id
            invocation_profiles: dict[str, dict[str, str]] = {}
            for role in provider.roles:
                invocation = provider.invocation.get(role)
                if invocation is None:
                    continue
                try:
                    resolved = resolve_cli_invocation(provider_id, role, self.config)
                except ValueError:
                    continue
                invocation_profiles[role] = {
                    "transport": resolved.prompt_transport,
                    "executable": resolved.executable,
                }

            file_edit_roles, read_only_roles = self._observed_role_capabilities(
                canonical_provider, provider, invocation_profiles
            )
            models: dict[str, list[str] | None] = {}
            model_routes: dict[str, str] = {}

            # Native integrations have a local contract catalog and are not
            # gated by external-provider registry rows.  Persisted observations
            # override the local effort vocabulary when available.
            if canonical_provider in {"codex", "antigravity"}:
                for model_id in SUPPORTED_PROVIDER_MODELS.get(canonical_provider, {}):
                    variant_effort = agy_model_effort_variant(model_id)
                    models[model_id] = [variant_effort] if variant_effort else sorted(
                        SUPPORTED_PROVIDER_EFFORTS.get(canonical_provider, {"medium"})
                    )

            for row in rows_by_harness.get(canonical_provider, []):
                if not getattr(row, "is_enabled", False) or getattr(row, "discovery_status", "") != "available":
                    continue
                model_id = str(getattr(row, "canonical_model_id", "")).strip().lower()
                if not model_id:
                    continue
                capabilities = getattr(row, "capabilities", None) or {}
                efforts = capabilities.get("supported_efforts")
                models[model_id] = (
                    sorted({str(value).lower() for value in efforts if value})
                    if isinstance(efforts, (list, tuple, set)) and efforts
                    else models.get(model_id) or ["medium"]
                )
                route = capabilities.get("model_route")
                if isinstance(route, str) and route.strip():
                    model_routes[model_id] = route.strip()

            agents.append({
                "id": canonical_provider,
                "executable": provider.command,
                "available": True,
                "capability_status": "NATIVE_CONFIGURED" if canonical_provider in {"codex", "antigravity"} else "PERSISTED_OBSERVED",
                "roles": [role for role in provider.roles if role in invocation_profiles],
                "invocations": invocation_profiles,
                "file_edit_roles": sorted(set(file_edit_roles) & set(invocation_profiles)),
                "read_only_roles": sorted(set(read_only_roles) & set(invocation_profiles)),
                "models": models,
                "model_routes": model_routes,
                "native_openspec_setup": False,
                "native_openspec_setup_status": "UNOBSERVED",
                "openspec_runtime": {},
                "installed_integrations": None,
            })

        return {
            "agents": agents,
            "capability_discovery": "persisted selection catalog; no CLI or provider discovery was invoked",
        }

    @staticmethod
    def _observed_role_capabilities(provider_id: str, provider, invocation_profiles: dict[str, Any]) -> tuple[set[str], set[str]]:
        """Preserve capability semantics for older configs that omitted role lists.

        The fallback is intentionally narrow: it recognizes only the native
        invocation shapes already configured for the provider. It never grants
        a capability from the provider's broad role list alone.
        """
        file_edit_roles = set(provider.file_edit_roles)
        read_only_roles = set(provider.read_only_roles)
        for role in invocation_profiles:
            invocation = provider.invocation.get(role)
            args = list(invocation.args) if invocation is not None else []
            if provider_id in {"antigravity", "agy"}:
                mode = None
                for index, argument in enumerate(args):
                    if argument == "--mode" and index + 1 < len(args):
                        mode = args[index + 1]
                    elif argument.startswith("--mode="):
                        mode = argument.split("=", 1)[1]
                if role == "implementer" and mode == "accept-edits":
                    file_edit_roles.add(role)
                if role == "reviewer" and mode == "plan":
                    read_only_roles.add(role)
            elif provider_id == "codex":
                operation = args[0] if args else None
                if role == "implementer" and operation in {"exec", "apply"}:
                    file_edit_roles.add(role)
                if role == "reviewer" and operation in {"review", "verify"}:
                    read_only_roles.add(role)
            elif provider_id == "opencode":
                if role in {"thinker", "implementer"}:
                    file_edit_roles.add(role)
                if role == "reviewer":
                    read_only_roles.add(role)
        return file_edit_roles, read_only_roles

    async def agent_catalog(
        self,
        project_root: str | Path | None = None,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        agents: list[dict[str, Any]] = []
        for provider_id, provider in sorted(self.config.providers.items()):
            executable_name = (provider.command or "").strip().split(maxsplit=1)
            if not provider.enabled or provider.type != "cli" or not executable_name:
                continue
            executable = shutil.which(executable_name[0])
            if executable is None:
                continue

            invocation_profiles: dict[str, dict[str, str]] = {}
            for role in provider.roles:
                invocation = provider.invocation.get(role)
                if invocation is None:
                    continue
                try:
                    resolved = resolve_cli_invocation(provider_id, role, self.config)
                except ValueError:
                    continue
                invocation_profiles[role] = {
                    "transport": resolved.prompt_transport,
                    "executable": resolved.executable,
                }

            capabilities: dict[str, Any] = {}
            capability_status = "UNAVAILABLE"
            if provider_id in {"codex", "antigravity", "opencode"}:
                try:
                    adapter = get_provider_adapter(provider_id, self.config)
                    capabilities = await asyncio.wait_for(
                        adapter.discover_account_capabilities(timeout_seconds=10), timeout=11
                    )
                    if capabilities.get("models"):
                        capability_status = "OBSERVED_READ_ONLY"
                except (OSError, RuntimeError, TimeoutError, ValueError):
                    capabilities = {}

            models: dict[str, list[str] | None] = {}
            observed_models = capabilities.get("models", {})
            if isinstance(observed_models, dict):
                for model, efforts in observed_models.items():
                    if isinstance(model, str):
                        models[model] = sorted(
                            {str(value).lower() for value in efforts if value}
                        ) if isinstance(efforts, list) else None
            elif isinstance(observed_models, list):
                effort_map = capabilities.get("model_efforts", {})
                for model in observed_models:
                    if isinstance(model, str):
                        effort = effort_map.get(model) if isinstance(effort_map, dict) else None
                        models[model] = [str(effort)] if effort else None

            entry: dict[str, Any] = {
                "id": provider_id,
                "executable": executable,
                "available": True,
                "capability_status": capability_status,
                "roles": [role for role in provider.roles if role in invocation_profiles],
                "invocations": invocation_profiles,
                "file_edit_roles": sorted(
                    self._observed_role_capabilities(provider_id, provider, invocation_profiles)[0]
                    & set(invocation_profiles)
                ),
                "read_only_roles": sorted(
                    self._observed_role_capabilities(provider_id, provider, invocation_profiles)[1]
                    & set(invocation_profiles)
                ),
                "models": models,
                "model_routes": capabilities.get("model_routes", {}),
                "native_openspec_setup": False,
                "native_openspec_setup_status": "UNOBSERVED",
                "openspec_runtime": {},
            }
            if provider_id in {"codex", "antigravity"}:
                official: dict[str, Any] = {}
                try:
                    official = self.openspec.discover_official_integrations([provider_id])
                    entry["native_openspec_setup_status"] = (
                        "OBSERVED" if official else "UNOBSERVED"
                    )
                except OpenSpecConfigurationIncomplete as exc:
                    entry["native_openspec_setup_status"] = "CONFIGURATION_INCOMPLETE"
                    entry["native_openspec_setup_error"] = str(exc)
                except (OSError, RuntimeError, TimeoutError, ValueError):
                    entry["native_openspec_setup_status"] = "UNAVAILABLE"
                    official = {}
                runtime = {
                    key: official.get(key)
                    for key in (
                        "cli_path",
                        "node_path",
                        "version",
                        "node_version",
                        "runtime_compatible",
                        "compatibility_reason",
                    )
                    if key in official
                }
                entry["openspec_runtime"] = runtime
                entry["native_openspec_setup"] = bool(
                    official and official.get("runtime_compatible") is True
                )
                entry["openspec_version"] = official.get("version")
                official_operations = official.get("integrations", {}).get(provider_id, [])
                official_format = official.get("formats", {}).get(provider_id)
                operations = official_operations
                integration_format = official_format
                if not entry["native_openspec_setup"]:
                    # Never advertise skills/workflows from an incompatible or
                    # unobservable runtime.  The profile gate also rejects it;
                    # hiding the surface prevents callers from treating metadata
                    # as usable capability before that gate runs.
                    operations = []
                    integration_format = None
                if project_root is not None:
                    installed = self.openspec.inspect_integrations(
                        project_root, [provider_id]
                    )
                    installed_operations = installed.get("integrations", {}).get(provider_id, [])
                    installed_format = installed.get("formats", {}).get(provider_id)
                    installed["complete"] = bool(installed.get("complete")) and (
                        entry["native_openspec_setup"]
                        and
                        self._has_required_openspec_operations(
                            provider_id, installed_format, set(installed_operations)
                        )
                        and self._has_required_openspec_operations(
                            provider_id, official_format, set(official_operations)
                        )
                    )
                    entry["installed_integrations"] = installed
                    if installed["complete"]:
                        operations = installed_operations
                        integration_format = installed_format
                if provider_id == "codex":
                    entry["native_workflows"] = [
                        {"operation": name, "command": f"$openspec-{name}"}
                        for name in operations
                    ]
                    entry["available_skills"] = [f"openspec-{name}" for name in operations]
                elif integration_format == "skills":
                    entry["native_workflows"] = [
                        {"operation": name, "command": f"/openspec-{name}"}
                        for name in operations
                    ]
                    entry["available_skills"] = [f"openspec-{name}" for name in operations]
                else:
                    entry["native_workflows"] = [
                        {"operation": name, "command": f"/opsx-{name}"}
                        for name in operations
                    ]
                    entry["available_skills"] = []
                if project_root is None:
                    entry["installed_integrations"] = None
            elif provider_id == "opencode":
                official: dict[str, Any] = {}
                try:
                    official = self.openspec.discover_official_integrations([provider_id])
                    entry["native_openspec_setup_status"] = (
                        "OBSERVED" if official.get("runtime_compatible") else "INCOMPATIBLE"
                    )
                except (OSError, RuntimeError, TimeoutError, ValueError):
                    entry["native_openspec_setup_status"] = "UNAVAILABLE"
                entry["native_openspec_setup"] = bool(official.get("runtime_compatible"))
                entry["openspec_version"] = official.get("version")
                entry["openspec_runtime"] = {
                    key: official.get(key)
                    for key in (
                        "cli_path",
                        "node_path",
                        "node_version",
                        "runtime_compatible",
                        "compatibility_reason",
                    )
                    if key in official
                }
                operations = official.get("integrations", {}).get(provider_id, [])
                if not entry["native_openspec_setup"]:
                    operations = []
                entry["native_workflows"] = [
                    {"operation": name, "command": f"/openspec-{name}"}
                    for name in operations
                ]
                entry["available_skills"] = [f"openspec-{name}" for name in operations]
                if project_root is not None:
                    installed = self.openspec.inspect_integrations(project_root, [provider_id])
                    installed["complete"] = bool(installed.get("complete")) and bool(
                        official.get("runtime_compatible")
                    ) and self._has_required_openspec_operations(
                        provider_id, installed.get("formats", {}).get(provider_id), set(
                            installed.get("integrations", {}).get(provider_id, [])
                        )
                    )
                    entry["installed_integrations"] = installed
                else:
                    entry["installed_integrations"] = None
            agents.append(entry)

        result = {
            "agents": agents,
            "capability_discovery": "read-only; no inference or provider probe was invoked",
        }
        return result

    async def validate_project_profiles(
        self, profiles: dict[str, Any], project_root: str | Path | None = None
    ) -> None:
        """Fail closed unless every selected profile is observed and usable locally."""
        catalog = await self.agent_catalog(project_root)
        agents = {item["id"]: item for item in catalog["agents"]}
        role_map = {
            "thinking": ("implementer", "file_edit_roles"),
            "execution": ("implementer", "file_edit_roles"),
            "independent_review": ("reviewer", "read_only_roles"),
            "fallback": ("implementer", "file_edit_roles"),
        }
        for profile_name, profile in profiles.items():
            provider_id = profile.agent_id.strip().lower()
            provider_id = "antigravity" if provider_id == "agy" else provider_id
            agent = agents.get(provider_id)
            if agent is None:
                raise ValueError(f"Selected agent '{provider_id}' is not locally available")
            invocation_role, capability_field = role_map[profile_name]
            if invocation_role not in agent["roles"] or invocation_role not in agent["invocations"]:
                raise ValueError(
                    f"Selected agent '{provider_id}' has no verified {invocation_role} invocation"
                )
            if invocation_role not in agent[capability_field]:
                raise ValueError(
                    f"Selected agent '{provider_id}' is not verified for {profile_name} file capability"
                )
            if agent["capability_status"] != "OBSERVED_READ_ONLY":
                raise ValueError(f"Selected agent '{provider_id}' model catalog is unobservable")
            if profile.model_id not in agent["models"]:
                raise ValueError(
                    f"Model '{profile.model_id}' for profile '{profile_name}' "
                    f"is not in the live {provider_id} catalog"
                )
            supported_efforts = agent["models"].get(profile.model_id)
            # A model observed without effort metadata (e.g. OpenCode reports the
            # identity but not its effort tiers) must not fail closed — only an
            # explicitly-advertised effort list is authoritative for the check.
            if supported_efforts is not None and profile.effort.lower() not in supported_efforts:
                raise ValueError(
                    f"Effort '{profile.effort}' for profile '{profile_name}' "
                    f"is not in the live {provider_id} catalog"
                )
            if provider_id in {"codex", "antigravity"} and not agent["native_openspec_setup"]:
                raise ValueError(
                    f"Selected agent '{provider_id}' has no verified official OpenSpec setup"
                )
            runtime = agent.get("openspec_runtime")
            if provider_id in {"codex", "antigravity", "opencode"} and (
                not isinstance(runtime, dict) or runtime.get("runtime_compatible") is not True
            ):
                raise ValueError(
                    f"Selected agent '{provider_id}' has no compatible observed OpenSpec runtime"
                )
            installed = agent.get("installed_integrations")
            if project_root is not None and (
                not isinstance(installed, dict) or not installed.get("complete")
            ):
                raise ValueError(
                    f"Selected agent '{provider_id}' does not have a complete official OpenSpec installation in the project workspace or its supported machine-wide skill scope"
                )
            workflow_commands = {
                item["command"] for item in agent.get("native_workflows", [])
            } | {
                item["operation"] for item in agent.get("native_workflows", [])
            }
            if project_root is not None:
                installed_names = set(installed.get("integrations", {}).get(provider_id, []))
                if provider_id in {"codex", "opencode"}:
                    prefixes = ["$openspec-"]
                elif installed.get("formats", {}).get(provider_id) == "skills":
                    prefixes = ["/openspec-"]
                else:
                    prefixes = ["/opsx-"]
                workflow_commands |= {
                    prefix + name for prefix in prefixes for name in installed_names
                } | installed_names

            # Expand all command variants (with/without prefix, with/without -change/-specs)
            expanded_commands = set(workflow_commands)
            modern_skill_integration = (
                provider_id == "antigravity"
                and installed is not None
                and installed.get("formats", {}).get(provider_id) == "skills"
            )
            for cmd in list(workflow_commands):
                clean = (
                    cmd.replace("$openspec-", "")
                    .replace("/opsx-", "")
                    .replace("/openspec-", "")
                )
                expanded_commands.add(clean)
                expanded_commands.add(clean.replace("-change", ""))
                expanded_commands.add(clean.replace("-specs", ""))
                expanded_commands.add(f"$openspec-{clean}")
                expanded_commands.add(f"/opsx-{clean}")
                expanded_commands.add(f"/openspec-{clean}")
                operation_aliases = {
                    "apply": "apply-change",
                    "continue": "continue-change",
                    "update": "update-change",
                    "verify": "verify-change",
                    "sync": "sync-specs",
                    "archive": "archive-change",
                }
                canonical = operation_aliases.get(clean)
                if canonical:
                    expanded_commands.add(canonical)
                    if modern_skill_integration:
                        expanded_commands.add(f"/openspec-{canonical}")
                        expanded_commands.add(f"/opsx-{clean}")
                    else:
                        expanded_commands.add(f"/opsx-{clean}")
                    if provider_id in {"codex", "opencode"}:
                        expanded_commands.add(f"$openspec-{canonical}")
                reverse_aliases = {value: key for key, value in operation_aliases.items()}
                alias = reverse_aliases.get(clean)
                if alias:
                    expanded_commands.add(alias)
                    if modern_skill_integration:
                        expanded_commands.add(f"/openspec-{alias}")
                    expanded_commands.add(f"/opsx-{alias}")
                if not clean.endswith("-change") and not clean.endswith("-specs"):
                    expanded_commands.add(f"$openspec-{clean}-change")
                    expanded_commands.add(f"/opsx-{clean}-change")
                    expanded_commands.add(f"/openspec-{clean}-change")
                    expanded_commands.add(f"{clean}-change")

            unsupported_workflows = set(profile.workflows) - expanded_commands
            if unsupported_workflows:
                raise ValueError(
                    f"Profile '{profile_name}' requests unverified native workflows: "
                    + ", ".join(sorted(unsupported_workflows))
                )

            # Auto-normalize profile workflows and skills to target provider convention
            if provider_id == "antigravity":
                modern_skills = any(
                    item.get("command", "").startswith("/openspec-")
                    for item in agent.get("native_workflows", [])
                )
                if modern_skills:
                    skill_aliases = {
                        "apply": "apply-change",
                        "continue": "continue-change",
                        "update": "update-change",
                        "verify": "verify-change",
                        "sync": "sync-specs",
                        "archive": "archive-change",
                    }
                    profile.workflows = [
                        "/openspec-"
                        + skill_aliases.get(
                            w.replace("$openspec-", "")
                            .replace("/opsx-", "")
                            .replace("/openspec-", ""),
                            w.replace("$openspec-", "")
                            .replace("/opsx-", "")
                            .replace("/openspec-", ""),
                        )
                        for w in profile.workflows
                    ]
                else:
                    profile.workflows = [
                        f"/opsx-{w.replace('$openspec-', '').replace('/opsx-', '').replace('-change', '')}"
                        for w in profile.workflows
                    ]
                profile.skills = []
            elif provider_id == "codex":
                skill_aliases = {
                    "apply": "apply-change",
                    "continue": "continue-change",
                    "update": "update-change",
                    "verify": "verify-change",
                    "sync": "sync-specs",
                    "archive": "archive-change",
                }
                profile.workflows = [
                    "$openspec-"
                    + skill_aliases.get(
                        w.replace("$openspec-", "")
                        .replace("/opsx-", "")
                        .replace("/openspec-", ""),
                        w.replace("$openspec-", "")
                        .replace("/opsx-", "")
                        .replace("/openspec-", ""),
                    )
                    for w in profile.workflows
                ]
                profile.skills = [w.lstrip("$") for w in profile.workflows]
            elif provider_id == "opencode":
                profile.workflows = [
                    w if w.startswith("$openspec-") else f"$openspec-{w.replace('/opsx-', '')}"
                    for w in profile.workflows
                ]
                profile.skills = [
                    w.lstrip("$") for w in profile.workflows
                ]
        validate_independent_project_profiles(profiles)
