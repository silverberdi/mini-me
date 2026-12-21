import asyncio

import pytest

from minime.config import AppConfig, CliInvocationConfig, ProviderConfig
from minime.services.project_catalog_service import ProjectCatalogService


class _NativeSetup:
    integrations = [
        "propose",
        "apply-change",
        "continue-change",
        "update-change",
        "verify-change",
        "sync-specs",
        "archive-change",
    ]

    def inspect_cli(self):
        return {
            "available": True,
            "init_tools_supported": True,
            "project_scope_supported": True,
            "version": "test",
            "runtime_compatible": True,
        }

    def inspect_integrations(self, root, agents):
        return {
            "complete": True,
            "agents": agents,
            "root": str(root),
            "integrations": {"codex": self.integrations},
            "formats": {"codex": "skills"},
        }

    def discover_official_integrations(self, agents):
        integrations = {agent: self.integrations for agent in agents}
        return {
            "version": "test",
            "runtime_compatible": True,
            "integrations": integrations,
            "formats": {agent: "skills" for agent in agents},
        }


class _Capabilities:
    def __init__(self, provider_name, capabilities):
        self.provider_name = provider_name
        self.capabilities = capabilities

    async def discover_account_capabilities(self, timeout_seconds=10):
        return self.capabilities


def _config():
    codex = ProviderConfig(
        command="fake-codex",
        roles=["implementer", "reviewer"],
        file_edit_roles=["implementer"],
        read_only_roles=["reviewer"],
        invocation={
            "implementer": CliInvocationConfig(
                args=["exec", "-"], model="live-codex", effort="medium"
            ),
            "reviewer": CliInvocationConfig(
                args=["review", "-"], model="live-codex", effort="medium"
            ),
        },
    )
    return AppConfig(providers={"codex": codex})


def test_catalog_exposes_only_read_only_discovered_models(monkeypatch):
    import minime.services.project_catalog_service as catalog_module

    monkeypatch.setattr(catalog_module.shutil, "which", lambda _: "/bin/fake-codex")
    monkeypatch.setattr(
        catalog_module,
        "get_provider_adapter",
        lambda provider_id, config: _Capabilities(provider_id, {"models": {"live-codex": ["low", "medium"]}}),
    )

    catalog = asyncio.run(ProjectCatalogService(_config(), _NativeSetup()).agent_catalog())

    assert len(catalog["agents"]) == 1
    agent = catalog["agents"][0]
    assert agent["models"] == {"live-codex": ["low", "medium"]}
    assert agent["capability_status"] == "OBSERVED_READ_ONLY"
    assert agent["file_edit_roles"] == ["implementer"]
    assert agent["read_only_roles"] == ["reviewer"]
    assert agent["native_openspec_setup"] is True
    assert agent["openspec_runtime"]["runtime_compatible"] is True
    assert agent["native_workflows"] == [
        {"operation": name, "command": f"$openspec-{name}"}
        for name in _NativeSetup.integrations
    ]
    assert agent["available_skills"] == [f"openspec-{name}" for name in _NativeSetup.integrations]
    assert catalog["capability_discovery"].startswith("read-only")


def test_catalog_derives_legacy_role_capabilities_from_native_invocations(monkeypatch):
    import minime.services.project_catalog_service as catalog_module

    antigravity = ProviderConfig(
        command="agy",
        roles=["implementer", "reviewer"],
        invocation={
            "implementer": CliInvocationConfig(args=["--mode", "accept-edits", "--print={prompt}"]),
            "reviewer": CliInvocationConfig(args=["--mode", "plan", "--print={prompt}"]),
        },
    )
    config = AppConfig(providers={"antigravity": antigravity})
    monkeypatch.setattr(catalog_module.shutil, "which", lambda _: "/bin/agy")
    monkeypatch.setattr(
        catalog_module,
        "get_provider_adapter",
        lambda provider_id, config: _Capabilities(
            provider_id, {"models": {"gemini-3.8-flash-medium": ["medium"]}}
        ),
    )

    native = _NativeSetup()
    native.discover_official_integrations = lambda agents: {
        "version": "test",
        "integrations": {agent: ["apply-change"] for agent in agents},
    }
    catalog = asyncio.run(ProjectCatalogService(config, native).agent_catalog())

    agent = catalog["agents"][0]
    assert agent["file_edit_roles"] == ["implementer"]
    assert agent["read_only_roles"] == ["reviewer"]


def test_catalog_does_not_fabricate_models_when_discovery_fails(monkeypatch):
    import minime.services.project_catalog_service as catalog_module

    monkeypatch.setattr(catalog_module.shutil, "which", lambda _: "/bin/fake-codex")
    monkeypatch.setattr(
        catalog_module,
        "get_provider_adapter",
        lambda provider_id, config: _Capabilities(provider_id, {}),
    )

    catalog = asyncio.run(ProjectCatalogService(_config(), _NativeSetup()).agent_catalog())

    assert catalog["agents"][0]["models"] == {}
    assert catalog["agents"][0]["capability_status"] == "UNAVAILABLE"


def test_opencode_catalog_advertises_only_exposed_models(monkeypatch):
    """OpenCode catalog surfaces the adapter's discovered models with routes."""
    import minime.services.project_catalog_service as catalog_module

    opencode = ProviderConfig(
        command="opencode",
        roles=["implementer", "reviewer"],
        file_edit_roles=["implementer"],
        read_only_roles=["reviewer"],
        invocation={
            "implementer": CliInvocationConfig(args=["run", "{prompt}"]),
            "reviewer": CliInvocationConfig(args=["run", "{prompt}"]),
        },
    )
    config = AppConfig(providers={"opencode": opencode})
    monkeypatch.setattr(catalog_module.shutil, "which", lambda _: "/bin/opencode")
    monkeypatch.setattr(
        catalog_module,
        "get_provider_adapter",
        lambda provider_id, config: _Capabilities(
            provider_id,
            {
                "models": {
                    "deepseek/deepseek-flash": None,
                    "deepseek/deepseek-v4-pro": None,
                    "openrouter/deepseek/deepseek-v4-pro": None,
                },
                "model_routes": {
                    "deepseek/deepseek-flash": "deepseek_direct",
                    "deepseek/deepseek-v4-pro": "deepseek_direct",
                    "openrouter/deepseek/deepseek-v4-pro": "openrouter",
                },
            },
        ),
    )

    catalog = asyncio.run(ProjectCatalogService(config, _NativeSetup()).agent_catalog())

    assert len(catalog["agents"]) == 1
    agent = catalog["agents"][0]
    models = agent["models"]
    routes = agent["model_routes"]
    # Only identities OpenCode actually exposes are advertised.
    assert "deepseek-reasoner" not in models
    assert "deepseek-chat" not in models
    assert "deepseek/deepseek-flash" in models
    assert "deepseek/deepseek-v4-pro" in models
    assert "openrouter/deepseek/deepseek-v4-pro" in models
    # Routes distinguish direct API from OpenRouter.
    assert routes["deepseek/deepseek-v4-pro"] == "deepseek_direct"
    assert routes["openrouter/deepseek/deepseek-v4-pro"] == "openrouter"
    assert agent["native_openspec_setup"] is True
    assert agent["openspec_version"] == "test"
    assert all(item["command"].startswith("/openspec-") for item in agent["native_workflows"])


def test_opencode_model_alias_translates_direct_api_ids():
    """Legacy direct-API ids must map to OpenCode's canonical identities."""
    from minime.config import OPENCODE_DEEPSEEK_MODEL_ALIASES

    assert OPENCODE_DEEPSEEK_MODEL_ALIASES["deepseek-chat"] == "deepseek/deepseek-flash"
    assert OPENCODE_DEEPSEEK_MODEL_ALIASES["deepseek/deepseek-chat"] == "deepseek/deepseek-flash"
    # deepseek-reasoner (R1) is not exposed by the direct DeepSeek API; it routes
    # through OpenRouter to the actual R1 rather than a premium v4-pro substitute.
    assert OPENCODE_DEEPSEEK_MODEL_ALIASES["deepseek-reasoner"] == "openrouter/deepseek/deepseek-r1-0528"
    # Bare ids from earlier profiles also normalize to canonical full ids.
    assert OPENCODE_DEEPSEEK_MODEL_ALIASES["deepseek-flash"] == "deepseek/deepseek-flash"
    assert OPENCODE_DEEPSEEK_MODEL_ALIASES["deepseek-v4-pro"] == "deepseek/deepseek-v4-pro"
    assert "deepseek-garbage" not in OPENCODE_DEEPSEEK_MODEL_ALIASES


def test_catalog_distinguishes_incomplete_openspec_configuration(monkeypatch):
    import minime.services.project_catalog_service as catalog_module
    from minime.adapters.openspec import OpenSpecConfigurationIncomplete

    monkeypatch.setattr(catalog_module.shutil, "which", lambda _: "/bin/fake-codex")
    monkeypatch.setattr(
        catalog_module,
        "get_provider_adapter",
        lambda provider_id, config: _Capabilities(
            provider_id, {"models": {"live-codex": ["medium"]}}
        ),
    )
    native = _NativeSetup()

    def incomplete(_agents):
        raise OpenSpecConfigurationIncomplete("delivery=both is required")

    native.discover_official_integrations = incomplete
    catalog = asyncio.run(ProjectCatalogService(_config(), native).agent_catalog())

    agent = catalog["agents"][0]
    assert agent["native_openspec_setup"] is False
    assert agent["native_openspec_setup_status"] == "CONFIGURATION_INCOMPLETE"
    assert agent["native_openspec_setup_error"] == "delivery=both is required"
    assert agent["native_workflows"] == []
    assert agent["available_skills"] == []


def test_target_workspace_catalog_requires_the_full_official_integration_set(monkeypatch):
    import minime.services.project_catalog_service as catalog_module

    monkeypatch.setattr(catalog_module.shutil, "which", lambda _: "/bin/fake-codex")
    monkeypatch.setattr(
        catalog_module,
        "get_provider_adapter",
        lambda provider_id, config: _Capabilities(
            provider_id, {"models": {"live-codex": ["medium"]}}
        ),
    )

    catalog = asyncio.run(
        ProjectCatalogService(_config(), _NativeSetup()).agent_catalog("/verified/workspace")
    )

    assert catalog["agents"][0]["installed_integrations"]["complete"] is True
    assert catalog["agents"][0]["installed_integrations"]["integrations"]["codex"] == [
        *_NativeSetup.integrations
    ]


def test_profile_validation_fails_closed_when_runtime_is_not_compatible(monkeypatch):
    import minime.services.project_catalog_service as catalog_module
    from minime.domain.models import ProjectAgentProfile

    monkeypatch.setattr(catalog_module.shutil, "which", lambda _: "/bin/fake-codex")
    monkeypatch.setattr(
        catalog_module,
        "get_provider_adapter",
        lambda provider_id, config: _Capabilities(
            provider_id, {"models": {"live-codex": ["medium"]}}
        ),
    )
    native = _NativeSetup()
    native.discover_official_integrations = lambda agents: {
        "version": "1.13.1",
        "runtime_compatible": False,
        "compatibility_reason": "OpenSpec version must be exactly 2.4.1",
        "integrations": {agent: native.integrations for agent in agents},
        "formats": {agent: "skills" for agent in agents},
    }
    service = ProjectCatalogService(_config(), native)
    profiles = {
        "thinking": ProjectAgentProfile(
            agent_id="codex", model_id="live-codex", effort="medium"
        )
    }

    with pytest.raises(ValueError, match="official OpenSpec setup"):
        asyncio.run(service.validate_project_profiles(profiles))


def test_profile_admission_tolerates_missing_openspec_but_workflow_preflight_does_not(monkeypatch):
    import minime.services.project_catalog_service as catalog_module
    from minime.domain.models import ProjectAgentProfile

    monkeypatch.setattr(catalog_module.shutil, "which", lambda _: "/bin/fake-codex")
    monkeypatch.setattr(
        catalog_module,
        "get_provider_adapter",
        lambda provider_id, config: _Capabilities(
            provider_id, {"models": {"live-codex": ["medium"]}}
        ),
    )
    native = _NativeSetup()
    native.discover_official_integrations = lambda agents: {
        "version": "legacy",
        "runtime_compatible": False,
        "compatibility_reason": "isolated Node is unavailable",
        "integrations": {},
        "formats": {},
    }
    service = ProjectCatalogService(_config(), native)
    profiles = {
        "thinking": ProjectAgentProfile(
            agent_id="codex", model_id="live-codex", effort="medium"
        )
    }

    asyncio.run(service.validate_project_profiles(profiles, require_openspec=False))
    with pytest.raises(ValueError, match="official OpenSpec setup"):
        asyncio.run(service.validate_project_profiles(profiles, require_openspec=True))


def test_project_profile_workflows_and_skills_must_exist_in_target_workspace(monkeypatch):
    import minime.services.project_catalog_service as catalog_module
    from minime.domain.models import ProjectAgentProfile

    monkeypatch.setattr(catalog_module.shutil, "which", lambda _: "/bin/fake-codex")
    monkeypatch.setattr(
        catalog_module,
        "get_provider_adapter",
        lambda provider_id, config: _Capabilities(
            provider_id, {"models": {"live-codex": ["medium"]}}
        ),
    )
    service = ProjectCatalogService(_config(), _NativeSetup())
    profiles = {
        "thinking": ProjectAgentProfile(
            agent_id="codex",
            model_id="live-codex",
            effort="medium",
            workflows=["$openspec-propose"],
            skills=["openspec-propose"],
        )
    }

    asyncio.run(service.validate_project_profiles(profiles, "/verified/workspace"))

    profiles["thinking"].workflows = ["$openspec-sync-specs"]
    asyncio.run(service.validate_project_profiles(profiles, "/verified/workspace"))

    profiles["thinking"].workflows = ["$openspec-not-installed"]
    with pytest.raises(ValueError, match="unverified native workflows"):
        asyncio.run(service.validate_project_profiles(profiles, "/verified/workspace"))


def test_profile_validation_tolerates_null_effort_metadata(monkeypatch):
    """A model observed without effort tiers must not fail closed; a missing model still does."""
    import minime.services.project_catalog_service as catalog_module
    from minime.domain.models import ProjectAgentProfile

    opencode = ProviderConfig(
        command="opencode",
        roles=["reviewer"],
        file_edit_roles=[],
        read_only_roles=["reviewer"],
        invocation={"reviewer": CliInvocationConfig(args=["run", "{prompt}"])},
    )
    config = AppConfig(providers={"opencode": opencode})
    monkeypatch.setattr(catalog_module.shutil, "which", lambda _: "/bin/opencode")
    monkeypatch.setattr(
        catalog_module,
        "get_provider_adapter",
        lambda provider_id, config: _Capabilities(
            provider_id, {"models": {"deepseek/deepseek-flash": None}}
        ),
    )

    service = ProjectCatalogService(config, _NativeSetup())
    profiles = {
        "independent_review": ProjectAgentProfile(
            agent_id="opencode",
            model_id="deepseek/deepseek-flash",
            effort="medium",
            workflows=[],
            skills=[],
        )
    }

    # None effort metadata (OpenCode reports identity without effort tiers) is tolerated.
    asyncio.run(service.validate_project_profiles(profiles))

    # A model genuinely absent from the catalog still fails closed.
    profiles["independent_review"] = ProjectAgentProfile(
        agent_id="opencode",
        model_id="deepseek/deepseek-v4-pro",
        effort="medium",
        workflows=[],
        skills=[],
    )
    with pytest.raises(ValueError, match="not in the live opencode catalog"):
        asyncio.run(service.validate_project_profiles(profiles))


def test_text_only_provider_is_not_exposed_as_an_agent_capability():
    text_provider = ProviderConfig(
        type="api",
        command="text-api",
        roles=["implementer", "reviewer"],
        file_edit_roles=["implementer"],
        read_only_roles=["reviewer"],
        invocation={
            "implementer": CliInvocationConfig(args=["call"]),
            "reviewer": CliInvocationConfig(args=["call"]),
        },
    )
    catalog = ProjectCatalogService(
        AppConfig(providers={"text": text_provider}), _NativeSetup()
    )
    assert asyncio.run(catalog.agent_catalog())["agents"] == []


def test_profile_resolution_rejects_unavailable_prompt_transport():
    from minime.config import resolve_cli_invocation

    bad = ProviderConfig(
        command="codex",
        roles=["implementer"],
        invocation={
            "implementer": CliInvocationConfig(
                args=["exec"], prompt_transport="file", model="m", effort="medium"
            )
        },
    )
    with pytest.raises(ValueError, match="Unsupported prompt transport"):
        resolve_cli_invocation("codex", "implementer", AppConfig(providers={"codex": bad}))


def test_provider_catalog_separates_metadata_from_connections():
    catalog = ProjectCatalogService(_config(), _NativeSetup()).provider_catalog()

    github = next(item for item in catalog if item["id"] == "github")
    ado = next(item for item in catalog if item["id"] == "ado")
    assert set(github["responsibilities"]) == {"tickets", "git_pr"}
    assert "issues.list" in github["capabilities"]["tickets"]
    assert "pull_request.create" in github["capabilities"]["git_pr"]
    assert {field["name"] for field in github["fields"]} >= {
        "repository_url", "auth_mode", "app_id", "installation_id", "private_key"
    }
    assert all(field.get("write_only") for field in github["fields"] if field["name"] in {"app_id", "installation_id", "private_key"})
    assert ado["available"] is False
    assert not any("repository_url" in item for item in catalog)
    assert not hasattr(_config().github, "global_project_number")


def test_agent_catalog_caches_discovery_across_multiple_calls(monkeypatch):
    import minime.services.project_catalog_service as catalog_module

    call_count = 0

    class CountingCapabilities:
        async def discover_account_capabilities(self, timeout_seconds=10):
            nonlocal call_count
            call_count += 1
            return {"models": {"live-codex": ["medium"]}}

    monkeypatch.setattr(catalog_module.shutil, "which", lambda _: "/bin/fake-codex")
    monkeypatch.setattr(
        catalog_module,
        "get_provider_adapter",
        lambda provider_id, config: CountingCapabilities(),
    )

    service = ProjectCatalogService(_config(), _NativeSetup())
    res1 = asyncio.run(service.agent_catalog())
    res2 = asyncio.run(service.agent_catalog())

    assert call_count == 1
    assert res1 == res2


def test_opencode_adapter_filters_models_to_configured_providers_only(monkeypatch):
    from minime.adapters.provider_adapter import OpenCodeProviderAdapter

    adapter = OpenCodeProviderAdapter()

    # Mock _get_configured_providers to return only 'openrouter'
    monkeypatch.setattr(adapter, "_get_configured_providers", lambda: {"openrouter"})
    monkeypatch.setattr(adapter, "check_cli_present", lambda: True)

    raw_output = b"\n".join([
        b"openrouter/~anthropic/claude-fable-latest",
        b"openrouter/~deepseek/deepseek-pro-latest",
        b"deepseek/deepseek-chat",
        b"opencode/beam-free",
        b"ollama/gemma4:latest",
    ])

    class FakeProc:
        returncode = 0
        async def communicate(self):
            return raw_output, b""

    async def fake_subprocess_exec(*args, **kwargs):
        return FakeProc()

    monkeypatch.setattr(
        "asyncio.create_subprocess_exec",
        fake_subprocess_exec,
    )
    monkeypatch.setattr("shutil.which", lambda _: "/bin/opencode")

    caps = asyncio.run(adapter.discover_account_capabilities())
    models = caps.get("models", {})

    assert "openrouter/~anthropic/claude-fable-latest" in models
    assert "openrouter/~deepseek/deepseek-pro-latest" in models
    assert "deepseek/deepseek-chat" not in models
    assert "opencode/beam-free" not in models
    assert "ollama/gemma4:latest" not in models

