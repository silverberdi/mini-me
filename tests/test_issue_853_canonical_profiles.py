"""Focused parameterized and admission tests for Issue #853 canonical profile reconciliation."""

from __future__ import annotations

import subprocess
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime
from types import SimpleNamespace
import os
import uuid

import pytest
from fastapi.testclient import TestClient

from sqlalchemy import create_engine, delete, text
from sqlalchemy.orm import Session, sessionmaker

import minime.api.app as api_module
import minime.cli.main as cli_main
from minime.config import AppConfig, CliInvocationConfig, ProviderConfig
from minime.db.models import (
    Base,
    OrchestrationRunModel,
    ProjectManagedRepositoryBindingModel,
    ProjectModel,
    ProviderModelRegistryModel,
)
from minime.db.repository import PostgresPersistenceUnitOfWork
from minime.domain.models import ProjectAgentProfile
from minime.services.agent_runner import CliAgentRunner
from minime.services.durable_sequential_dispatch import StageDelivery
from minime.services.github_adapter_registry import GitHubAdapterRegistry
from minime.services.project_catalog_service import ProjectCatalogService
from minime.services.project_profile_independence import validate_independent_project_profiles
from minime.services.provider_registry import CanonicalProfileResolver, IntrospectionResult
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


@pytest.mark.parametrize(
    ("catalog_kwargs", "profile_overrides", "expected_error"),
    [
        (
            {"account_fingerprint": "", "native_operations": ["apply", "verify"]},
            {},
            "backup: account evidence does not match canonical identity",
        ),
        (
            {"account_fingerprint": "acct-ds", "native_operations": []},
            {},
            "backup: missing native operation evidence apply, verify",
        ),
        (
            {"account_fingerprint": "acct-ds", "native_operations": ["apply", "verify"]},
            {"account_fingerprint": "acct-other"},
            "backup: account evidence does not match canonical identity",
        ),
    ],
)
def test_fallback_unconditionally_enforces_account_and_native_operation_guards(
    catalog_kwargs: dict,
    profile_overrides: dict,
    expected_error: str,
):
    repo = _InMemoryRegistryRepo(
        [
            _catalog_row(
                provider_id="deepseek",
                harness_id="opencode",
                model_id="deepseek/deepseek-flash",
                route="deepseek_direct",
                **catalog_kwargs,
            )
        ]
    )
    fallback_profile = {
        "agent_id": "opencode",
        "model_id": "deepseek/deepseek-flash",
        "effort": "medium",
        **profile_overrides,
    }
    profiles = {
        "thinking": {"agent_id": "codex", "model_id": "gpt-5.6-luna", "effort": "medium"},
        "execution": {"agent_id": "codex", "model_id": "gpt-5.6-luna", "effort": "medium"},
        "independent_review": {"agent_id": "codex", "model_id": "gpt-5.4", "effort": "medium"},
        "fallback": fallback_profile,
    }
    with pytest.raises(ValueError, match=expected_error):
        CliAgentRunner.for_project_profiles(
            profiles, config=_test_config(), provider_model_repository=repo
        )


def test_refresh_catalog_records_isolated_account_evidence_without_cross_provider_leakage(
    tmp_path, monkeypatch
):
    engine = create_engine(
        f"sqlite+pysqlite:///{tmp_path / 'refresh853.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)

    def override_uow():
        session = Session(engine)
        try:
            yield PostgresPersistenceUnitOfWork(session)
        finally:
            session.close()

    cfg = AppConfig(
        providers={
            "opencode": ProviderConfig(command="opencode", roles=["implementer", "reviewer"]),
            "deepseek": ProviderConfig(api_key_env="DEEPSEEK_API_KEY", roles=["reviewer"]),
            "openrouter": ProviderConfig(api_key_env="OPENROUTER_API_KEY", roles=["reviewer"]),
        }
    )
    monkeypatch.setattr(api_module, "load_config", lambda: cfg)
    monkeypatch.setenv("MINIME_AUTH_ENABLED", "false")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "ds-secret-test-only")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    api_module.app.dependency_overrides[api_module.get_uow] = override_uow
    api_module.app.dependency_overrides[api_module.get_current_operator] = lambda: object()

    async def fake_inspect(self):
        if self.harness_id == "opencode":
            return IntrospectionResult(
                harness_id="opencode",
                status="available",
                code="ok",
                summary="observed",
                cli_version="1.0",
                models=("deepseek/deepseek-flash", "openrouter/deepseek/deepseek-r1-0528"),
            )
        return IntrospectionResult(
            harness_id=self.harness_id,
            status="unavailable",
            code="cli_missing",
            summary="missing",
            models=(),
        )

    monkeypatch.setattr(api_module.SafeCliHarness, "inspect", fake_inspect)
    monkeypatch.setattr(
        "minime.adapters.openspec.OpenSpecAdapter.discover_official_integrations",
        lambda _self, _agents: {
            "runtime_compatible": True,
            "integrations": {"opencode": ["apply-change", "verify-change", "propose", "update-change", "continue-change", "sync-specs", "archive-change"]},
            "formats": {"opencode": "skills"},
        },
    )
    try:
        client = TestClient(api_module.app)
        resp = client.post("/api/v1/admin/providers/refresh", json={})
        assert resp.status_code == 200, resp.text
        models = {m["canonical_model_id"]: m for m in resp.json()["catalog"]["models"]}
        ds_caps = models["deepseek/deepseek-flash"]["capabilities"]
        or_caps = models["openrouter/deepseek/deepseek-r1-0528"]["capabilities"]
        assert ds_caps["model_route"] == "deepseek_direct"
        assert ds_caps.get("account_fingerprint")
        assert ds_caps.get("native_operations") == ["apply", "verify"]
        # OpenRouter had no OPENROUTER_API_KEY in env: must NOT receive DeepSeek's fingerprint
        assert or_caps["model_route"] == "openrouter"
        assert "account_fingerprint" not in or_caps
    finally:
        api_module.app.dependency_overrides.clear()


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


class _ControlledGitHubBoundaryAdapter:
    """Minimal remote ticket/git boundary so real coordinator persists ADMITTED without network/quota."""

    def __init__(self, base_sha: str):
        self._base_sha = base_sha

    def list_issues(self, *_a, **_kw):
        from minime.domain.enums import ExternalOutcome
        from minime.domain.models import ExternalActionResult

        return ExternalActionResult(
            outcome=ExternalOutcome.SUCCESS,
            source_adapter="github_boundary",
            data=[
                {
                    "number": 837,
                    "title": "Controlled admission test issue",
                    "body": "Controlled boundary issue for #853 admission proof",
                    "state": "open",
                    "labels": [],
                    "created_at": "2026-12-30T10:00:00Z",
                }
            ],
        )

    def get_issue(self, _repo, number: int):
        from minime.domain.enums import ExternalOutcome
        from minime.domain.models import ExternalActionResult

        return ExternalActionResult(
            outcome=ExternalOutcome.SUCCESS,
            source_adapter="github_boundary",
            data={
                "number": number,
                "title": "Controlled admission test issue",
                "body": "Controlled boundary issue for #853 admission proof",
                "state": "open",
                "labels": [],
                "created_at": "2026-12-30T10:00:00Z",
            },
        )

    def list_pull_requests(self, *_a, **_kw):
        from minime.domain.enums import ExternalOutcome
        from minime.domain.models import ExternalActionResult

        return ExternalActionResult(
            outcome=ExternalOutcome.SUCCESS,
            source_adapter="github_boundary",
            data=[],
        )

    def get_branch_head_sha(self, *_a, **_kw) -> str:
        return self._base_sha

    def get_default_branch_sha(self, *_a, **_kw) -> str:
        return self._base_sha


def _init_managed_git_repo(repo_root) -> str:
    repo_root.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=repo_root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@minime.local"], cwd=repo_root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "MiniMe Test"], cwd=repo_root, check=True, capture_output=True)
    (repo_root / "README.md").write_text("seed\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo_root, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "seed"], cwd=repo_root, check=True, capture_output=True)
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo_root, check=True, capture_output=True, text=True).stdout.strip()
    return sha


def _setup_real_admission_fixture(tmp_path, monkeypatch):
    db_url = os.environ.get("MINIME_TEST_DATABASE_URL") or f"sqlite+pysqlite:///{tmp_path / 'issue853.db'}"
    connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
    engine = create_engine(db_url, connect_args=connect_args)
    if db_url.startswith("sqlite"):
        Base.metadata.create_all(engine)
    else:
        with engine.connect() as conn:
            current_db = conn.execute(text("select current_database()")).scalar_one()
            assert current_db != "minime", "Refusing to run tests against production database"
            assert current_db == "minime_test", f"Expected minime_test, got {current_db}"

    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    @contextmanager
    def _managed_session():
        s = session_factory()
        try:
            yield s
        finally:
            s.close()

    fake_db_manager = SimpleNamespace(engine=engine, sessionmaker=session_factory, session=_managed_session)
    suffix = uuid.uuid4().hex[:8]
    project_id = f"mini-me-853-{suffix}"
    ds_id = f"ds-flash-{suffix}"
    or_id = f"or-r1-{suffix}"
    binding_id = f"binding-{suffix}"
    ds_model = f"deepseek/deepseek-flash-{suffix}"
    or_model = f"openrouter/deepseek/deepseek-r1-0528-{suffix}"

    def override_uow():
        session = session_factory()
        try:
            yield PostgresPersistenceUnitOfWork(session)
        finally:
            session.close()

    repo_root = tmp_path / "managed-repo"
    base_sha = _init_managed_git_repo(repo_root)
    boundary_adapter = _ControlledGitHubBoundaryAdapter(base_sha)

    monkeypatch.setattr(api_module, "db_manager", fake_db_manager)
    monkeypatch.setattr(api_module, "load_config", _test_config)
    monkeypatch.setattr(cli_main, "load_config", _test_config)
    monkeypatch.setattr(cli_main, "db_manager", fake_db_manager)
    monkeypatch.setenv("MINIME_AUTH_ENABLED", "false")
    api_module._accepted_operations.clear()
    api_module.app.dependency_overrides[api_module.get_uow] = override_uow
    api_module.app.dependency_overrides[api_module.get_current_operator] = lambda: object()
    monkeypatch.setattr(GitHubAdapterRegistry, "acquire", lambda *_a, **_kw: nullcontext(boundary_adapter))

    original_start = StageDelivery.start

    def stop_at_admitted_boundary(self, lease):
        result = original_start(self, lease)
        if result:
            raise RuntimeError("controlled boundary after ADMITTED; no agent CLI invoked")
        return result

    monkeypatch.setattr(StageDelivery, "start", stop_at_admitted_boundary)

    with session_factory() as session:
        session.add_all([
            ProviderModelRegistryModel(
                id=ds_id,
                provider_id="deepseek",
                harness_id="opencode",
                canonical_model_id=ds_model,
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
                id=or_id,
                provider_id="openrouter",
                harness_id="opencode",
                canonical_model_id=or_model,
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
                id=project_id,
                display_name="mini-me",
                repository="silverberdi/mini-me",
                project_type="BROWNFIELD",
                provider_connections={
                    "tickets": {"provider_id": "github", "auth_mode": "environment_app", "repository_url": "https://github.com/silverberdi/mini-me"},
                    "git_pr": {"provider_id": "github", "auth_mode": "environment_app", "repository_url": "https://github.com/silverberdi/mini-me"},
                },
                agent_profiles={
                    "thinking": {"agent_id": "codex", "model_id": "gpt-5.6-luna", "effort": "medium"},
                    "execution": {"agent_id": "codex", "model_id": "gpt-5.6-luna", "effort": "medium"},
                    "independent_review": {
                        "agent_id": "opencode",
                        "model_id": or_model,
                        "effort": "medium",
                    },
                    "fallback": {
                        "agent_id": "opencode",
                        "model_id": ds_model,
                        "effort": "medium",
                    },
                },
                execution_policy={"is_executor": True},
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
                id=binding_id,
                project_id=project_id,
                canonical_repository_identity="github.com/silverberdi/mini-me",
                remote_name="origin",
                managed_repository_root=str(repo_root),
                worktree_parent_dir=str(tmp_path),
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            ),
        ])
        session.commit()

    def cleanup():
        api_module.app.dependency_overrides.clear()
        with session_factory() as s:
            s.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.project_id == project_id))
            s.execute(delete(ProjectManagedRepositoryBindingModel).where(ProjectManagedRepositoryBindingModel.project_id == project_id))
            s.execute(delete(ProjectModel).where(ProjectModel.id == project_id))
            s.execute(delete(ProviderModelRegistryModel).where(ProviderModelRegistryModel.id.in_([ds_id, or_id])))
            s.commit()

    return session_factory, project_id, ds_id, or_model, ds_model, cleanup


def test_backlog_requests_run_admits_real_coordinator_run_and_rejects_invalid(tmp_path, monkeypatch):
    session_factory, project_id, ds_id, or_model, ds_model, cleanup = _setup_real_admission_fixture(tmp_path, monkeypatch)
    try:
        client = TestClient(api_module.app)

        # 1. Real POST /requests/run invokes real NativeOrchestrationCoordinator and persists ADMITTED Run
        r1 = client.post(f"/api/v1/projects/{project_id}/requests/run", json={"idempotency_key": "k-1"})
        assert r1.status_code == 202, r1.text
        r2 = client.post(f"/api/v1/projects/{project_id}/requests/run", json={"idempotency_key": "k-1"})
        assert r2.status_code in {202, 409}, r2.text

        with session_factory() as check_session:
            runs = check_session.query(OrchestrationRunModel).filter_by(project_id=project_id).all()
            assert len(runs) == 1
            assert runs[0].current_stage == "ADMITTED"

        # 2. Persistence/reload roundtrip preserves the exact 4 roles
        reloaded = client.get(f"/api/v1/projects/{project_id}")
        assert reloaded.status_code == 200
        reloaded_profiles = reloaded.json()["agent_profiles"]
        assert reloaded_profiles["independent_review"]["model_id"] == or_model
        assert reloaded_profiles["fallback"]["model_id"] == ds_model

        # 3. Disabling fallback model rejects Backlog admission with exact role and reason
        api_module._accepted_operations.clear()
        disable_res = client.patch(
            f"/api/v1/admin/providers/models/{ds_id}/enabled",
            json={"is_enabled": False, "version": 1},
        )
        assert disable_res.status_code == 200
        rejected = client.post(f"/api/v1/projects/{project_id}/requests/run", json={"idempotency_key": "k-2"})
        assert rejected.status_code == 409
        assert "backup: model is disabled by operator" in rejected.json()["detail"]
    finally:
        cleanup()


def test_scheduler_admits_real_coordinator_run_idempotently_and_rejects_invalid(tmp_path, monkeypatch, capsys):
    session_factory, project_id, ds_id, _or_model, _ds_model, cleanup = _setup_real_admission_fixture(tmp_path, monkeypatch)
    try:
        client = TestClient(api_module.app)

        # 1. With fallback disabled, real scheduler rejects before dispatch and surfaces role+cause
        disable_res = client.patch(
            f"/api/v1/admin/providers/models/{ds_id}/enabled",
            json={"is_enabled": False, "version": 1},
        )
        assert disable_res.status_code == 200
        cli_main.scheduler_run_cmd(poll_interval=0, max_iterations=1)
        captured = capsys.readouterr()
        assert "backup: model is disabled by operator" in captured.out
        with session_factory() as check_session:
            assert check_session.query(OrchestrationRunModel).filter_by(project_id=project_id).count() == 0

        # 2. Re-enable fallback -> real scheduler + real coordinator persist 1 ADMITTED Run; repeat sweep is idempotent
        enable_res = client.patch(
            f"/api/v1/admin/providers/models/{ds_id}/enabled",
            json={"is_enabled": True, "version": 2},
        )
        assert enable_res.status_code == 200
        cli_main.scheduler_run_cmd(poll_interval=0, max_iterations=1)
        cli_main.scheduler_run_cmd(poll_interval=0, max_iterations=1)
        with session_factory() as check_session:
            runs = check_session.query(OrchestrationRunModel).filter_by(project_id=project_id).all()
            assert len(runs) == 1
            assert runs[0].current_stage == "ADMITTED"
    finally:
        cleanup()


def test_catalog_agents_exposes_enabled_available_models_without_ttl_and_reconciles_unobserved(
    tmp_path, monkeypatch
):
    engine = create_engine(
        f"sqlite+pysqlite:///{tmp_path / 'catalog853.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)

    def override_uow():
        session = Session(engine)
        try:
            yield PostgresPersistenceUnitOfWork(session)
        finally:
            session.close()

    cfg = _test_config()
    monkeypatch.setattr(api_module, "load_config", lambda: cfg)
    monkeypatch.setenv("MINIME_AUTH_ENABLED", "false")
    api_module.app.dependency_overrides[api_module.get_uow] = override_uow
    api_module.app.dependency_overrides[api_module.get_current_operator] = lambda: object()

    async def fake_agent_catalog(_self, _root=None, force_refresh=False):
        return {
            "agents": [
                {"id": "codex", "available": True, "models": {"gpt-5.6-luna": ["medium"]}, "model_routes": {}},
                {"id": "antigravity", "available": True, "models": {"claude-sonnet-5-5-medium": ["medium"]}, "model_routes": {}},
                {"id": "opencode", "available": True, "models": {}, "model_routes": {}},
            ]
        }

    monkeypatch.setattr(ProjectCatalogService, "agent_catalog", fake_agent_catalog)

    observed_cli_models = ("openrouter/xiaomi/mimo-v2.6-flash-mopd",)

    async def fake_inspect(self):
        if self.harness_id == "opencode":
            return IntrospectionResult(
                harness_id="opencode",
                status="available",
                code="ok",
                summary="observed",
                cli_version="1.0",
                models=observed_cli_models,
            )
        return IntrospectionResult(
            harness_id=self.harness_id, status="unavailable", code="cli_missing", summary="missing", models=()
        )

    monkeypatch.setattr(api_module.SafeCliHarness, "inspect", fake_inspect)
    monkeypatch.setattr(
        "minime.adapters.openspec.OpenSpecAdapter.discover_official_integrations",
        lambda _self, _agents: {
            "runtime_compatible": True,
            "integrations": {"opencode": ["apply-change", "verify-change", "propose", "update-change", "continue-change", "sync-specs", "archive-change"]},
            "formats": {"opencode": "skills"},
        },
    )

    with Session(engine) as session:
        session.add_all([
            ProviderModelRegistryModel(
                id="mimo-mopd",
                provider_id="openrouter",
                harness_id="opencode",
                canonical_model_id="openrouter/xiaomi/mimo-v2.6-flash-mopd",
                origin="discovered",
                is_enabled=True,
                capabilities={"model_route": "openrouter", "thinking": True, "workflow": True, "file_edit": True, "read_only_review": True},
                discovery_status="available",
                diagnostic_code="ok",
                diagnostic_summary="observed",
                version=1,
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            ),
            ProviderModelRegistryModel(
                id="absent-old",
                provider_id="openrouter",
                harness_id="opencode",
                canonical_model_id="openrouter/legacy/absent-model",
                origin="discovered",
                is_enabled=True,
                capabilities={"model_route": "openrouter", "thinking": True, "workflow": True, "file_edit": True, "read_only_review": True},
                discovery_status="available",
                diagnostic_code="ok",
                diagnostic_summary="observed",
                version=1,
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            ),
        ])
        session.commit()

    try:
        client = TestClient(api_module.app)

        # 1. Registry-backed models appear immediately even when raw adapter had empty dict
        res1 = client.get("/api/v1/catalogs/agents?only_enabled=true")
        assert res1.status_code == 200
        oc1 = next(a for a in res1.json()["agents"] if a["id"] == "opencode")
        assert "openrouter/xiaomi/mimo-v2.6-flash-mopd" in oc1["models"]
        assert "openrouter/legacy/absent-model" in oc1["models"]
        assert oc1["model_routes"]["openrouter/xiaomi/mimo-v2.6-flash-mopd"] == "openrouter"

        # 2. Refresh marks absent-model as unavailable (keeping is_enabled=True) and removes it from selector immediately
        ref = client.post("/api/v1/admin/providers/refresh", json={})
        assert ref.status_code == 200
        absent_row = next(m for m in ref.json()["catalog"]["models"] if m["id"] == "absent-old")
        assert absent_row["is_enabled"] is True
        assert absent_row["discovery_status"] == "unavailable"
        assert absent_row["diagnostic"]["code"] == "model_not_observed"

        res2 = client.get("/api/v1/catalogs/agents?only_enabled=true")
        oc2 = next(a for a in res2.json()["agents"] if a["id"] == "opencode")
        assert "openrouter/xiaomi/mimo-v2.6-flash-mopd" in oc2["models"]
        assert "openrouter/legacy/absent-model" not in oc2["models"]

        # 3. Disabling MiMo immediately excludes it from /api/v1/catalogs/agents without TTL
        mimo_row = next(m for m in ref.json()["catalog"]["models"] if m["id"] == "mimo-mopd")
        dis = client.patch("/api/v1/admin/providers/models/mimo-mopd/enabled", json={"is_enabled": False, "version": mimo_row["version"]})
        assert dis.status_code == 200
        res3 = client.get("/api/v1/catalogs/agents?only_enabled=true")
        oc3 = next(a for a in res3.json()["agents"] if a["id"] == "opencode")
        assert "openrouter/xiaomi/mimo-v2.6-flash-mopd" not in oc3["models"]
    finally:
        api_module.app.dependency_overrides.clear()


def test_project_save_reconciles_account_fingerprint_server_side_and_rejects_mismatch(
    tmp_path, monkeypatch
):
    db_url = os.environ.get("MINIME_TEST_DATABASE_URL") or f"sqlite+pysqlite:///{tmp_path / 'save853.db'}"
    connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
    engine = create_engine(db_url, connect_args=connect_args)
    if db_url.startswith("sqlite"):
        Base.metadata.create_all(engine)
    else:
        with engine.connect() as conn:
            current_db = conn.execute(text("select current_database()")).scalar_one()
            assert current_db != "minime"
            assert current_db == "minime_test"

    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    suffix = uuid.uuid4().hex[:8]
    project_id = f"proj-save-853-{suffix}"
    ds_id = f"ds-flash-{suffix}"
    or_id = f"or-v4-flash-{suffix}"
    ds_model = f"deepseek/deepseek-flash-{suffix}"
    or_model = f"openrouter/deepseek/deepseek-v4-flash-{suffix}"

    def override_uow():
        session = session_factory()
        try:
            yield PostgresPersistenceUnitOfWork(session)
        finally:
            session.close()

    monkeypatch.setattr(api_module, "load_config", _test_config)
    monkeypatch.setenv("MINIME_AUTH_ENABLED", "false")
    api_module.app.dependency_overrides[api_module.get_uow] = override_uow
    api_module.app.dependency_overrides[api_module.get_current_operator] = lambda: object()

    # Control only the external CLI discovery boundary; keep real ProjectCatalogService.validate_project_profiles
    async def boundary_agent_catalog(_self, _root=None, force_refresh=False):
        return {
            "agents": [
                {
                    "id": "codex",
                    "available": True,
                    "roles": ["implementer", "reviewer"],
                    "invocations": {"implementer": {}, "reviewer": {}},
                    "file_edit_roles": ["implementer"],
                    "read_only_roles": ["reviewer"],
                    "capability_status": "OBSERVED_READ_ONLY",
                    "native_openspec_setup": True,
                    "openspec_runtime": {"runtime_compatible": True},
                    "models": {"gpt-5.6-luna": ["medium"]},
                    "model_routes": {},
                    "native_workflows": [
                        {"operation": op, "command": f"$openspec-{op}"}
                        for op in ("explore", "propose", "apply-change", "update-change", "verify-change", "continue-change", "sync-specs", "archive-change")
                    ],
                },
                {
                    "id": "opencode",
                    "available": True,
                    "roles": ["implementer", "reviewer"],
                    "invocations": {"implementer": {}, "reviewer": {}},
                    "file_edit_roles": ["implementer"],
                    "read_only_roles": ["reviewer"],
                    "capability_status": "OBSERVED_READ_ONLY",
                    "native_openspec_setup": True,
                    "openspec_runtime": {"runtime_compatible": True},
                    "models": {or_model: None, ds_model: None},
                    "model_routes": {or_model: "openrouter", ds_model: "deepseek_direct"},
                    "native_workflows": [
                        {"operation": op, "command": f"$openspec-{op}"}
                        for op in ("explore", "propose", "apply-change", "update-change", "verify-change", "continue-change", "sync-specs", "archive-change")
                    ],
                },
            ]
        }

    monkeypatch.setattr(ProjectCatalogService, "agent_catalog", boundary_agent_catalog)

    with session_factory() as session:
        session.add_all([
            ProviderModelRegistryModel(
                id=ds_id,
                provider_id="deepseek",
                harness_id="opencode",
                canonical_model_id=ds_model,
                origin="discovered",
                is_enabled=True,
                capabilities={
                    "model_route": "deepseek_direct",
                    "account_fingerprint": "acct-ds-real",
                    "native_operations": ["apply", "verify"],
                    "thinking": True,
                    "workflow": True,
                    "file_edit": True,
                    "read_only_review": True,
                },
                discovery_status="available",
                diagnostic_code="ok",
                diagnostic_summary="observed",
                version=1,
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            ),
            ProviderModelRegistryModel(
                id=or_id,
                provider_id="openrouter",
                harness_id="opencode",
                canonical_model_id=or_model,
                origin="discovered",
                is_enabled=True,
                capabilities={
                    "model_route": "openrouter",
                    "account_fingerprint": "acct-or-real",
                    "native_operations": ["apply", "verify"],
                    "thinking": True,
                    "workflow": True,
                    "file_edit": True,
                    "read_only_review": True,
                },
                discovery_status="available",
                diagnostic_code="ok",
                diagnostic_summary="observed",
                version=1,
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            ),
            ProjectModel(
                id=project_id,
                display_name="mini-me",
                repository="silverberdi/mini-me",
                project_type="BROWNFIELD",
                provider_connections={},
                agent_profiles={},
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
                status="PAUSED",
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            ),
        ])
        session.commit()

    try:
        client = TestClient(api_module.app)

        # Verify /api/v1/catalogs/agents returns non-null effort lists for registry models
        cat_res = client.get("/api/v1/catalogs/agents?only_enabled=true")
        assert cat_res.status_code == 200
        oc_agent = next(a for a in cat_res.json()["agents"] if a["id"] == "opencode")
        assert isinstance(oc_agent["models"][or_model], list) and len(oc_agent["models"][or_model]) > 0
        assert isinstance(oc_agent["models"][ds_model], list) and len(oc_agent["models"][ds_model]) > 0
        assert oc_agent["model_routes"][or_model] == "openrouter"
        assert oc_agent["model_routes"][ds_model] == "deepseek_direct"

        payload = {
            "agent_profiles": {
                "thinking": {"agent_id": "codex", "provider_id": "codex", "harness_id": "codex", "model_id": "gpt-5.6-luna", "effort": "medium", "workflows": ["$openspec-explore", "$openspec-propose"], "skills": ["openspec-explore", "openspec-propose"]},
                "execution": {"agent_id": "codex", "provider_id": "codex", "harness_id": "codex", "model_id": "gpt-5.6-luna", "effort": "medium", "workflows": ["$openspec-apply-change", "$openspec-update-change"], "skills": ["openspec-apply-change", "openspec-update-change"]},
                "independent_review": {"agent_id": "opencode", "provider_id": "openrouter", "harness_id": "opencode", "model_id": or_model, "route": "openrouter", "effort": "medium", "workflows": ["$openspec-verify-change"], "skills": ["openspec-verify-change"]},
                "fallback": {"agent_id": "opencode", "provider_id": "deepseek", "harness_id": "opencode", "model_id": ds_model, "route": "deepseek_direct", "effort": "medium", "workflows": ["$openspec-apply-change", "$openspec-update-change"], "skills": ["openspec-apply-change", "openspec-update-change"]},
            }
        }
        saved = client.patch(f"/api/v1/projects/{project_id}", json=payload)
        assert saved.status_code == 200, saved.text

        # Reload from PostgreSQL without manual inserts and verify persisted identity
        reloaded = client.get(f"/api/v1/projects/{project_id}")
        assert reloaded.status_code == 200
        rp = reloaded.json()["agent_profiles"]
        assert (rp["independent_review"]["provider_id"], rp["independent_review"]["harness_id"], rp["independent_review"]["model_id"], rp["independent_review"]["route"]) == ("openrouter", "opencode", or_model, "openrouter")
        assert (rp["fallback"]["provider_id"], rp["fallback"]["harness_id"], rp["fallback"]["model_id"], rp["fallback"]["route"]) == ("deepseek", "opencode", ds_model, "deepseek_direct")

        # Mismatched client account_fingerprint is still strictly rejected
        bad_payload = {
            "agent_profiles": {
                **payload["agent_profiles"],
                "fallback": {
                    **payload["agent_profiles"]["fallback"],
                    "account_fingerprint": "acct-wrong",
                },
            }
        }
        rejected = client.patch(f"/api/v1/projects/{project_id}", json=bad_payload)
        assert rejected.status_code == 400
        assert "account evidence" in rejected.json()["detail"]
    finally:
        api_module.app.dependency_overrides.clear()
        with session_factory() as cleanup:
            cleanup.execute(delete(ProjectModel).where(ProjectModel.id == project_id))
            cleanup.execute(delete(ProviderModelRegistryModel).where(ProviderModelRegistryModel.id.in_([ds_id, or_id])))
            cleanup.commit()
