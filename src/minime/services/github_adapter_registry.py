"""Process-local GitHub App sessions with leased adapter lifetimes."""

from __future__ import annotations

import hashlib
import threading
from dataclasses import dataclass
from typing import Callable

from minime.adapters.github import GitHubAdapter
from minime.domain.models import Project
from minime.services.project_credential_store import ProjectCredentialStore
from minime.services.project_service import normalize_repository_identity


@dataclass
class _AdapterEntry:
    key: tuple[str, ...]
    adapter: GitHubAdapter
    active_leases: int = 0
    retired: bool = False
    closed: bool = False


class GitHubAdapterLease:
    """A request-scoped right to use one shared adapter until context exit."""

    def __init__(self, registry: "GitHubAdapterRegistry", entry: _AdapterEntry) -> None:
        self._registry = registry
        self._entry = entry
        self._released = False

    @property
    def adapter(self) -> GitHubAdapter:
        if self._released:
            raise RuntimeError("GitHub adapter lease has been released")
        return self._entry.adapter

    def __enter__(self) -> GitHubAdapter:
        return self.adapter

    def __exit__(self, *_exc: object) -> None:
        self.release()

    def release(self) -> None:
        if self._released:
            return
        self._released = True
        self._registry._release(self._entry)


class GitHubAdapterRegistry:
    """Reuse sessions per process without crossing project credential identities."""

    def __init__(
        self,
        credential_store: ProjectCredentialStore | None = None,
        adapter_factory: Callable[[str, dict, ProjectCredentialStore], GitHubAdapter]
        | None = None,
    ) -> None:
        self._credential_store = credential_store or ProjectCredentialStore()
        self._adapter_factory = adapter_factory or GitHubAdapter.for_project_connection
        self._condition = threading.Condition(threading.RLock())
        self._entries: dict[tuple[str, ...], _AdapterEntry] = {}
        self._retired: set[int] = set()
        self._closing = False

    @staticmethod
    def _connection(project: Project, responsibility: str) -> dict:
        if responsibility not in {"tickets", "git_pr"}:
            raise ValueError("Unknown project connection responsibility")
        connection = project.provider_connections.get(responsibility)
        if not isinstance(connection, dict) or connection.get("provider_id") != "github":
            raise ValueError(f"Project {responsibility} GitHub connection is unavailable")
        if not isinstance(connection.get("repository_url"), str):
            raise ValueError(f"Project {responsibility} repository identity is unavailable")
        return connection

    @staticmethod
    def _key(project: Project, connection: dict) -> tuple[str, ...]:
        repository = normalize_repository_identity(connection["repository_url"])
        auth_mode = connection.get("auth_mode")
        if auth_mode == "environment_app":
            return ("environment_app", project.project_id, repository)
        if auth_mode == "project_app":
            reference = connection.get("secret_reference")
            if not isinstance(reference, str) or not reference:
                raise ValueError("Project GitHub App credential reference is unavailable")
            fingerprint = hashlib.sha256(reference.encode("utf-8")).hexdigest()
            return ("project_app", project.project_id, fingerprint, repository)
        raise ValueError("Project GitHub connection has an unsupported auth mode")

    def acquire(self, project: Project, responsibility: str) -> GitHubAdapterLease:
        connection = self._connection(project, responsibility)
        key = self._key(project, connection)
        to_close: list[_AdapterEntry] = []
        creation_error: Exception | None = None
        with self._condition:
            if self._closing:
                raise RuntimeError("GitHub adapter registry is shutting down")
            to_close.extend(self._retire_unreferenced_locked(project))
            entry = self._entries.get(key)
            if entry is None:
                try:
                    adapter = self._adapter_factory(project.project_id, connection, self._credential_store)
                except Exception as exc:
                    creation_error = exc
                else:
                    entry = _AdapterEntry(key=key, adapter=adapter)
                    self._entries[key] = entry
            if creation_error is None:
                entry.active_leases += 1
        self._close_entries(to_close)
        if creation_error is not None:
            raise creation_error
        return GitHubAdapterLease(self, entry)

    def reconcile_project(self, project: Project) -> None:
        with self._condition:
            stale = self._retire_unreferenced_locked(project)
        self._close_entries(stale)

    def _retire_unreferenced_locked(self, project: Project) -> list[_AdapterEntry]:
        active_keys = {
            self._key(project, value)
            for value in project.provider_connections.values()
            if isinstance(value, dict)
            and value.get("provider_id") == "github"
            and value.get("auth_mode") in {"project_app", "environment_app"}
            and isinstance(value.get("repository_url"), str)
            and bool(value.get("repository_url", "").strip())
            and (
                value.get("auth_mode") == "environment_app"
                or (
                    isinstance(value.get("secret_reference"), str)
                    and bool(value.get("secret_reference"))
                )
            )
        }
        to_close: list[_AdapterEntry] = []
        for key, entry in list(self._entries.items()):
            if (
                key[0] in {"project_app", "environment_app"}
                and key[1] == project.project_id
                and key not in active_keys
            ):
                self._entries.pop(key)
                entry.retired = True
                self._retired.add(id(entry))
                if entry.active_leases == 0 and not entry.closed:
                    entry.closed = True
                    self._retired.discard(id(entry))
                    to_close.append(entry)
        return to_close

    def _release(self, entry: _AdapterEntry) -> None:
        to_close = False
        with self._condition:
            if entry.active_leases <= 0:
                raise RuntimeError("GitHub adapter lease count underflow")
            entry.active_leases -= 1
            if entry.retired and entry.active_leases == 0 and not entry.closed:
                entry.closed = True
                self._retired.discard(id(entry))
                to_close = True
            self._condition.notify_all()
        if to_close:
            entry.adapter.close()

    @staticmethod
    def _close_entries(entries: list[_AdapterEntry]) -> None:
        for entry in entries:
            entry.adapter.close()

    def close_all(self) -> None:
        """Stop acquisitions, drain all leases, then close every process client."""
        to_close: list[_AdapterEntry] = []
        with self._condition:
            self._closing = True
            entries = list(self._entries.values())
            self._entries.clear()
            for entry in entries:
                entry.retired = True
                self._retired.add(id(entry))
                if entry.active_leases == 0 and not entry.closed:
                    entry.closed = True
                    self._retired.discard(id(entry))
                    to_close.append(entry)
        self._close_entries(to_close)
        with self._condition:
            while self._retired:
                self._condition.wait()

    def start(self) -> None:
        """Allow a fresh ASGI lifespan after a prior lifespan drained and closed."""
        with self._condition:
            if self._entries or self._retired:
                raise RuntimeError("GitHub adapter registry still has active sessions")
            self._closing = False
