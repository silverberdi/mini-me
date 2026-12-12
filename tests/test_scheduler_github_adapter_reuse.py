from __future__ import annotations

from datetime import UTC, datetime, timedelta
import os
import signal
from threading import Event, Thread
from time import monotonic
from types import SimpleNamespace

import httpx
import pytest

from minime.adapters.github import GitHubAdapter, GitHubAppAuth
from minime.domain.enums import ExternalOutcome
from minime.services.github_adapter_registry import GitHubAdapterRegistry
from minime.services.scheduler_wakeup import SchedulerWakeupBridge


def _project(
    project_id: str,
    repository: str = "owner/repo",
    *,
    auth_mode: str = "environment_app",
    secret_reference: str | None = None,
):
    connection = {
        "provider_id": "github",
        "auth_mode": auth_mode,
        "repository_url": repository,
    }
    if secret_reference is not None:
        connection["secret_reference"] = secret_reference
    return SimpleNamespace(
        project_id=project_id,
        provider_connections={"tickets": dict(connection), "git_pr": dict(connection)},
    )


def test_scheduler_cycles_reuse_installation_and_token_until_expiry():
    now = [datetime(2026, 12, 11, tzinfo=UTC)]
    calls: list[tuple[str, str, str | None]] = []
    token_exchange_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal token_exchange_count
        authorization = request.headers.get("Authorization")
        calls.append((request.method, request.url.path, authorization))
        if request.url.path == "/repos/owner/repo/installation":
            assert authorization == "Bearer app-jwt"
            return httpx.Response(200, json={"id": 42})
        if request.url.path == "/app/installations/42/access_tokens":
            assert authorization == "Bearer app-jwt"
            token_exchange_count += 1
            return httpx.Response(
                201,
                json={
                    "token": f"installation-token-{token_exchange_count}",
                    "expires_at": (now[0] + timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
                },
            )
        if request.url.path == "/repos/owner/repo":
            assert authorization == f"Bearer installation-token-{token_exchange_count}"
            return httpx.Response(200, json={"full_name": "owner/repo"})
        return httpx.Response(404)

    class TestAuth(GitHubAppAuth):
        def __init__(self):
            super().__init__(
                app_id="test-app",
                private_key_material="test-private-key",
                client=httpx.Client(
                    base_url="https://api.github.com", transport=httpx.MockTransport(handler)
                ),
                now=lambda: now[0].timestamp(),
            )

        def create_jwt(self) -> str:
            return "app-jwt"

    created: list[GitHubAdapter] = []

    def adapter_factory(_project_id, connection, _store):
        adapter = GitHubAdapter(
            auth=TestAuth(), repository=connection["repository_url"]
        )
        created.append(adapter)
        return adapter

    registry = GitHubAdapterRegistry(adapter_factory=adapter_factory)
    configured = _project("project-one")
    try:
        # These are the ticket and Git/PR leases the scheduler holds for one cycle.
        for _cycle in range(2):
            with registry.acquire(configured, "tickets") as tickets:
                with registry.acquire(configured, "git_pr") as git_pr:
                    assert tickets is git_pr
                    assert git_pr.verify_repository("owner/repo").outcome == ExternalOutcome.SUCCESS

        assert len(created) == 1
        assert calls.count(("GET", "/repos/owner/repo/installation", "Bearer app-jwt")) == 1
        assert calls.count(("POST", "/app/installations/42/access_tokens", "Bearer app-jwt")) == 1

        now[0] += timedelta(minutes=61)
        with registry.acquire(configured, "tickets") as tickets:
            assert tickets.verify_repository("owner/repo").outcome == ExternalOutcome.SUCCESS

        assert calls.count(("GET", "/repos/owner/repo/installation", "Bearer app-jwt")) == 1
        assert calls.count(("POST", "/app/installations/42/access_tokens", "Bearer app-jwt")) == 2
    finally:
        registry.close_all()


def test_scheduler_registry_keeps_sessions_isolated_between_projects():
    created: list[object] = []

    class Adapter:
        def close(self):
            pass

    def adapter_factory(_project_id, _connection, _store):
        adapter = Adapter()
        created.append(adapter)
        return adapter

    registry = GitHubAdapterRegistry(adapter_factory=adapter_factory)
    try:
        with registry.acquire(_project("project-one"), "tickets") as first:
            with registry.acquire(_project("project-two"), "tickets") as second:
                assert first is not second
        assert len(created) == 2
    finally:
        registry.close_all()


def test_scheduler_project_app_cycles_reuse_token_without_crossing_credentials():
    exchanges: list[str] = []
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.path == "/app/installations/42/access_tokens":
            exchanges.append(request.headers["Authorization"])
            return httpx.Response(
                201,
                json={"token": f"project-token-{len(exchanges)}", "expires_at": "2099-01-01T00:00:00Z"},
            )
        if request.url.path == "/repos/owner/repo":
            assert request.headers["Authorization"].startswith("Bearer project-token-")
            return httpx.Response(200, json={"full_name": "owner/repo"})
        return httpx.Response(404)

    class TestAuth(GitHubAppAuth):
        def __init__(self):
            super().__init__(
                app_id="project-app",
                installation_id="42",
                private_key_material="project-private-key",
                client=httpx.Client(
                    base_url="https://api.github.com", transport=httpx.MockTransport(handler)
                ),
            )

        def create_jwt(self) -> str:
            return "project-app-jwt"

    created: list[GitHubAdapter] = []

    def adapter_factory(_project_id, connection, _store):
        adapter = GitHubAdapter(
            auth=TestAuth(), repository=connection["repository_url"]
        )
        created.append(adapter)
        return adapter

    registry = GitHubAdapterRegistry(adapter_factory=adapter_factory)
    project_one = _project(
        "project-one", auth_mode="project_app", secret_reference="one"
    )
    project_two = _project(
        "project-two", auth_mode="project_app", secret_reference="two"
    )
    try:
        for _cycle in range(2):
            with registry.acquire(project_one, "tickets") as adapter:
                assert adapter.verify_repository("owner/repo").outcome == ExternalOutcome.SUCCESS
        with registry.acquire(project_two, "tickets") as adapter:
            assert adapter.verify_repository("owner/repo").outcome == ExternalOutcome.SUCCESS

        assert len(created) == 2
        assert calls.count(("GET", "/repos/owner/repo/installation")) == 0
        assert calls.count(("POST", "/app/installations/42/access_tokens")) == 2
    finally:
        registry.close_all()


def test_scheduler_signal_can_wake_idle_poll_wait_immediately():
    wakeup = SchedulerWakeupBridge("postgresql://unused")
    waiting = Event()
    outcome: dict[str, bool] = {}

    def wait_for_poll():
        waiting.set()
        outcome["woke"] = wakeup.wait(30)

    waiter = Thread(target=wait_for_poll)
    waiter.start()
    assert waiting.wait(timeout=1)
    wakeup.wake()
    waiter.join(timeout=1)

    assert not waiter.is_alive()
    assert outcome["woke"] is True


@pytest.mark.parametrize("shutdown_signal", [signal.SIGTERM, signal.SIGINT])
def test_scheduler_signal_interrupts_idle_poll_and_closes_runtime(monkeypatch, shutdown_signal):
    from minime.cli import main as cli_main

    wakeup_created = Event()

    class FakeWakeup:
        def __init__(self, _database_url):
            self.event = Event()
            self.wait_started = Event()
            self.stopped = False
            wakeups.append(self)
            wakeup_created.set()

        def start(self):
            pass

        def wait(self, timeout):
            self.wait_started.set()
            self.event.wait(min(timeout, 2))
            return self.event.is_set()

        def wake(self):
            self.event.set()

        def stop(self):
            self.stopped = True

    class FakeRegistry:
        def __init__(self):
            self.started = False
            self.closed = False
            registries.append(self)

        def start(self):
            self.started = True

        def close_all(self):
            self.closed = True

    class FakeUnitOfWork:
        def __init__(self, _session):
            self.projects = SimpleNamespace(list_all=lambda: [])
            self.orchestration_runs = SimpleNamespace(list_runs=lambda **_kwargs: [])

    class FakeUrl:
        def set(self, **_kwargs):
            return self

        def render_as_string(self, **_kwargs):
            return "postgresql://unused"

    wakeups = []
    registries = []

    class SessionManager:
        engine = SimpleNamespace(url=FakeUrl())

        @staticmethod
        def session():
            from contextlib import nullcontext
            return nullcontext(object())

    monkeypatch.setattr(cli_main, "db_manager", SessionManager())
    monkeypatch.setattr(cli_main, "PostgresPersistenceUnitOfWork", FakeUnitOfWork)
    monkeypatch.setattr(
        "minime.services.scheduler_wakeup.SchedulerWakeupBridge", FakeWakeup
    )
    monkeypatch.setattr(
        "minime.services.github_adapter_registry.GitHubAdapterRegistry", FakeRegistry
    )

    def send_shutdown_signal():
        assert wakeup_created.wait(timeout=2)
        assert wakeups[0].wait_started.wait(timeout=2)
        os.kill(os.getpid(), shutdown_signal)

    signal_sender = Thread(target=send_shutdown_signal)
    started_at = monotonic()
    signal_sender.start()
    cli_main.scheduler_run_cmd(poll_interval=120, max_iterations=None)
    elapsed = monotonic() - started_at
    signal_sender.join(timeout=2)

    assert not signal_sender.is_alive()
    assert elapsed < 1
    assert wakeups[0].stopped is True
    assert registries[0].started is True
    assert registries[0].closed is True

    cli_main.scheduler_run_cmd(poll_interval=120, max_iterations=0)
    assert wakeups[1].stopped is True
    assert registries[1].started is True
    assert registries[1].closed is True
