"""Controlled checks for provider authorization and demonstrated capability."""

import pytest

from minime.config import (
    AppConfig,
    CliInvocationConfig,
    ProjectConfig,
    ProviderConfig,
    StageProfileConfig,
    StageProfileError,
    resolve_stage_profile,
)
from minime.services.provider_registry import CanonicalProfileResolver


def _execution_app() -> AppConfig:
    return AppConfig(
        providers={
            "deepseek": ProviderConfig(
                type="cli",
                command="opencode",
                roles=["implementer"],
                file_edit_roles=["implementer"],
                invocation={
                    "implementer": CliInvocationConfig(args=["run", "{prompt}"])
                },
            )
        }
    )


def test_authorized_capable_deepseek_route_can_execute_apply(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "controlled-test-only")
    project = ProjectConfig(
        repository="test-org/test-repo",
        external_providers_allowed=["deepseek"],
        stage_profiles={
            "APPLY": StageProfileConfig(
                provider="deepseek", model="deepseek-flash", effort="medium"
            )
        },
    )

    resolved = resolve_stage_profile(project, "APPLY", app_config=_execution_app())

    assert resolved.provider == "deepseek"
    assert resolved.model == "deepseek-flash"
    assert resolved.cli_invocation is not None


def test_discovered_route_without_explicit_capability_is_rejected():
    class Row:
        provider_id = "openrouter"
        harness_id = "opencode"
        canonical_model_id = "openrouter/deepseek/deepseek-chat"
        origin = "discovered"
        discovery_status = "available"
        is_enabled = True
        diagnostic_code = "ok"
        last_observed_at = None
        capabilities = {"model_route": "openrouter"}

    class Repo:
        def get(self, *_args, **_kwargs):
            return Row()

    with pytest.raises(ValueError, match="missing capability"):
        CanonicalProfileResolver(Repo()).resolve(
            "thinker",
            {
                "provider_id": "openrouter",
                "harness_id": "opencode",
                "canonical_model_id": Row.canonical_model_id,
                "route": "openrouter",
            },
        )


def test_unauthorized_provider_is_rejected_even_with_role_capability():
    project = ProjectConfig(
        repository="test-org/test-repo",
        external_providers_allowed=["codex"],
        stage_profiles={
            "APPLY": StageProfileConfig(provider="deepseek", model="deepseek-flash")
        },
    )

    with pytest.raises(StageProfileError, match="PROVIDER_NOT_ALLOWED"):
        resolve_stage_profile(project, "APPLY", app_config=_execution_app())


def test_authorized_openrouter_route_uses_common_capability_validation():
    app = AppConfig(
        providers={
            "openrouter": ProviderConfig(
                type="cli",
                command="opencode",
                roles=["implementer"],
                file_edit_roles=["implementer"],
                invocation={
                    "implementer": CliInvocationConfig(args=["run", "{prompt}"])
                },
            )
        }
    )
    project = ProjectConfig(
        repository="test-org/test-repo",
        external_providers_allowed=["openrouter"],
        stage_profiles={
            "APPLY": StageProfileConfig(
                provider="openrouter", model="deepseek/deepseek-r1-0528"
            )
        },
    )

    resolved = resolve_stage_profile(project, "APPLY", app_config=app)

    assert resolved.provider == "openrouter"
    assert resolved.model == "deepseek/deepseek-r1-0528"
