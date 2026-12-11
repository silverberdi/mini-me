from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier, Event, Lock, Thread
from types import SimpleNamespace

import httpx

from minime.adapters.github import GitHubAdapter, GitHubAppAuth
from minime.domain.enums import ExternalOutcome
from minime.domain.models import ExternalActionResult
from minime.services.github_adapter_registry import GitHubAdapterRegistry
from minime.services.project_connection_service import ProjectConnectionService


class FakeAdapter:
    def __init__(self) -> None:
        self.close_count = 0

    def close(self) -> None:
        self.close_count += 1

    @staticmethod
    def verify_connection_permissions(_repository, _responsibility):
        return ExternalActionResult(
            outcome=ExternalOutcome.SUCCESS,
            source_adapter="test",
            data={"repository": "owner/repo", "permissions": {}},
        )


def project(
    project_id: str,
    tickets_ref: str,
    git_ref: str | None = None,
    *,
    tickets_repo: str = "owner/tickets",
    git_repo: str = "owner/repo",
):
    return SimpleNamespace(
        project_id=project_id,
        provider_connections={
            "tickets": {
                "provider_id": "github", "auth_mode": "project_app",
                "secret_reference": tickets_ref, "repository_url": tickets_repo,
            },
            "git_pr": {
                "provider_id": "github", "auth_mode": "project_app",
                "secret_reference": git_ref or tickets_ref, "repository_url": git_repo,
            },
        },
    )


def registry_with_created(created: list[FakeAdapter]) -> GitHubAdapterRegistry:
    def factory(_project_id, _connection, _store):
        adapter = FakeAdapter()
        created.append(adapter)
        return adapter

    return GitHubAdapterRegistry(adapter_factory=factory)


def test_reuses_same_repository_session_and_keeps_projects_isolated():
    created: list[FakeAdapter] = []
    registry = registry_with_created(created)
    one = project("project-one", "credential-one")
    two = project("project-two", "credential-two")

    with registry.acquire(one, "tickets") as first:
        with registry.acquire(one, "tickets") as repeated:
            with registry.acquire(one, "git_pr") as other_repository:
                with registry.acquire(two, "tickets") as other_project:
                    assert repeated is first
                    assert other_repository is not first
                    assert other_project is not first
    assert len(created) == 3
    registry.close_all()
    assert all(adapter.close_count == 1 for adapter in created)


def test_environment_session_never_shares_project_app_session():
    created: list[FakeAdapter] = []
    registry = registry_with_created(created)
    project_app = project("project-one", "credential-one")
    environment_app = SimpleNamespace(
        project_id="project-one",
        provider_connections={
            "tickets": {
                "provider_id": "github", "auth_mode": "environment_app",
                "repository_url": "owner/repo-one",
            },
            "git_pr": {
                "provider_id": "github", "auth_mode": "environment_app",
                "repository_url": "owner/repo-one",
            },
        },
    )
    other_environment_project = SimpleNamespace(
        project_id="project-two",
        provider_connections={
            "tickets": {
                "provider_id": "github", "auth_mode": "environment_app",
                "repository_url": "owner/repo-two",
            },
            "git_pr": {
                "provider_id": "github", "auth_mode": "environment_app",
                "repository_url": "owner/repo-two",
            },
        },
    )

    with registry.acquire(project_app, "tickets") as project_adapter:
        with registry.acquire(environment_app, "tickets") as environment_adapter:
            assert project_adapter is not environment_adapter
            with registry.acquire(environment_app, "git_pr") as same_environment:
                assert same_environment is environment_adapter
            with registry.acquire(other_environment_project, "tickets") as other_environment:
                assert other_environment is not environment_adapter

    assert len(created) == 3
    registry.close_all()
    assert all(adapter.close_count == 1 for adapter in created)


def test_project_app_adapter_is_bound_to_the_connection_repository(monkeypatch):
    class FakeAuth:
        def close(self):
            pass

    monkeypatch.setattr(
        "minime.adapters.github.GitHubAppAuth",
        lambda **_kwargs: FakeAuth(),
    )
    store = SimpleNamespace(
        load_github_app=lambda _project_id, _reference: {
            "app_id": "app", "installation_id": "installation", "private_key": "private"
        }
    )
    adapter = GitHubAdapter.for_project_connection(
        "project-one",
        {
            "auth_mode": "project_app",
            "secret_reference": "credential-reference",
            "repository_url": "https://github.com/Owner/Repo",
        },
        store,
    )

    assert adapter._default_repository == "owner/repo"
    adapter.close()


def test_project_connection_operation_holds_and_releases_its_registry_lease():
    created: list[FakeAdapter] = []
    registry = registry_with_created(created)
    configured = project("project-one", "credential-one")
    service = ProjectConnectionService(registry=registry)

    adapter = service.require_git_pr_write(configured)

    assert adapter is created[0]
    assert adapter.close_count == 0
    service.close()
    registry.close_all()
    assert adapter.close_count == 1


def test_rotation_retires_new_lookups_but_drains_existing_lease_before_close():
    created: list[FakeAdapter] = []
    registry = registry_with_created(created)
    configured = project("project-one", "old-credential")
    old_lease = registry.acquire(configured, "tickets")
    old_adapter = old_lease.adapter

    rotated = project("project-one", "new-credential")
    registry.reconcile_project(rotated)
    with registry.acquire(rotated, "tickets") as new_adapter:
        assert new_adapter is not old_adapter
        assert old_adapter.close_count == 0
        old_lease.release()
        assert old_adapter.close_count == 1
        assert new_adapter.close_count == 0

    registry.close_all()
    assert new_adapter.close_count == 1


def test_environment_repository_rotation_drains_the_retired_session():
    created: list[FakeAdapter] = []
    registry = registry_with_created(created)

    def environment_project(repository: str):
        return SimpleNamespace(
            project_id="project-one",
            provider_connections={
                responsibility: {
                    "provider_id": "github",
                    "auth_mode": "environment_app",
                    "repository_url": repository,
                }
                for responsibility in ("tickets", "git_pr")
            },
        )

    old_project = environment_project("owner/old")
    old_lease = registry.acquire(old_project, "tickets")
    old_adapter = old_lease.adapter
    rotated_project = environment_project("owner/new")

    registry.reconcile_project(rotated_project)
    assert old_adapter.close_count == 0
    with registry.acquire(rotated_project, "tickets") as current:
        assert current is not old_adapter
        old_lease.release()
        assert old_adapter.close_count == 1

    registry.close_all()
    assert all(adapter.close_count == 1 for adapter in created)


def test_repository_rotation_retires_only_the_unreferenced_repository_session():
    created: list[FakeAdapter] = []
    registry = registry_with_created(created)
    configured = project(
        "project-one", "shared-credential", tickets_repo="owner/old", git_repo="owner/git"
    )
    old_ticket = registry.acquire(configured, "tickets")
    old_ticket_adapter = old_ticket.adapter
    git_session = registry.acquire(configured, "git_pr")

    rotated = project(
        "project-one", "shared-credential", tickets_repo="owner/new", git_repo="owner/git"
    )
    registry.reconcile_project(rotated)
    assert old_ticket_adapter.close_count == 0
    with registry.acquire(rotated, "tickets") as new_ticket:
        assert new_ticket is not old_ticket_adapter
        old_ticket.release()
        assert old_ticket_adapter.close_count == 1
        assert git_session.adapter.close_count == 0

    git_session.release()
    registry.close_all()
    assert len(created) == 3
    assert all(adapter.close_count == 1 for adapter in created)


def test_concurrent_acquisitions_create_one_adapter_for_identity():
    created: list[FakeAdapter] = []
    registry = registry_with_created(created)
    configured = project("project-one", "credential-one")
    barrier = Barrier(8)

    def acquire_and_read(_index: int):
        barrier.wait()
        with registry.acquire(configured, "tickets") as adapter:
            return adapter

    with ThreadPoolExecutor(max_workers=8) as executor:
        adapters = list(executor.map(acquire_and_read, range(8)))

    assert len(created) == 1
    assert all(adapter is adapters[0] for adapter in adapters)
    registry.close_all()
    assert created[0].close_count == 1


def test_failed_factory_still_closes_unreferenced_rotated_adapter():
    created: list[FakeAdapter] = []
    registry = registry_with_created(created)
    old_project = project("project-one", "old-credential")
    with registry.acquire(old_project, "tickets") as old:
        pass
    registry._adapter_factory = lambda *_args: (_ for _ in ()).throw(RuntimeError("factory failed"))

    try:
        registry.acquire(project("project-one", "new-credential"), "tickets")
    except RuntimeError as exc:
        assert str(exc) == "factory failed"
    else:
        raise AssertionError("factory failure should propagate")

    assert old.close_count == 1


def test_close_all_waits_for_lease_then_closes_session():
    created: list[FakeAdapter] = []
    registry = registry_with_created(created)
    lease = registry.acquire(project("project-one", "credential-one"), "tickets")
    close_started = Event()
    close_finished = Event()

    def close_registry():
        close_started.set()
        registry.close_all()
        close_finished.set()

    closer = Thread(target=close_registry)
    closer.start()
    assert close_started.wait(timeout=1)
    assert not close_finished.wait(timeout=0.05)
    assert created[0].close_count == 0
    lease.release()
    closer.join(timeout=1)

    assert close_finished.is_set()
    assert created[0].close_count == 1


def test_lease_releases_when_operation_raises():
    created: list[FakeAdapter] = []
    registry = registry_with_created(created)
    configured = project("project-one", "credential-one")

    try:
        with registry.acquire(configured, "tickets"):
            raise RuntimeError("read failed")
    except RuntimeError as exc:
        assert str(exc) == "read failed"

    with registry.acquire(configured, "tickets") as adapter:
        assert adapter is created[0]
        assert adapter.close_count == 0
    registry.close_all()
    assert created[0].close_count == 1


def test_installation_token_is_reused_until_expiring_and_then_refreshed():
    now = [datetime(2026, 12, 11, tzinfo=UTC)]
    exchanges = 0

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal exchanges
        assert request.method == "POST"
        assert request.url.path == "/app/installations/42/access_tokens"
        exchanges += 1
        return httpx.Response(201, json={
            "token": f"installation-token-{exchanges}",
            "expires_at": (now[0] + timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
        })

    client = httpx.Client(base_url="https://api.github.com", transport=httpx.MockTransport(respond))
    auth = GitHubAppAuth(
        app_id="test-app", installation_id="42", private_key_material="unused",
        client=client, now=lambda: now[0].timestamp(), token="fallback-token",
    )
    auth.create_jwt = lambda: "test-jwt"

    assert auth.get_installation_token() == "installation-token-1"
    assert auth.get_installation_token() == "installation-token-1"
    assert exchanges == 1

    now[0] += timedelta(minutes=61)
    assert auth.get_installation_token() == "installation-token-2"
    assert exchanges == 2
    auth.close()


def test_concurrent_token_refresh_performs_one_exchange():
    exchanges = 0
    exchange_lock = Lock()

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal exchanges
        with exchange_lock:
            exchanges += 1
            exchange_number = exchanges
        return httpx.Response(201, json={
            "token": f"installation-token-{exchange_number}",
            "expires_at": "2027-01-01T00:00:00Z",
        })

    auth = GitHubAppAuth(
        app_id="test-app", installation_id="42", private_key_material="unused",
        client=httpx.Client(base_url="https://api.github.com", transport=httpx.MockTransport(respond)),
        now=lambda: datetime(2026, 12, 11, tzinfo=UTC).timestamp(), token="fallback-token",
    )
    auth.create_jwt = lambda: "test-jwt"
    barrier = Barrier(8)

    def get_token(_index: int) -> str:
        barrier.wait()
        return auth.get_installation_token()

    with ThreadPoolExecutor(max_workers=8) as executor:
        tokens = list(executor.map(get_token, range(8)))

    assert tokens == ["installation-token-1"] * 8
    assert exchanges == 1
    auth.close()
