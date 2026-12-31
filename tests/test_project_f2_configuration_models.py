import pytest
from pydantic import ValidationError

from minime.domain.enums import ProjectType
from minime.domain.models import (
    ProjectAgentProfile,
    ProjectConfigurationInput,
    ProjectConfigurationPatch,
    ProjectProviderConnection,
)
from minime.services.project_service import ProjectService


def _configuration(**overrides):
    data = {
        "project_id": "demo",
        "display_name": "Demo",
        "project_type": ProjectType.BROWNFIELD,
        "repository": "https://github.com/example/demo",
        "provider_connections": {
            "tickets": {
                "provider_id": "github",
                "repository_url": "https://github.com/example/demo",
                "auth_mode": "environment_app",
            },
            "git_pr": {
                "provider_id": "github",
                "repository_url": "https://github.com/example/demo",
                "auth_mode": "environment_app",
            },
        },
        "agent_profiles": {
            name: ProjectAgentProfile(
                agent_id="antigravity" if name == "independent_review" else "codex",
                model_id=(
                    "claude-sonnet-5-5-medium"
                    if name == "independent_review"
                    else "gpt-5.5-mini"
                    if name == "fallback"
                    else "gpt-5.6-luna"
                ),
                effort="medium",
            ).model_dump()
            for name in ("thinking", "execution", "independent_review", "fallback")
        },
    }
    data.update(overrides)
    return ProjectConfigurationInput.model_validate(data)


def test_project_configuration_defaults_optional_branch_to_main():
    assert _configuration().base_branch == "main"


@pytest.mark.parametrize("branch", ["bad branch", "main..", "topic/"])
def test_project_configuration_rejects_invalid_git_branch_names(branch):
    with pytest.raises(ValidationError, match="valid Git branch name"):
        _configuration(base_branch=branch)

    with pytest.raises(ValidationError, match="valid Git branch name"):
        ProjectConfigurationPatch(base_branch=branch)


def test_project_configuration_rejects_unsafe_identity_and_unimplemented_responsibility():
    with pytest.raises(ValidationError, match="safe 1-64 character identifier"):
        _configuration(project_id="../demo")

    connections = _configuration().provider_connections
    connections["ado"] = ProjectProviderConnection(
        provider_id="github",
        repository_url="https://github.com/example/demo",
        auth_mode="environment_app",
    )
    with pytest.raises(ValidationError, match="Only tickets and git_pr"):
        _configuration(provider_connections=connections)


def test_project_agent_profile_rejects_empty_catalog_identity():
    with pytest.raises(ValidationError):
        ProjectAgentProfile(agent_id="", model_id="model", effort="medium")


def test_project_configuration_keeps_ticket_and_git_connections_separate():
    project = _configuration()
    assert project.provider_connections["tickets"].repository_url.endswith("/demo")
    assert project.provider_connections["git_pr"].auth_mode == "environment_app"


def test_project_app_connection_requires_credentials_or_a_protected_reference():
    connections = {
        "tickets": {
            "provider_id": "github",
            "repository_url": "https://github.com/example/demo",
            "auth_mode": "project_app",
        },
        "git_pr": {
            "provider_id": "github",
            "repository_url": "https://github.com/example/demo",
            "auth_mode": "environment_app",
        },
    }
    with pytest.raises(ValidationError, match="credentials or a protected reference"):
        _configuration(provider_connections=connections)


def test_f2_rejects_unimplemented_provider():
    with pytest.raises(ValidationError, match="Only the GitHub provider"):
        ProjectProviderConnection(
            provider_id="ado",
            repository_url="https://dev.azure.com/example/demo",
            auth_mode="environment_app",
        )


@pytest.mark.asyncio
async def test_profile_validation_requires_live_model_and_role_evidence(monkeypatch):
    from minime.services.project_catalog_service import ProjectCatalogService

    service = ProjectCatalogService()

    async def observed_catalog(_project_root=None):
        return {
            "agents": [
                {
                    "id": "codex",
                    "roles": ["implementer", "reviewer"],
                    "invocations": {
                        "implementer": {"transport": "stdin"},
                        "reviewer": {"transport": "stdin"},
                    },
                    "file_edit_roles": ["implementer"],
                    "read_only_roles": ["reviewer"],
                    "capability_status": "OBSERVED_READ_ONLY",
                    "models": {"gpt-5.6-luna": ["medium"], "gpt-5.5-mini": ["medium"]},
                    "native_openspec_setup": True,
                    "openspec_runtime": {"runtime_compatible": True},
                },
                {
                    "id": "antigravity",
                    "roles": ["reviewer"],
                    "invocations": {"reviewer": {"transport": "stdin"}},
                    "file_edit_roles": [],
                    "read_only_roles": ["reviewer"],
                    "capability_status": "OBSERVED_READ_ONLY",
                    "models": {"claude-sonnet-5-5-medium": ["medium"]},
                    "native_openspec_setup": True,
                    "openspec_runtime": {"runtime_compatible": True},
                },
            ]
        }

    monkeypatch.setattr(service, "agent_catalog", observed_catalog)
    profiles = _configuration().agent_profiles
    profiles["independent_review"].agent_id = "codex"
    profiles["independent_review"].model_id = "gpt-5.6-luna"
    with pytest.raises(ValueError, match="cannot be the configured thinking author"):
        await service.validate_project_profiles(profiles)
    profiles["independent_review"].agent_id = "antigravity"
    profiles["independent_review"].model_id = "claude-sonnet-5-5-medium"
    await service.validate_project_profiles(profiles)
    profiles["thinking"].workflows = ["/opsx-propose"]
    with pytest.raises(ValueError, match="unverified native workflows"):
        await service.validate_project_profiles(profiles)
    profiles["thinking"].workflows = []
    profiles["thinking"].model_id = "not-observed"
    with pytest.raises(ValueError, match="live codex catalog"):
        await service.validate_project_profiles(profiles)


def test_project_configuration_requires_four_explicit_profiles():
    profiles = {
        name: ProjectAgentProfile(
            agent_id="codex",
            model_id="codex-default",
            effort="medium",
        ).model_dump()
        for name in ("thinking", "execution", "independent_review")
    }
    with pytest.raises(ValidationError, match="Missing agent profiles"):
        _configuration(agent_profiles=profiles)


def test_project_configuration_rejects_profiles_outside_the_four_contract_roles():
    profiles = _configuration().agent_profiles
    profiles["planner"] = ProjectAgentProfile(
        agent_id="codex", model_id="gpt-5.6-luna", effort="medium"
    )
    with pytest.raises(ValidationError, match="Unknown agent profiles: planner"):
        _configuration(agent_profiles=profiles)


def test_project_execution_policy_contains_only_review_and_correction_limits():
    from minime.domain.models import ProjectExecutionPolicy

    defaults = ProjectExecutionPolicy()
    assert defaults.max_review_rounds == 3
    assert defaults.max_correction_attempts == 1
    with pytest.raises(ValidationError):
        ProjectExecutionPolicy(max_correction_attempts=100)
    with pytest.raises(ValidationError):
        ProjectExecutionPolicy(fallback_authorized=True)


def test_project_persists_four_profiles_and_validated_policy(in_memory_uow):
    configuration = _configuration(
        execution_policy={
            "max_review_rounds": 3,
            "max_correction_attempts": 1,
            "code_review_policy": "required",
        }
    )
    project = ProjectService(in_memory_uow).create_configured_project(configuration)

    assert set(project.agent_profiles) == {
        "thinking", "execution", "independent_review", "fallback"
    }
    assert project.execution_policy["max_review_rounds"] == 3
    assert project.execution_policy["max_correction_attempts"] == 1
    assert "fallback_authorized" not in project.execution_policy


def test_project_service_rejects_review_by_thinking_author(in_memory_uow):
    configuration = _configuration()
    configuration.agent_profiles["independent_review"].agent_id = "codex"
    configuration.agent_profiles["independent_review"].model_id = "gpt-5.6-luna"

    with pytest.raises(ValueError, match="distinct from the thinking author"):
        ProjectService(in_memory_uow).create_configured_project(configuration)

    assert in_memory_uow.projects.get_by_id("demo") is None


def test_project_service_does_not_use_stale_static_model_catalog(in_memory_uow):
    configuration = _configuration()
    configuration.agent_profiles["thinking"].model_id = "newly-observed-model"

    project = ProjectService(in_memory_uow).create_configured_project(configuration)

    assert project.agent_profiles["thinking"]["model_id"] == "newly-observed-model"


def test_project_credentials_are_kept_out_of_project_configuration(in_memory_uow, tmp_path):
    import json
    import stat

    from minime.services.project_credential_store import ProjectCredentialStore

    connections = {
        "tickets": {
            "provider_id": "github",
            "repository_url": "https://github.com/example/demo",
            "auth_mode": "project_app",
        },
        "git_pr": {
            "provider_id": "github",
            "repository_url": "https://github.com/example/demo",
            "auth_mode": "project_app",
        },
    }
    credentials = {
        "app_id": "12345",
        "installation_id": "67890",
        "private_key": "-----BEGIN PRIVATE KEY-----\nexample\n-----END PRIVATE KEY-----",
    }
    config = _configuration(
        provider_connections=connections, github_app_credentials=credentials
    )
    store = ProjectCredentialStore(tmp_path / "secrets")

    project = ProjectService(in_memory_uow, credential_store=store).create_configured_project(
        config
    )

    ref = project.provider_connections["git_pr"]["secret_reference"]
    credential_path = tmp_path / "secrets" / "demo" / f"{ref}.json"
    stored = json.loads(credential_path.read_text())
    assert stored["private_key"] == credentials["private_key"]
    assert stat.S_IMODE(credential_path.stat().st_mode) == 0o600
    assert "private_key" not in str(project.model_dump(mode="json"))
    assert ref not in credentials["private_key"]


def test_project_credential_is_retained_when_database_commit_outcome_is_unknown(
    in_memory_uow, tmp_path, monkeypatch
):
    from minime.services.project_credential_store import ProjectCredentialStore

    credentials = {
        "app_id": "uncertain-app",
        "installation_id": "uncertain-installation",
        "private_key": "-----BEGIN PRIVATE KEY-----\nuncertain\n-----END PRIVATE KEY-----",
    }
    connections = {
        "tickets": {
            "provider_id": "github",
            "repository_url": "https://github.com/example/demo",
            "auth_mode": "project_app",
        },
        "git_pr": {
            "provider_id": "github",
            "repository_url": "https://github.com/example/demo",
            "auth_mode": "project_app",
        },
    }
    store = ProjectCredentialStore(tmp_path / "secrets")

    def uncertain_commit():
        raise RuntimeError("commit outcome unknown")

    monkeypatch.setattr(in_memory_uow, "commit", uncertain_commit)
    with pytest.raises(RuntimeError, match="commit outcome unknown"):
        ProjectService(in_memory_uow, credential_store=store).create_configured_project(
            _configuration(provider_connections=connections, github_app_credentials=credentials)
        )

    saved_project = in_memory_uow.projects.get_by_id("demo")
    reference = saved_project.provider_connections["git_pr"]["secret_reference"]
    assert store.load_github_app("demo", reference)["private_key"] == credentials["private_key"]


def test_project_credential_rotation_stores_new_reference_before_database_write(
    in_memory_uow, tmp_path, monkeypatch
):
    from minime.services.project_credential_store import ProjectCredentialStore

    store = ProjectCredentialStore(tmp_path / "secrets")
    service = ProjectService(in_memory_uow, credential_store=store)
    original = service.create_configured_project(_configuration())
    new_connections = {
        "tickets": {
            "provider_id": "github",
            "repository_url": "https://github.com/example/demo",
            "auth_mode": "environment_app",
        },
        "git_pr": {
            "provider_id": "github",
            "repository_url": "https://github.com/example/demo",
            "auth_mode": "project_app",
        },
    }
    credentials = {
        "app_id": "rotate-app",
        "installation_id": "rotate-installation",
        "private_key": "-----BEGIN PRIVATE KEY-----\nrotated\n-----END PRIVATE KEY-----",
    }
    updated = service.update_configuration(
        original.project_id,
        ProjectConfigurationPatch(
            provider_connections=new_connections,
            github_app_credentials=credentials,
        ),
    )

    ref = updated.provider_connections["git_pr"]["secret_reference"]
    assert store.load_github_app(original.project_id, ref)["private_key"] == credentials[
        "private_key"
    ]
    assert updated.provider_connections["tickets"]["auth_mode"] == "environment_app"


def test_project_github_app_adapters_keep_credentials_and_token_caches_isolated(tmp_path):
    from minime.adapters.github import GitHubAdapter
    from minime.services.project_credential_store import ProjectCredentialStore

    store = ProjectCredentialStore(tmp_path / "secrets")
    key_a = "-----BEGIN PRIVATE KEY-----\nproject-a\n-----END PRIVATE KEY-----"
    key_b = "-----BEGIN PRIVATE KEY-----\nproject-b\n-----END PRIVATE KEY-----"
    ref_a = store.store_github_app("project-a", "111", "101", key_a)
    ref_b = store.store_github_app("project-b", "222", "202", key_b)
    adapter_a = GitHubAdapter.for_project_connection(
        "project-a", {"auth_mode": "project_app", "secret_reference": ref_a}, store
    )
    adapter_b = GitHubAdapter.for_project_connection(
        "project-b", {"auth_mode": "project_app", "secret_reference": ref_b}, store
    )

    assert adapter_a.auth._credentials() == ("111", "101", key_a)
    assert adapter_b.auth._credentials() == ("222", "202", key_b)
    assert adapter_a.auth is not adapter_b.auth
    assert adapter_a.auth._cached is None and adapter_b.auth._cached is None


def test_connection_verification_keeps_ticket_and_git_repositories_separate(
    in_memory_uow, monkeypatch
):
    from minime.adapters.github import GitHubAdapter
    from minime.domain.enums import ExternalOutcome, ExternalReasonCode, RetrySafety
    from minime.domain.models import ExternalActionResult
    from minime.services.project_connection_service import ProjectConnectionService

    connections = {
        "tickets": {
            "provider_id": "github",
            "repository_url": "tickets-owner/source",
            "auth_mode": "environment_app",
        },
        "git_pr": {
            "provider_id": "github",
            "repository_url": "code-owner/target",
            "auth_mode": "environment_app",
        },
    }
    project = ProjectService(in_memory_uow).create_configured_project(
        _configuration(repository="code-owner/target", provider_connections=connections)
    )
    observed = []

    class FakeAdapter:
        def __init__(self, repository):
            self.repository = repository

        def verify_connection_permissions(self, repository, responsibility):
            assert repository == self.repository
            observed.append((repository, responsibility))
            return ExternalActionResult(
                outcome=ExternalOutcome.SUCCESS,
                source_adapter="test",
                reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
                retry_safety=RetrySafety.SAFE,
                data={"repository": repository, "permissions": {"read": "read"}},
            )

    def create_adapter(cls, project_id, connection, credential_store):
        assert project_id == project.project_id
        assert credential_store is not None
        return FakeAdapter(connection["repository_url"])

    monkeypatch.setattr(GitHubAdapter, "for_project_connection", classmethod(create_adapter))
    result = ProjectConnectionService().verify(project)

    assert result["tickets"]["verified"] is True
    assert result["git_pr"]["verified"] is True
    assert observed == [
        ("tickets-owner/source", "tickets"),
        ("code-owner/target", "git_pr"),
    ]


def test_git_pr_connection_cannot_detach_from_immutable_project_repository(in_memory_uow):
    connections = _configuration().provider_connections
    connections["git_pr"].repository_url = "https://github.com/other/repository"
    with pytest.raises(ValueError, match="match the immutable project repository"):
        ProjectService(in_memory_uow).create_configured_project(
            _configuration(provider_connections=connections)
        )
    assert in_memory_uow.projects.list_all() == []

    project = ProjectService(in_memory_uow).create_configured_project(_configuration())
    invalid = _configuration().provider_connections
    invalid["git_pr"].repository_url = "other/repository"
    with pytest.raises(ValueError, match="match the immutable project repository"):
        ProjectService(in_memory_uow).update_configuration(
            project.project_id,
            ProjectConfigurationPatch(provider_connections=invalid),
        )
    unchanged = in_memory_uow.projects.get_by_id(project.project_id)
    assert unchanged.provider_connections["git_pr"]["repository_url"] == "example/demo"


def test_git_pr_mutation_gate_fails_closed_before_branch_or_pr_write(
    in_memory_uow, monkeypatch
):
    from minime.adapters.github import GitHubAdapter
    from minime.domain.enums import ExternalOutcome, ExternalReasonCode, RetrySafety
    from minime.domain.models import ExternalActionResult
    from minime.services.project_connection_service import ProjectConnectionService

    project = ProjectService(in_memory_uow).create_configured_project(_configuration())
    mutations = []

    class DeniedAdapter:
        def verify_connection_permissions(self, repository, responsibility):
            assert repository == "example/demo"
            assert responsibility == "git_pr"
            return ExternalActionResult(
                outcome=ExternalOutcome.UNKNOWN,
                source_adapter="test",
                reason_code=ExternalReasonCode.EVIDENCE_INSUFFICIENT,
                retry_safety=RetrySafety.SAFE,
            )

        def create_remote_branch(self, *_args):
            mutations.append("branch")

        def create_pull_request(self, *_args, **_kwargs):
            mutations.append("pull_request")

    monkeypatch.setattr(
        GitHubAdapter,
        "for_project_connection",
        classmethod(lambda _cls, _project_id, _connection, _store: DeniedAdapter()),
    )
    service = ProjectConnectionService()

    with pytest.raises(PermissionError, match="not authorized for mutations"):
        service.create_remote_branch(project, "minime/bootstrap", "a" * 40)
    with pytest.raises(PermissionError, match="not authorized for mutations"):
        service.create_pull_request(project, "minime/bootstrap", "title", "body", "a" * 40)

    assert mutations == []


def test_git_pr_mutation_gate_uses_project_repository_after_grant_verification(
    in_memory_uow, monkeypatch
):
    from minime.adapters.github import GitHubAdapter
    from minime.domain.enums import ExternalOutcome, ExternalReasonCode, RetrySafety
    from minime.domain.models import ExternalActionResult
    from minime.services.project_connection_service import ProjectConnectionService

    project = ProjectService(in_memory_uow).create_configured_project(_configuration())
    calls = []

    class AllowedAdapter:
        def verify_connection_permissions(self, repository, responsibility):
            calls.append(("verify", repository, responsibility))
            return ExternalActionResult(
                outcome=ExternalOutcome.SUCCESS,
                source_adapter="test",
                reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
                retry_safety=RetrySafety.SAFE,
            )

        def create_remote_branch(self, repository, branch, sha):
            calls.append(("branch", repository, branch, sha))
            return ExternalActionResult(
                outcome=ExternalOutcome.SUCCESS,
                source_adapter="test",
                reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
                retry_safety=RetrySafety.UNSAFE,
                data=sha,
            )

        def create_pull_request(self, *args, **kwargs):
            calls.append(("pr", *args, kwargs))
            return ExternalActionResult(
                outcome=ExternalOutcome.SUCCESS,
                source_adapter="test",
                reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
                retry_safety=RetrySafety.UNSAFE,
                data={"number": 5},
            )

    monkeypatch.setattr(
        GitHubAdapter,
        "for_project_connection",
        classmethod(lambda _cls, _project_id, _connection, _store: AllowedAdapter()),
    )
    service = ProjectConnectionService()
    sha = "a" * 40
    assert service.create_remote_branch(project, "minime/bootstrap", sha).data == sha
    assert service.create_pull_request(project, "minime/bootstrap", "title", "body", sha).data == {
        "number": 5
    }
    assert calls == [
        ("verify", "example/demo", "git_pr"),
        ("branch", "example/demo", "minime/bootstrap", sha),
        ("verify", "example/demo", "git_pr"),
        (
            "pr",
            "example/demo",
            "minime/bootstrap",
            "main",
            "title",
            "body",
            sha,
            {"draft": True},
        ),
    ]


def test_project_branch_observation_uses_grant_checked_git_pr_connection(
    in_memory_uow, monkeypatch
):
    from minime.adapters.github import GitHubAdapter
    from minime.domain.enums import ExternalOutcome, ExternalReasonCode, RetrySafety
    from minime.domain.models import ExternalActionResult
    from minime.services.project_connection_service import ProjectConnectionService

    project = ProjectService(in_memory_uow).create_configured_project(_configuration())
    sha = "b" * 40
    calls = []

    class Adapter:
        def verify_connection_permissions(self, repository, responsibility):
            calls.append(("verify", repository, responsibility))
            return ExternalActionResult(
                outcome=ExternalOutcome.SUCCESS,
                source_adapter="test",
                reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
                retry_safety=RetrySafety.SAFE,
            )

        def get_repository_branch_head(self, repository, branch):
            calls.append(("branch", repository, branch))
            return ExternalActionResult(
                outcome=ExternalOutcome.SUCCESS,
                source_adapter="test",
                reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
                retry_safety=RetrySafety.SAFE,
                data=sha,
            )

    monkeypatch.setattr(
        GitHubAdapter,
        "for_project_connection",
        classmethod(lambda *_args, **_kwargs: Adapter()),
    )
    result = ProjectConnectionService().get_repository_branch_head(project, "main")

    assert result.data == sha
    assert calls == [
        ("verify", "example/demo", "git_pr"),
        ("branch", "example/demo", "main"),
    ]


def test_project_connection_factory_resolves_only_requested_responsibility(
    in_memory_uow, monkeypatch
):
    from minime.adapters.github import GitHubAdapter
    from minime.services.project_connection_service import ProjectConnectionService

    project = ProjectService(in_memory_uow).create_configured_project(
        _configuration(
            repository="code-owner/target",
            provider_connections={
                "tickets": {
                    "provider_id": "github",
                    "repository_url": "tickets-owner/source",
                    "auth_mode": "environment_app",
                },
                "git_pr": {
                    "provider_id": "github",
                    "repository_url": "code-owner/target",
                    "auth_mode": "environment_app",
                },
            }
        )
    )
    observed = []

    class Adapter:
        pass

    def create_adapter(cls, project_id, connection, credential_store):
        observed.append((project_id, connection["repository_url"], credential_store))
        return Adapter()

    monkeypatch.setattr(GitHubAdapter, "for_project_connection", classmethod(create_adapter))
    service = ProjectConnectionService()

    tickets_adapter = service.adapter_for(project, "tickets")
    git_adapter = service.adapter_for(project, "git_pr")

    assert isinstance(tickets_adapter, Adapter)
    assert isinstance(git_adapter, Adapter)
    assert [item[:2] for item in observed] == [
        ("demo", "tickets-owner/source"),
        ("demo", "code-owner/target"),
    ]
    assert observed[0][2] is observed[1][2]
    with pytest.raises(ValueError, match="Unknown project connection responsibility"):
        service.adapter_for(project, "other")


def test_public_project_payload_hides_host_reference_without_mutating_durable_project(
    in_memory_uow,
):
    project = ProjectService(in_memory_uow).create_configured_project(_configuration())
    project.provider_connections["git_pr"]["secret_reference"] = "host-only-reference"
    in_memory_uow.projects.save(project)

    payload = ProjectService.public_project_payload(project)

    assert payload["provider_connections"]["git_pr"]["credential_configured"] is True
    assert "secret_reference" not in payload["provider_connections"]["git_pr"]
    assert (
        in_memory_uow.projects.get_by_id("demo")
        .provider_connections["git_pr"]["secret_reference"]
        == "host-only-reference"
    )


def test_public_onboarding_state_allows_only_known_checkpoint_fields(in_memory_uow):
    project = ProjectService(in_memory_uow).create_configured_project(_configuration())
    project.onboarding_checkpoint = {
        "source_zip_sha256": "a" * 64,
        "pull_request_number": 9,
        "server_private_path": "/secret/server/path",
        "private_key": "should-not-escape",
    }
    state = ProjectService.public_onboarding_state(project)

    assert state["checkpoint"] == {
        "source_zip_sha256": "a" * 64,
        "pull_request_number": 9,
    }
    assert "should-not-escape" not in str(state)


def test_incremental_context_merge_observation_advances_only_exact_pending_pr(
    in_memory_uow, monkeypatch
):
    from types import SimpleNamespace

    from minime.domain.enums import ExternalOutcome, ProjectOnboardingStatus
    from minime.domain.models import Project
    from minime.services.project_connection_service import ProjectConnectionService

    project = Project(
        project_id="demo",
        display_name="Demo",
        repository="example/demo",
        project_type=ProjectType.BROWNFIELD,
        base_branch="main",
        provider_connections={
            "git_pr": {
                "provider_id": "github",
                "repository_url": "example/demo",
                "auth_mode": "environment_app",
            }
        },
        onboarding_status=ProjectOnboardingStatus.PREPARED,
        onboarding_checkpoint={
            "approved_context_sha": "old-main",
            "pending_context": {
                "source_zip_sha256": "zip-sha",
                "context_branch": "minime/context/demo-zip",
                "base_sha": "old-main",
                "head_sha": "candidate-sha",
                "base_branch": "main",
                "pull_request_number": 19,
                "pull_request_url": "https://github.com/example/demo/pull/19",
            },
        },
    )
    in_memory_uow.projects.save(project)
    details = {
        "repository": "example/demo",
        "number": 19,
        "url": "https://github.com/example/demo/pull/19",
        "head_branch": "minime/context/demo-zip",
        "head_sha": "candidate-sha",
        "base_branch": "main",
        "is_merged": True,
        "merged_at": "2026-10-23T10:00:00Z",
        "merge_commit_sha": "merged-context-sha",
    }

    class Adapter:
        def get_pull_request_details(self, repository, number):
            assert repository == "example/demo" and number == 19
            return SimpleNamespace(outcome=ExternalOutcome.SUCCESS, data=details)

    monkeypatch.setattr(ProjectConnectionService, "adapter_for", lambda *_args: Adapter())
    result = ProjectService(in_memory_uow).observe_context_merge("demo")

    assert result == {
        "project_id": "demo",
        "observed": True,
        "merged": True,
        "approved_context_sha": "merged-context-sha",
    }
    saved = in_memory_uow.projects.get_by_id("demo")
    assert saved.onboarding_checkpoint["approved_context_sha"] == "merged-context-sha"
    assert "pending_context" not in saved.onboarding_checkpoint


def test_incremental_merge_observation_recovers_its_own_identity_block(
    in_memory_uow, monkeypatch
):
    from types import SimpleNamespace

    from minime.domain.enums import ExternalOutcome, ProjectOnboardingStatus
    from minime.domain.models import Project
    from minime.services.project_connection_service import ProjectConnectionService

    project = Project(
        project_id="blocked-context",
        display_name="Blocked context",
        repository="example/blocked-context",
        project_type=ProjectType.BROWNFIELD,
        base_branch="main",
        provider_connections={"git_pr": {"provider_id": "github", "repository_url": "example/blocked-context", "auth_mode": "environment_app"}},
        onboarding_status=ProjectOnboardingStatus.BLOCKED,
        onboarding_reasons=["CONTEXT_PR_IDENTITY_INCOMPLETE"],
        onboarding_checkpoint={
            "pending_context": {
                "context_branch": "minime/context/blocked-context-zip",
                "base_sha": "base-sha",
                "base_branch": "main",
                "head_sha": "candidate-sha",
                "pull_request_number": 7,
                "pull_request_url": "https://github.com/example/blocked-context/pull/7",
            }
        },
    )
    in_memory_uow.projects.save(project)

    class Adapter:
        def get_pull_request_details(self, repository, number):
            return SimpleNamespace(
                outcome=ExternalOutcome.SUCCESS,
                data={
                    "repository": repository,
                    "number": number,
                    "url": "https://github.com/example/blocked-context/pull/7",
                    "head_branch": "minime/context/blocked-context-zip",
                    "head_sha": "candidate-sha",
                    "base_branch": "main",
                    "is_merged": True,
                    "merged_at": "2026-10-24T10:00:00Z",
                    "merge_commit_sha": "merged-sha",
                },
            )

    monkeypatch.setattr(ProjectConnectionService, "adapter_for", lambda *_args: Adapter())
    result = ProjectService(in_memory_uow).observe_context_merge("blocked-context")

    assert result["merged"] is True
    assert in_memory_uow.projects.get_by_id("blocked-context").onboarding_status is ProjectOnboardingStatus.PREPARED


def test_project_update_preserves_identity_and_can_change_settings(in_memory_uow):
    service = ProjectService(in_memory_uow)
    original = service.create_configured_project(_configuration())
    updated = service.update_configuration(
        original.project_id,
        ProjectConfigurationPatch(display_name="Renamed", base_branch="develop"),
    )

    assert updated.display_name == "Renamed"
    assert updated.repository == original.repository
    assert updated.project_id == original.project_id
    assert updated.base_branch == "develop"


def test_project_update_fails_closed_on_branch_change_with_invalid_binding(in_memory_uow):
    from minime.domain.models import ProjectManagedRepositoryBinding

    service = ProjectService(in_memory_uow)
    project = service.create_configured_project(_configuration())
    in_memory_uow.project_managed_repository_bindings.save(
        ProjectManagedRepositoryBinding(
            project_id=project.project_id,
            canonical_repository_identity=project.repository,
            managed_repository_root="/tmp/minime-invalid-binding",
            worktree_parent_dir="/tmp/minime-invalid-binding/.minime/worktrees",
            is_valid=False,
        )
    )

    with pytest.raises(ValueError, match="binding is invalid"):
        service.update_configuration(
            project.project_id, ProjectConfigurationPatch(base_branch="release")
        )

    assert in_memory_uow.projects.get_by_id(project.project_id).base_branch == "main"


def test_project_update_advances_verified_base_branch_and_binding(
    in_memory_uow, tmp_path, monkeypatch
):
    from minime.adapters.github import GitHubAdapter
    from minime.domain.enums import ExternalOutcome, ExternalReasonCode, RetrySafety
    from minime.domain.models import ExternalActionResult, ProjectManagedRepositoryBinding
    from minime.services import workspace_guard

    service = ProjectService(in_memory_uow)
    project = service.create_configured_project(_configuration())
    root = tmp_path / "repository"
    root.mkdir()
    binding = ProjectManagedRepositoryBinding(
        project_id=project.project_id,
        canonical_repository_identity=project.repository,
        managed_repository_root=str(root),
        worktree_parent_dir=str(root / ".minime/worktrees"),
    )
    in_memory_uow.project_managed_repository_bindings.save(binding)
    monkeypatch.setattr(workspace_guard, "is_binding_fully_valid", lambda _binding: True)
    monkeypatch.setattr(
        workspace_guard.ManagedWorkspaceGuard,
        "verify_managed_repository_ownership_marker",
        lambda *_args, **_kwargs: (True, "", None, None),
    )
    monkeypatch.setattr(
        workspace_guard.ManagedWorkspaceGuard,
        "verify_git_repository_identity",
        lambda *_args, **_kwargs: (True, None),
    )

    class BranchAdapter:
        def get_remote_branch_head(self, repository, branch, remote):
            assert repository == str(root)
            assert branch == "release"
            assert remote == "origin"
            return ExternalActionResult(
                outcome=ExternalOutcome.SUCCESS,
                source_adapter="test",
                reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
                retry_safety=RetrySafety.SAFE,
                data="abc123",
            )

    monkeypatch.setattr(
        GitHubAdapter,
        "for_project_connection",
        classmethod(lambda *_args, **_kwargs: BranchAdapter()),
    )
    updated = service.update_configuration(
        project.project_id, ProjectConfigurationPatch(base_branch="release")
    )

    saved_binding = in_memory_uow.project_managed_repository_bindings.get_by_project_id(
        project.project_id
    )
    assert updated.base_branch == "release"
    assert saved_binding.default_base_branch == "release"


def test_project_cli_update_uses_shared_configuration_service(in_memory_uow, tmp_path, monkeypatch):
    from contextlib import contextmanager

    from typer.testing import CliRunner

    from minime.cli import main as cli

    service = ProjectService(in_memory_uow)
    service.create_configured_project(_configuration())

    @contextmanager
    def session():
        yield in_memory_uow

    monkeypatch.setattr(cli.db_manager, "session", session)
    monkeypatch.setattr(cli, "PostgresPersistenceUnitOfWork", lambda value: value)

    async def profiles_available(self, profiles, project_root=None):
        assert profiles

    monkeypatch.setattr(cli.ProjectCatalogService, "validate_project_profiles", profiles_available)
    patch_path = tmp_path / "patch.json"
    patch_path.write_text('{"display_name":"Updated from CLI"}', encoding="utf-8")
    result = CliRunner().invoke(cli.app, ["project", "update", "demo", str(patch_path)])

    assert result.exit_code == 0, result.output
    assert "updated demo" in result.output
    assert in_memory_uow.projects.get_by_id("demo").display_name == "Updated from CLI"


def test_project_cli_rejects_unsupported_configuration_without_database_or_command_execution(
    tmp_path, monkeypatch
):
    from typer.testing import CliRunner

    from minime.cli import main as cli

    patch_path = tmp_path / "patch.json"
    patch_path.write_text('{"repository":"attacker/other","command":"touch /tmp/unsafe"}')

    def unexpected_database_access():
        raise AssertionError("invalid CLI patch must be rejected before database access")

    monkeypatch.setattr(cli.db_manager, "session", unexpected_database_access)
    result = CliRunner().invoke(cli.app, ["project", "update", "demo", str(patch_path)])

    assert result.exit_code == 1
    assert "project update failed" in result.output
    assert "Extra inputs are not permitted" in result.output
    assert not (tmp_path / "unsafe").exists()


def test_project_cli_prompts_for_credentials_without_echoing_them(
    in_memory_uow, tmp_path, monkeypatch
):
    import json
    from contextlib import contextmanager

    from typer.testing import CliRunner

    from minime.cli import main as cli

    ProjectService(in_memory_uow).create_configured_project(_configuration())

    @contextmanager
    def session():
        yield in_memory_uow

    monkeypatch.setattr(cli.db_manager, "session", session)
    monkeypatch.setattr(cli, "PostgresPersistenceUnitOfWork", lambda value: value)
    monkeypatch.setenv("MINIME_PROJECT_SECRET_ROOT", str(tmp_path / "secrets"))
    patch_path = tmp_path / "patch.json"
    connections = _configuration().provider_connections
    connections["git_pr"].auth_mode = "project_app"
    patch_path.write_text(
        json.dumps({"provider_connections": {key: value.model_dump() for key, value in connections.items()}}),
        encoding="utf-8",
    )
    private_key = "-----BEGIN PRIVATE KEY-----\ncli-secret\n-----END PRIVATE KEY-----"
    result = CliRunner().invoke(
        cli.app,
        ["project", "update", "demo", str(patch_path)],
        input=f"cli-app\ncli-installation\n{private_key}\n",
    )

    assert result.exit_code == 0, result.output
    assert private_key not in result.output
    assert "cli-secret" not in result.output


def test_project_patch_rejects_identity_fields():
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        ProjectConfigurationPatch.model_validate({"repository": "attacker/other"})


def test_project_lifecycle_pause_and_activate_does_not_change_onboarding(in_memory_uow):
    service = ProjectService(in_memory_uow)
    project = service.create_configured_project(_configuration())

    paused = service.set_lifecycle(project.project_id, active=False)
    activated = service.set_lifecycle(project.project_id, active=True)

    assert paused.status.value == "PAUSED"
    assert activated.status.value == "ACTIVE"
    assert activated.onboarding_status.value == "CONFIGURED"


def test_brownfield_service_registers_configuration_without_prepared_claim(in_memory_uow):
    project = ProjectService(in_memory_uow).create_configured_project(_configuration())

    assert project.repository == "example/demo"
    assert project.onboarding_status.value == "CONFIGURED"
    assert project.project_type == ProjectType.BROWNFIELD
    assert in_memory_uow.projects.get_by_id("demo").onboarding_status.value == "CONFIGURED"


def test_greenfield_activation_requires_previously_observed_bootstrap_merge(in_memory_uow):
    from minime.domain.enums import ProjectOnboardingStatus, ProjectStatus
    from minime.domain.models import Project

    in_memory_uow.projects.save(
        Project(
            project_id="new-project",
            display_name="New Project",
            repository="example/new-project",
            project_type=ProjectType.GREENFIELD,
            onboarding_status=ProjectOnboardingStatus.AWAITING_REVIEW,
            status=ProjectStatus.PAUSED,
        )
    )
    service = ProjectService(in_memory_uow)
    with pytest.raises(ValueError, match="exact bootstrap PR merge is observed"):
        service.set_lifecycle("new-project", active=True)
    assert in_memory_uow.projects.get_by_id("new-project").status == ProjectStatus.PAUSED
    assert in_memory_uow.jobs.list_by_project("new-project") == []

    project = in_memory_uow.projects.get_by_id("new-project")
    project.onboarding_status = ProjectOnboardingStatus.PREPARED
    in_memory_uow.projects.save(project)
    active = service.set_lifecycle("new-project", active=True)
    assert active.onboarding_status == ProjectOnboardingStatus.PREPARED
    assert in_memory_uow.jobs.list_by_project("new-project") == []


def test_greenfield_activation_api_returns_conflict_before_state_change(in_memory_uow, monkeypatch):
    from fastapi.testclient import TestClient

    from minime.api.app import app, get_current_operator, get_uow
    from minime.domain.enums import ProjectOnboardingStatus, ProjectStatus
    from minime.domain.models import Project

    in_memory_uow.projects.save(
        Project(
            project_id="new-project",
            display_name="New Project",
            repository="example/new-project",
            project_type=ProjectType.GREENFIELD,
            status=ProjectStatus.PAUSED,
            onboarding_status=ProjectOnboardingStatus.AWAITING_REVIEW,
        )
    )
    monkeypatch.setenv("MINIME_AUTH_ENABLED", "false")
    app.dependency_overrides[get_uow] = lambda: in_memory_uow
    app.dependency_overrides[get_current_operator] = lambda: object()
    try:
        response = TestClient(app).post("/api/v1/projects/new-project/activate")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 409
    assert in_memory_uow.projects.get_by_id("new-project").status == ProjectStatus.PAUSED
    assert in_memory_uow.jobs.list_by_project("new-project") == []


def test_bootstrap_merge_observation_requires_exact_pr_identity_and_merge_proof(
    in_memory_uow, monkeypatch
):
    from types import SimpleNamespace

    from minime.domain.enums import ExternalOutcome, ProjectOnboardingStatus
    from minime.domain.models import Project
    from minime.services.project_connection_service import ProjectConnectionService

    project = Project(
        project_id="greenfield",
        display_name="Greenfield",
        repository="example/greenfield",
        project_type=ProjectType.GREENFIELD,
        base_branch="main",
        provider_connections={
            "git_pr": {
                "provider_id": "github",
                "repository_url": "example/greenfield",
                "auth_mode": "environment_app",
            }
        },
        onboarding_status=ProjectOnboardingStatus.AWAITING_REVIEW,
        onboarding_checkpoint={
            "pull_request_number": 12,
            "pull_request_url": "https://github.com/example/greenfield/pull/12",
            "bootstrap_branch": "minime/bootstrap-greenfield",
            "base_branch": "main",
            "head_sha": "candidate-sha",
        },
    )
    in_memory_uow.projects.save(project)

    details = {
        "repository": "example/greenfield",
        "number": 12,
        "url": "https://github.com/example/greenfield/pull/12",
        "head_branch": "minime/bootstrap-greenfield",
        "head_sha": "candidate-sha",
        "base_branch": "main",
        "is_merged": True,
        "merged_at": "2026-10-22T12:00:00Z",
        "merge_commit_sha": "merge-sha",
    }

    class Adapter:
        def get_pull_request_details(self, repository, number):
            assert repository == "example/greenfield" and number == 12
            return SimpleNamespace(outcome=ExternalOutcome.SUCCESS, data=details)

    monkeypatch.setattr(ProjectConnectionService, "adapter_for", lambda *_args: Adapter())
    result = ProjectService(in_memory_uow).observe_bootstrap_merge("greenfield")

    assert result["merged"] is True
    assert result["merge_commit_sha"] == "merge-sha"
    stored = in_memory_uow.projects.get_by_id("greenfield")
    assert stored.onboarding_status == ProjectOnboardingStatus.PREPARED
    assert stored.onboarding_checkpoint["merge_commit_sha"] == "merge-sha"
    assert in_memory_uow.jobs.list_by_project("greenfield") == []


def test_bootstrap_merge_observation_does_not_prepare_stale_or_unobservable_pr(
    in_memory_uow, monkeypatch
):
    from types import SimpleNamespace

    from minime.domain.enums import ExternalOutcome, ProjectOnboardingStatus
    from minime.domain.models import Project
    from minime.services.project_connection_service import ProjectConnectionService

    project = Project(
        project_id="greenfield",
        display_name="Greenfield",
        repository="example/greenfield",
        project_type=ProjectType.GREENFIELD,
        provider_connections={
            "git_pr": {
                "provider_id": "github",
                "repository_url": "example/greenfield",
                "auth_mode": "environment_app",
            }
        },
        onboarding_status=ProjectOnboardingStatus.AWAITING_REVIEW,
        onboarding_checkpoint={
            "pull_request_number": 12,
            "pull_request_url": "https://github.com/example/greenfield/pull/12",
            "bootstrap_branch": "minime/bootstrap-greenfield",
            "base_branch": "main",
            "head_sha": "expected-sha",
        },
    )
    in_memory_uow.projects.save(project)
    details = {
        "repository": "example/greenfield",
        "number": 12,
        "url": "https://github.com/example/greenfield/pull/12",
        "head_branch": "minime/bootstrap-greenfield",
        "head_sha": "stale-sha",
        "base_branch": "main",
        "is_merged": True,
        "merged_at": "2026-10-22T12:00:00Z",
        "merge_commit_sha": "merge-sha",
    }
    monkeypatch.setattr(
        ProjectConnectionService,
        "adapter_for",
        lambda *_args: SimpleNamespace(
            get_pull_request_details=lambda *_args: SimpleNamespace(
                outcome=ExternalOutcome.SUCCESS, data=details
            )
        ),
    )
    result = ProjectService(in_memory_uow).observe_bootstrap_merge("greenfield")
    assert result["reason"] == "bootstrap_pr_identity_mismatch"
    assert in_memory_uow.projects.get_by_id("greenfield").onboarding_status == (
        ProjectOnboardingStatus.BLOCKED
    )


def test_greenfield_service_rejects_without_zip_before_persistence(in_memory_uow):
    configuration = _configuration(project_type=ProjectType.GREENFIELD)

    with pytest.raises(ValueError, match="requires a validated ZIP"):
        ProjectService(in_memory_uow).create_configured_project(configuration)

    assert in_memory_uow.projects.get_by_id("demo") is None


def test_greenfield_and_incremental_endpoints_run_blocking_coordinator_off_event_loop(
    in_memory_uow, monkeypatch
):
    import asyncio

    from fastapi.testclient import TestClient

    import minime.api.app as api_module
    from minime.api.app import app, get_current_operator, get_uow

    async def profiles_available(self, profiles):
        assert profiles

    def bootstrap_worker(configuration, archive, operator_email):
        with pytest.raises(RuntimeError):
            asyncio.get_running_loop()
        assert configuration.project_type is ProjectType.GREENFIELD
        assert archive == b"bootstrap-zip"
        assert operator_email == "operator@example.com"
        return {"onboarding_status": "PR_PENDING"}

    def context_worker(project_id, archive):
        with pytest.raises(RuntimeError):
            asyncio.get_running_loop()
        assert project_id == "demo"
        assert archive == b"incremental-zip"
        return {"pending_context": {"source_zip_sha256": "sha"}}

    monkeypatch.setattr(
        "minime.api.app.ProjectCatalogService.validate_project_profiles", profiles_available
    )
    monkeypatch.setattr(api_module, "_run_greenfield_bootstrap_in_session", bootstrap_worker)
    monkeypatch.setattr(api_module, "_run_incremental_context_in_session", context_worker)
    monkeypatch.setenv("MINIME_AUTH_ENABLED", "false")
    app.dependency_overrides[get_uow] = lambda: in_memory_uow
    app.dependency_overrides[get_current_operator] = lambda: type(
        "Operator", (), {"email": "operator@example.com"}
    )()
    import base64

    configuration = _configuration(project_type=ProjectType.GREENFIELD)
    try:
        client = TestClient(app)
        bootstrap = client.post(
            "/api/v1/projects/greenfield/bootstrap",
            json={
                "configuration": configuration.model_dump(mode="json"),
                "context_zip_base64": base64.b64encode(b"bootstrap-zip").decode(),
            },
        )
        incremental = client.post(
            "/api/v1/projects/demo/context",
            json={"context_zip_base64": base64.b64encode(b"incremental-zip").decode()},
        )
    finally:
        app.dependency_overrides.clear()

    assert bootstrap.status_code == 202, bootstrap.text
    assert incremental.status_code == 202, incremental.text


def test_versioned_project_api_requires_authenticated_operator(in_memory_uow):
    from fastapi.testclient import TestClient

    from minime.api.app import app, get_uow

    app.dependency_overrides[get_uow] = lambda: in_memory_uow
    try:
        response = TestClient(app).get("/api/v1/projects")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 401, response.json()


def test_project_query_aliases_require_authenticated_operator(in_memory_uow):
    from fastapi.testclient import TestClient

    from minime.api.app import app, get_uow

    app.dependency_overrides[get_uow] = lambda: in_memory_uow
    try:
        client = TestClient(app)
        listed = client.get("/projects")
        retrieved = client.get("/projects/not-a-real-project")
        context = client.get("/api/v1/projects/not-a-real-project/context")
        onboarding = client.get("/api/v1/projects/not-a-real-project/onboarding")
        verify_connections = client.post(
            "/api/v1/projects/not-a-real-project/connections/verify"
        )
        observe_merge = client.post(
            "/api/v1/projects/not-a-real-project/onboarding/observe-merge"
        )
    finally:
        app.dependency_overrides.clear()

    assert listed.status_code == 401
    assert retrieved.status_code == 401
    assert context.status_code == 401
    assert onboarding.status_code == 401
    assert verify_connections.status_code == 401
    assert observe_merge.status_code == 401


def test_versioned_project_api_creates_brownfield_configuration(in_memory_uow, monkeypatch):
    from fastapi.testclient import TestClient

    from minime.api.app import app, get_current_operator, get_uow

    async def profiles_available(self, profiles):
        assert profiles

    monkeypatch.setattr(
        "minime.api.app.ProjectCatalogService.validate_project_profiles", profiles_available
    )

    monkeypatch.setenv("MINIME_AUTH_ENABLED", "false")
    app.dependency_overrides[get_uow] = lambda: in_memory_uow
    app.dependency_overrides[get_current_operator] = lambda: object()
    try:
        response = TestClient(app).post(
            "/api/v1/projects", json=_configuration().model_dump(mode="json")
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201, response.json()
    assert response.json()["onboarding_status"] == "CONFIGURED"
    assert "private_key" not in response.text


def test_versioned_project_api_lifecycle_and_queries_are_configuration_only(
    in_memory_uow, monkeypatch
):
    from fastapi.testclient import TestClient

    from minime.api.app import app, get_current_operator, get_uow

    async def profiles_available(self, profiles):
        assert profiles

    monkeypatch.setattr(
        "minime.api.app.ProjectCatalogService.validate_project_profiles", profiles_available
    )
    monkeypatch.setenv("MINIME_AUTH_ENABLED", "false")
    app.dependency_overrides[get_uow] = lambda: in_memory_uow
    app.dependency_overrides[get_current_operator] = lambda: object()
    try:
        client = TestClient(app)
        created = client.post("/api/v1/projects", json=_configuration().model_dump(mode="json"))
        listed = client.get("/api/v1/projects")
        detail = client.get("/api/v1/projects/demo")
        updated = client.patch("/api/v1/projects/demo", json={"display_name": "Updated"})
        paused = client.post("/api/v1/projects/demo/pause")
        activated = client.post("/api/v1/projects/demo/activate")
    finally:
        app.dependency_overrides.clear()

    assert created.status_code == 201
    assert listed.status_code == 200 and len(listed.json()) == 1
    assert detail.status_code == 200 and detail.json()["onboarding_status"] == "CONFIGURED"
    assert updated.status_code == 200 and updated.json()["display_name"] == "Updated"
    assert paused.status_code == 200 and paused.json()["status"] == "PAUSED"
    assert activated.status_code == 200 and activated.json()["status"] == "ACTIVE"
    assert activated.json()["onboarding_status"] == "CONFIGURED"
    assert in_memory_uow.jobs.list_by_project("demo") == []


def test_provider_catalog_api_is_authenticated_and_contains_metadata_only(monkeypatch):
    from fastapi.testclient import TestClient

    from minime.api.app import app, get_current_operator

    monkeypatch.setenv("MINIME_AUTH_ENABLED", "false")
    app.dependency_overrides[get_current_operator] = lambda: object()
    try:
        response = TestClient(app).get("/api/v1/catalogs/providers")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    providers = response.json()
    assert {item["id"] for item in providers} == {"github", "ado"}
    assert all("repository_url" not in item for item in providers)
    assert "secret_reference" not in response.text


def test_versioned_project_api_rejects_greenfield_without_zip_before_persistence(
    in_memory_uow, monkeypatch, tmp_path
):
    from fastapi.testclient import TestClient

    from minime.api.app import app, get_current_operator, get_uow

    async def profiles_available(self, profiles):
        assert profiles

    monkeypatch.setattr(
        "minime.api.app.ProjectCatalogService.validate_project_profiles", profiles_available
    )
    monkeypatch.setenv("MINIME_AUTH_ENABLED", "false")
    monkeypatch.setenv("MINIME_PROJECT_SECRET_ROOT", str(tmp_path / "secrets"))
    app.dependency_overrides[get_uow] = lambda: in_memory_uow
    app.dependency_overrides[get_current_operator] = lambda: object()
    try:
        response = TestClient(app).post(
            "/api/v1/projects",
            json=_configuration(project_type=ProjectType.GREENFIELD).model_dump(mode="json"),
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 400
    assert "validated ZIP" in response.json()["detail"]
    assert in_memory_uow.projects.get_by_id("demo") is None
    assert not (tmp_path / "secrets").exists()


def test_authenticated_api_stores_project_key_outside_persistence(in_memory_uow, monkeypatch, tmp_path):
    import json
    import stat

    from fastapi.testclient import TestClient

    from minime.api.app import app, get_current_operator, get_uow

    async def profiles_available(self, profiles):
        assert profiles

    monkeypatch.setattr(
        "minime.api.app.ProjectCatalogService.validate_project_profiles", profiles_available
    )

    key = "-----BEGIN PRIVATE KEY-----\napi-secret-test\n-----END PRIVATE KEY-----"
    raw = _configuration().model_dump(mode="json")
    raw["provider_connections"]["git_pr"]["auth_mode"] = "project_app"
    raw["github_app_credentials"] = {
        "app_id": "api-app",
        "installation_id": "api-install",
        "private_key": key,
    }
    monkeypatch.setenv("MINIME_AUTH_ENABLED", "false")
    monkeypatch.setenv("MINIME_PROJECT_SECRET_ROOT", str(tmp_path / "secrets"))
    app.dependency_overrides[get_uow] = lambda: in_memory_uow
    app.dependency_overrides[get_current_operator] = lambda: object()
    try:
        response = TestClient(app).post("/api/v1/projects", json=raw)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201, response.json()
    assert key not in response.text
    assert response.json()["provider_connections"]["git_pr"]["credential_configured"] is True
    assert "secret_reference" not in response.json()["provider_connections"]["git_pr"]
    project = in_memory_uow.projects.get_by_id("demo")
    reference = project.provider_connections["git_pr"]["secret_reference"]
    stored_file = tmp_path / "secrets" / "demo" / f"{reference}.json"
    assert stat.S_IMODE(stored_file.stat().st_mode) == 0o600
    assert json.loads(stored_file.read_text())["private_key"] == key
    assert key not in str(project.model_dump(mode="json"))


def test_project_api_never_exposes_secret_reference(in_memory_uow, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from minime.api.app import app, get_current_operator, get_uow

    async def profiles_available(self, profiles):
        assert profiles

    monkeypatch.setattr(
        "minime.api.app.ProjectCatalogService.validate_project_profiles", profiles_available
    )

    raw = _configuration().model_dump(mode="json")
    raw["provider_connections"]["git_pr"]["auth_mode"] = "project_app"
    raw["github_app_credentials"] = {
        "app_id": "api-app",
        "installation_id": "api-install",
        "private_key": "-----BEGIN PRIVATE KEY-----\nresponse-test\n-----END PRIVATE KEY-----",
    }
    monkeypatch.setenv("MINIME_AUTH_ENABLED", "false")
    monkeypatch.setenv("MINIME_PROJECT_SECRET_ROOT", str(tmp_path / "secrets"))
    app.dependency_overrides[get_uow] = lambda: in_memory_uow
    app.dependency_overrides[get_current_operator] = lambda: object()
    try:
        client = TestClient(app)
        created = client.post("/api/v1/projects", json=raw)
        listed = client.get("/api/v1/projects")
        retrieved = client.get("/api/v1/projects/demo")
    finally:
        app.dependency_overrides.clear()

    assert created.status_code == 201
    for response in (created, listed, retrieved):
        assert response.status_code == 200 or response is created
        assert "secret_reference" not in response.text
        assert "response-test" not in response.text


def test_invalid_api_request_never_echoes_private_key(in_memory_uow, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from minime.api.app import app, get_current_operator, get_uow

    key = "-----BEGIN PRIVATE KEY-----very-secret-test-value"
    raw = _configuration().model_dump(mode="json")
    raw["provider_connections"]["git_pr"] = {
        "provider_id": "github",
        "repository_url": "https://github.com/example/demo",
        "auth_mode": "project_app",
    }
    raw["github_app_credentials"] = {
        "app_id": "123",
        "installation_id": "456",
        "private_key": key,
    }
    raw["agent_profiles"].pop("fallback")
    monkeypatch.setenv("MINIME_AUTH_ENABLED", "false")
    monkeypatch.setenv("MINIME_PROJECT_SECRET_ROOT", str(tmp_path / "secrets"))
    app.dependency_overrides[get_uow] = lambda: in_memory_uow
    app.dependency_overrides[get_current_operator] = lambda: object()
    try:
        response = TestClient(app).post("/api/v1/projects", json=raw)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert key not in response.text
    assert not (tmp_path / "secrets").exists()


def test_agent_catalog_requires_authentication(in_memory_uow):
    from fastapi.testclient import TestClient

    from minime.api.app import app, get_uow

    app.dependency_overrides[get_uow] = lambda: in_memory_uow
    try:
        response = TestClient(app).get("/api/v1/catalogs/agents")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 401


def test_agent_catalog_project_workspace_requires_bound_git_identity(
    in_memory_uow, tmp_path, monkeypatch
):
    from minime.domain.models import ProjectManagedRepositoryBinding
    from minime.services import workspace_guard

    project = ProjectService(in_memory_uow).create_configured_project(_configuration())
    root = tmp_path / "managed" / project.project_id
    root.mkdir(parents=True)
    in_memory_uow.project_managed_repository_bindings.save(
        ProjectManagedRepositoryBinding(
            project_id=project.project_id,
            canonical_repository_identity=project.repository,
            managed_repository_root=str(root),
            worktree_parent_dir=str(root / ".minime/worktrees"),
        )
    )
    monkeypatch.setattr(
        workspace_guard.ManagedWorkspaceGuard,
        "verify_managed_repository_ownership_marker",
        lambda *_args, **_kwargs: (True, "", None, None),
    )
    monkeypatch.setattr(
        workspace_guard.ManagedWorkspaceGuard,
        "verify_git_repository_identity",
        lambda *_args, **_kwargs: (True, None),
    )

    assert ProjectService(in_memory_uow).verified_managed_workspace_root(project.project_id) == root

    monkeypatch.setattr(
        workspace_guard.ManagedWorkspaceGuard,
        "verify_git_repository_identity",
        lambda *_args, **_kwargs: (False, "repository identity mismatch"),
    )
    assert ProjectService(in_memory_uow).verified_managed_workspace_root(project.project_id) is None


def test_agent_catalog_api_returns_only_validated_local_capabilities(in_memory_uow, monkeypatch):
    from fastapi.testclient import TestClient

    from minime.api.app import app, get_current_operator, get_uow

    def observed_catalog(self, project_root=None):
        assert project_root is None
        return {
            "agents": [
                {
                    "id": "codex",
                    "available": True,
                    "capability_status": "OBSERVED_READ_ONLY",
                    "models": {"verified-model": ["medium"]},
                }
            ],
            "capability_discovery": "read-only; no inference or provider probe was invoked",
        }

    monkeypatch.setattr(
        "minime.api.app.ProjectCatalogService.selection_catalog",
        lambda self, _registry: observed_catalog(self),
    )
    monkeypatch.setenv("MINIME_AUTH_ENABLED", "false")
    app.dependency_overrides[get_uow] = lambda: in_memory_uow
    app.dependency_overrides[get_current_operator] = lambda: object()
    try:
        response = TestClient(app).get("/api/v1/catalogs/agents")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["agents"][0]["models"] == {"verified-model": ["medium"]}
    assert "private_key" not in response.text
    assert "api_key" not in response.text


def test_agent_catalog_api_filters_disabled_models(monkeypatch):
    from fastapi.testclient import TestClient

    from minime.api.app import app, get_current_operator, get_uow

    async def observed_catalog(self, project_root=None):
        return {
            "agents": [
                {
                    "id": "opencode",
                    "available": True,
                    "models": {
                        "openrouter/deepseek/deepseek-chat": ["medium"],
                        "openrouter/other/disabled-model": ["low"],
                    },
                }
            ]
        }

    class MockRow:
        def __init__(self, canonical_model_id, is_enabled):
            self.canonical_model_id = canonical_model_id
            self.harness_id = "opencode"
            self.provider_id = "openrouter"
            self.is_enabled = is_enabled
            self.discovery_status = "available"
            self.capabilities = {"model_route": "openrouter"}

    class MockRegistry:
        def list(self):
            return [
                MockRow("openrouter/deepseek/deepseek-chat", True),
                MockRow("openrouter/other/disabled-model", False),
            ]

    class MockUow:
        provider_model_registry = MockRegistry()

    monkeypatch.setenv("MINIME_AUTH_ENABLED", "false")
    app.dependency_overrides[get_uow] = lambda: MockUow()
    app.dependency_overrides[get_current_operator] = lambda: object()
    try:
        response = TestClient(app).get("/api/v1/catalogs/agents")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    agents = response.json()["agents"]
    opencode = next(agent for agent in agents if agent["id"] == "opencode")
    # Only the enabled model should be in the returned models dict.
    assert "openrouter/deepseek/deepseek-chat" in opencode["models"]
    assert "openrouter/other/disabled-model" not in opencode["models"]


def test_agent_catalog_selection_does_not_invoke_provider_discovery(monkeypatch):
    from fastapi.testclient import TestClient

    from minime.api import app as api_module
    from minime.api.app import app, get_current_operator, get_uow

    class MockRow:
        harness_id = "opencode"
        provider_id = "openrouter"
        canonical_model_id = "openrouter/xiaomi/mimo-v2.6-flash-mopd"
        is_enabled = True
        discovery_status = "available"
        capabilities = {"model_route": "openrouter", "supported_efforts": ["medium"]}

    class MockRegistry:
        def list(self):
            return [MockRow()]

    class MockUow:
        provider_model_registry = MockRegistry()

    async def forbidden_discovery(*_args, **_kwargs):
        raise AssertionError("selection GET must not invoke provider discovery")

    monkeypatch.setattr(
        api_module.ProjectCatalogService,
        "agent_catalog",
        forbidden_discovery,
    )
    monkeypatch.setenv("MINIME_AUTH_ENABLED", "false")
    app.dependency_overrides[get_uow] = lambda: MockUow()
    app.dependency_overrides[get_current_operator] = lambda: object()
    try:
        response = TestClient(app).get("/api/v1/catalogs/agents")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    opencode = next(agent for agent in response.json()["agents"] if agent["id"] == "opencode")
    assert opencode["models"] == {
        "openrouter/xiaomi/mimo-v2.6-flash-mopd": ["medium"]
    }



@pytest.mark.asyncio
async def test_openrouter_models_share_transport_without_self_review(monkeypatch, in_memory_uow):
    from minime.services.project_catalog_service import ProjectCatalogService

    m4 = "openrouter/minimax/minimax-m4"
    deepseek = "openrouter/deepseek/deepseek-v4-pro"
    author_variant = m4 + ":nitro"
    profiles = {
        name: ProjectAgentProfile(
            agent_id="opencode",
            provider_id="openrouter",
            harness_id="opencode",
            route="openrouter",
            model_id=deepseek if name in {"independent_review", "fallback"} else m4,
            effort="medium",
        )
        for name in ("thinking", "execution", "independent_review", "fallback")
    }

    async def observed_catalog(_root=None):
        return {"agents": [{
            "id": "opencode",
            "roles": ["implementer", "reviewer"],
            "invocations": {"implementer": {}, "reviewer": {}},
            "file_edit_roles": ["implementer"],
            "read_only_roles": ["reviewer"],
            "capability_status": "OBSERVED_READ_ONLY",
            "models": {m4: None, deepseek: None, author_variant: None},
            "native_openspec_setup": True,
            "openspec_runtime": {"runtime_compatible": True},
        }]}

    catalog = ProjectCatalogService()
    monkeypatch.setattr(catalog, "agent_catalog", observed_catalog)
    service = ProjectService(in_memory_uow)
    service.create_configured_project(_configuration())

    await catalog.validate_project_profiles(profiles)
    saved = service.update_configuration("demo", ProjectConfigurationPatch(agent_profiles=profiles))
    assert saved.agent_profiles["independent_review"]["model_id"] == deepseek
    assert saved.agent_profiles["execution"]["model_id"] == m4

    profiles["independent_review"] = profiles["independent_review"].model_copy(
        update={"model_id": author_variant}
    )
    with pytest.raises(ValueError, match="cannot be the configured thinking author"):
        await catalog.validate_project_profiles(profiles)
    with pytest.raises(ValueError, match="distinct from the thinking author"):
        service.update_configuration("demo", ProjectConfigurationPatch(agent_profiles=profiles))
    assert in_memory_uow.projects.get_by_id("demo").agent_profiles["independent_review"]["model_id"] == deepseek
