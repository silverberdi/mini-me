"""Focused parameterized and admission tests for Issue #853 canonical profile reconciliation."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import minime.api.app as api_module
from minime.config import AppConfig, CliInvocationConfig, ProviderConfig
from minime.db.models import (
    Base,
    ProjectManagedRepositoryBindingModel,
    ProjectModel,
    ProviderModelRegistryModel,
)
from minime.db.repository import PostgresPersistenceUnitOfWork
from minime.domain.models import ProjectAgentProfile
from minime.services.agent_runner import CliAgentRunner
from minime.services.project_profile_independence import validate_independent_project_profiles
from minime.services.provider_registry import CanonicalProfileResolver


def _test_config() -> AppConfig:
    return AppConfig(
        providers={
            "codex": ProviderConfig(
                command="codex",
                roles=["implementer", "reviewer"],
                invocation={
                    "implementer": CliInvocationConfig(args=["exec"]),
                    "reviewer": CliInvocationConfig(args=["review"]),
                },
            ),
            "antigravity": ProviderConfig(
                command="agy",
                roles=["implementer", "reviewer"],
                invocation={
                    "implementer": CliInvocationConfig(args=["apply"]),
                    "reviewer": CliInvocationConfig(args=["verify"]),
                },
            ),
            "opencode": ProviderConfig(
                command="opencode",
                roles=["implementer", "reviewer"],
                invocation={
                    "implementer": CliInvocationConfig(args=["run"]),
                    "reviewer": CliInvocationConfig(args=["run"]),
                },
            ),
        }
    )


def _catalog_row(
    *,
    provider_id: str,
    harness_id: str,
    model_id: str,
    route: str,
    account_fingerprint: str = "acct-verified",
    native_operations: list[str] | None = None,
    is_enabled: bool = True,
    discovery_status: str = "available",
    diagnostic_code: str = "ok",
) -> SimpleNamespace:
    return SimpleNamespace(
        provider_id=provider_id,
        harness_id=harness_id,
        canonical_model_id=model_id,
        origin="discovered",
        is_enabled=is_enabled,
        discovery_status=discovery_status,
        diagnostic_code=diagnostic_code,
        last_observed_at=None,
        capabilities={
            "model_route": route,
            "account_fingerprint": account_fingerprint,
            "native_operations": native_operations if native_operations is not None else ["apply", "verify"],
            "thinking": True,
            "workflow": True,
            "file_edit": True,
            "read_only_review": True,
        },
    )


class _InMemoryRegistryRepo:
    def __init__(self, rows: list[SimpleNamespace]):
        self._rows = rows

    def get(self, provider_id: str, harness_id: str, model_id: str):
        for row in self._rows:
            if (
                row.provider_id.lower() == provider_id.lower()
                and row.harness_id.lower() == harness_id.lower()
                and row.canonical_model_id.lower() == model_id.lower()
            ):
                return row
        return None

    def list(self):
        return list(self._rows)


@pytest.mark.parametrize("role_name", ["thinking", "execution", "independent_review", "fallback"])
@pytest.mark.parametrize(
    ("agent_id", "expected_provider", "expected_harness", "model_id", "expected_route"),
    [
        ("codex", "codex", "codex", "gpt-5.6-luna", "native"),
        ("antigravity", "antigravity", "antigravity", "claude-sonnet-4-5-medium", "native"),
        ("opencode", "opencode", "opencode", "opencode/beam-free", "opencode_native"),
        ("opencode", "openrouter", "opencode", "openrouter/deepseek/deepseek-r1-0528", "openrouter"),
        ("opencode", "deepseek", "opencode", "deepseek/deepseek-flash", "deepseek_direct"),
        # Newly enabled model on an existing integration works without code changes
        ("opencode", "openrouter", "opencode", "openrouter/qwen/qwen3-coder", "openrouter"),
    ],
)
def test_four_roles_by_supported_integration_preserve_exact_identity(
    role_name: str,
    agent_id: str,
    expected_provider: str,
    expected_harness: str,
    model_id: str,
    expected_route: str,
):
    repo = _InMemoryRegistryRepo(
        [
            _catalog_row(
                provider_id=expected_provider,
                harness_id=expected_harness,
                model_id=model_id,
                route=expected_route,
            )
        ]
        if expected_harness == "opencode"
        else []
    )
    # Build 4-role set using native codex for the other 3 roles so only target role varies
    profiles = {
        "thinking": {"agent_id": "codex", "model_id": "gpt-5.6-luna", "effort": "medium"},
        "execution": {"agent_id": "codex", "model_id": "gpt-5.6-luna", "effort": "medium"},
        "independent_review": {"agent_id": "codex", "model_id": "gpt-5.4", "effort": "medium"},
        "fallback": {"agent_id": "codex", "model_id": "gpt-5.5-mini", "effort": "medium"},
    }
    profiles[role_name] = {
        "agent_id": agent_id,
        "provider_id": expected_provider,
        "harness_id": expected_harness,
        "model_id": model_id,
        "route": expected_route,
        "account_fingerprint": "acct-verified",
        "effort": "medium",
    }
    runner = CliAgentRunner.for_project_profiles(
        profiles, config=_test_config(), provider_model_repository=repo
    )
    key_provider = "antigravity" if expected_harness == "antigravity" else expected_harness
    resolved = runner.profiles[(role_name, key_provider)]
    assert resolved.canonical_provider_id == expected_provider
    assert resolved.harness_id == expected_harness
    assert resolved.model == model_id
    assert resolved.route == expected_route


def test_observed_mini_me_historical_mixed_profiles_reconcile_without_relaxing_guards():
    """Reproduce the #837 regression: historical profiles lacking canonical fields."""
    repo = _InMemoryRegistryRepo(
        [
            _catalog_row(
                provider_id="openrouter",
                harness_id="opencode",
                model_id="openrouter/deepseek/deepseek-r1-0528",
                route="openrouter",
                account_fingerprint="acct-or",
            ),
            _catalog_row(
                provider_id="deepseek",
                harness_id="opencode",
                model_id="deepseek/deepseek-flash",
                route="deepseek_direct",
                account_fingerprint="acct-ds",
            ),
        ]
    )
    observed_profiles = {
        "thinking": {"agent_id": "codex", "model_id": "gpt-5.6-luna", "effort": "medium"},
        "execution": {"agent_id": "codex", "model_id": "gpt-5.6-luna", "effort": "medium"},
        "independent_review": {
            "agent_id": "opencode",
            "model_id": "openrouter/deepseek/deepseek-r1-0528",
            "effort": "medium",
        },
        "fallback": {
            "agent_id": "opencode",
            "model_id": "deepseek/deepseek-flash",
            "effort": "medium",
        },
    }
    runner = CliAgentRunner.for_project_profiles(
        observed_profiles, config=_test_config(), provider_model_repository=repo
    )
    assert runner.profiles[("thinking", "codex")].canonical_provider_id == "codex"
    assert runner.profiles[("execution", "codex")].canonical_provider_id == "codex"
    review = runner.profiles[("independent_review", "opencode")]
    assert (review.canonical_provider_id, review.harness_id, review.route, review.model) == (
        "openrouter",
        "opencode",
        "openrouter",
        "openrouter/deepseek/deepseek-r1-0528",
    )
    fallback = runner.profiles[("fallback", "opencode")]
    assert (fallback.canonical_provider_id, fallback.harness_id, fallback.route, fallback.model) == (
        "deepseek",
        "opencode",
        "deepseek_direct",
        "deepseek/deepseek-flash",
    )


def test_historical_execution_still_fails_closed_without_native_operation_evidence():
    repo = _InMemoryRegistryRepo(
        [
            _catalog_row(
                provider_id="deepseek",
                harness_id="opencode",
                model_id="deepseek/deepseek-flash",
                route="deepseek_direct",
                account_fingerprint="acct-ds",
                native_operations=[],
            )
        ]
    )
    profiles = {
        "thinking": {"agent_id": "codex", "model_id": "gpt-5.6-luna", "effort": "medium"},
        "execution": {"agent_id": "opencode", "model_id": "deepseek/deepseek-flash", "effort": "medium"},
        "independent_review": {"agent_id": "codex", "model_id": "gpt-5.4", "effort": "medium"},
        "fallback": {"agent_id": "codex", "model_id": "gpt-5.5-mini", "effort": "medium"},
    }
    with pytest.raises(ValueError, match="implementer: missing native operation evidence"):
        CliAgentRunner.for_project_profiles(
            profiles, config=_test_config(), provider_model_repository=repo
        )


def test_disabled_or_ambiguous_profile_fails_closed_with_role_and_reason():
    repo = _InMemoryRegistryRepo(
        [
            _catalog_row(
                provider_id="deepseek",
                harness_id="opencode",
                model_id="deepseek/deepseek-flash",
                route="deepseek_direct",
                is_enabled=False,
            )
        ]
    )
    profiles = {
        "thinking": {"agent_id": "codex", "model_id": "gpt-5.6-luna", "effort": "medium"},
        "execution": {"agent_id": "codex", "model_id": "gpt-5.6-luna", "effort": "medium"},
        "independent_review": {"agent_id": "codex", "model_id": "gpt-5.4", "effort": "medium"},
        "fallback": {"agent_id": "opencode", "model_id": "deepseek/deepseek-flash", "effort": "medium"},
    }
    with pytest.raises(ValueError, match="backup: model is disabled by operator"):
        CliAgentRunner.for_project_profiles(
            profiles, config=_test_config(), provider_model_repository=repo
        )


def test_operator_combination_rules_allow_thinking_equal_execution_and_reject_fallback_equal_execution():
    valid = {
        "thinking": ProjectAgentProfile(agent_id="codex", model_id="gpt-5.6-luna", effort="medium"),
        "execution": ProjectAgentProfile(agent_id="codex", model_id="gpt-5.6-luna", effort="medium"),
        "independent_review": ProjectAgentProfile(
            agent_id="opencode",
            provider_id="openrouter",
            harness_id="opencode",
            model_id="openrouter/deepseek/deepseek-r1-0528",
            effort="medium",
        ),
        "fallback": ProjectAgentProfile(
            agent_id="opencode",
            provider_id="deepseek",
            harness_id="opencode",
            model_id="deepseek/deepseek-flash",
            effort="medium",
        ),
    }
    validate_independent_project_profiles(valid)

    invalid_fallback = dict(valid)
    invalid_fallback["fallback"] = ProjectAgentProfile(
        agent_id="codex", model_id="gpt-5.6-luna", effort="medium"
    )
    with pytest.raises(ValueError, match="Fallback profile cannot be the same as the execution author"):
        validate_independent_project_profiles(invalid_fallback)


def test_requests_run_admission_and_persistence_reload_roundtrip(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite+pysqlite:///{tmp_path / 'issue853.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)

    def override_uow():
        session = Session(engine)
        try:
            yield PostgresPersistenceUnitOfWork(session)
        finally:
            session.close()

    monkeypatch.setattr(api_module, "load_config", _test_config)
    monkeypatch.setenv("MINIME_AUTH_ENABLED", "false")
    api_module._accepted_operations.clear()
    api_module.app.dependency_overrides[api_module.get_uow] = override_uow
    api_module.app.dependency_overrides[api_module.get_current_operator] = lambda: object()

    repo_root = tmp_path / "managed-repo"
    repo_root.mkdir()
    scheduled_calls: list[str] = []
    monkeypatch.setattr(
        api_module,
        "_schedule_request_worker",
        lambda project_id, _body, intent_key, _lease=None: scheduled_calls.append(f"{project_id}:{intent_key}") or f"op-{len(scheduled_calls)}",
    )

    with Session(engine) as session:
        session.add_all([
            ProviderModelRegistryModel(
                id="ds-flash",
                provider_id="deepseek",
                harness_id="opencode",
                canonical_model_id="deepseek/deepseek-flash",
                origin="discovered",
                is_enabled=True,
                capabilities={
                    "thinking": True,
                    "workflow": True,
                    "file_edit": True,
                    "read_only_review": True,
                    "model_route": "deepseek_direct",
                    "account_fingerprint": "acct-ds",
                    "native_operations": ["apply", "verify"],
                },
                discovery_status="available",
                diagnostic_code="ok",
                diagnostic_summary="observed",
                version=1,
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            ),
            ProviderModelRegistryModel(
                id="or-r1",
                provider_id="openrouter",
                harness_id="opencode",
                canonical_model_id="openrouter/deepseek/deepseek-r1-0528",
                origin="discovered",
                is_enabled=True,
                capabilities={
                    "thinking": True,
                    "workflow": True,
                    "file_edit": True,
                    "read_only_review": True,
                    "model_route": "openrouter",
                    "account_fingerprint": "acct-or",
                    "native_operations": ["apply", "verify"],
                },
                discovery_status="available",
                diagnostic_code="ok",
                diagnostic_summary="observed",
                version=1,
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            ),
            ProjectModel(
                id="mini-me-853",
                display_name="mini-me",
                repository="silverberdi/mini-me",
                project_type="BROWNFIELD",
                provider_connections={},
                agent_profiles={
                    "thinking": {"agent_id": "codex", "model_id": "gpt-5.6-luna", "effort": "medium"},
                    "execution": {"agent_id": "codex", "model_id": "gpt-5.6-luna", "effort": "medium"},
                    "independent_review": {
                        "agent_id": "opencode",
                        "model_id": "openrouter/deepseek/deepseek-r1-0528",
                        "effort": "medium",
                    },
                    "fallback": {
                        "agent_id": "opencode",
                        "model_id": "deepseek/deepseek-flash",
                        "effort": "medium",
                    },
                },
                execution_policy={},
                onboarding_checkpoint={},
                base_branch="main",
                openspec_path="openspec",
                implementer="codex",
                reviewer="opencode",
                checks=[],
                external_providers_allowed=[],
                independent_audit_required=False,
                strict_validation_required=True,
                verify_gate_required=True,
                sync_gate_required=True,
                archive_gate_required=True,
                deployment_preview={},
                deployment_production={},
                onboarding_status="CONFIGURED",
                onboarding_reasons=[],
                status="ACTIVE",
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            ),
            ProjectManagedRepositoryBindingModel(
                id="binding-853",
                project_id="mini-me-853",
                canonical_repository_identity="github.com/silverberdi/mini-me",
                remote_name="origin",
                managed_repository_root=str(repo_root),
                worktree_parent_dir=str(tmp_path),
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            ),
        ])
        session.commit()

    try:
        client = TestClient(api_module.app)

        # 1. Valid mixed historical profiles materialize single admission without duplicates
        r1 = client.post("/api/v1/projects/mini-me-853/requests/run", json={"idempotency_key": "k-1"})
        r2 = client.post("/api/v1/projects/mini-me-853/requests/run", json={"idempotency_key": "k-1"})
        assert r1.status_code == 202, r1.text
        assert r2.status_code == 202, r2.text
        assert r1.json()["operation_id"] == r2.json()["operation_id"]
        assert len(scheduled_calls) == 1

        # 2. Persistence/reload roundtrip preserves the exact 4 roles
        reloaded = client.get("/api/v1/projects/mini-me-853")
        assert reloaded.status_code == 200
        reloaded_profiles = reloaded.json()["agent_profiles"]
        assert reloaded_profiles["independent_review"]["model_id"] == "openrouter/deepseek/deepseek-r1-0528"
        assert reloaded_profiles["fallback"]["model_id"] == "deepseek/deepseek-flash"

        # 3. Disabling the fallback model produces an actionable role-specific rejection on admission
        api_module._accepted_operations.clear()
        disable_res = client.patch(
            "/api/v1/admin/providers/models/ds-flash/enabled",
            json={"is_enabled": False, "version": 1},
        )
        assert disable_res.status_code == 200
        rejected = client.post("/api/v1/projects/mini-me-853/requests/run", json={"idempotency_key": "k-2"})
        assert rejected.status_code == 409
        assert "backup: model is disabled by operator" in rejected.json()["detail"]
        assert len(scheduled_calls) == 1
    finally:
        api_module.app.dependency_overrides.clear()
