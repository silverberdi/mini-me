"""Request-scoped read wrapper to eliminate N+1 queries within a single read call."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any


class _MemoizedListRepo:
    def __init__(self, repo: Any) -> None:
        self._repo = repo
        self._all_cache: list[Any] | None = None
        self._runs_cache: list[Any] | None = None
        self._by_project: dict[str, list[Any]] = {}
        self._by_project_limited: dict[str, tuple[int, list[Any]]] = {}

    def list_all(self) -> list[Any]:
        if self._all_cache is None:
            self._all_cache = list(self._repo.list_all())
        return list(self._all_cache)

    def list_runs(self) -> list[Any]:
        if self._runs_cache is None:
            self._runs_cache = list(self._repo.list_runs())
        return list(self._runs_cache)

    def list_by_project(self, project_id: str, limit: int | None = None) -> list[Any]:
        if limit is None:
            if project_id not in self._by_project:
                self._by_project[project_id] = list(self._repo.list_by_project(project_id))
            return list(self._by_project[project_id])
        cached = self._by_project_limited.get(project_id)
        if cached is not None and cached[0] >= limit:
            return list(cached[1][:limit])
        rows = list(self._repo.list_by_project(project_id, limit=limit))
        self._by_project_limited[project_id] = (limit, rows)
        return list(rows)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._repo, name)


class _BatchRunRepo:
    def __init__(self, repo: Any) -> None:
        self._repo = repo
        self._by_run: dict[str, list[Any]] = {}

    def preload(self, run_ids: Iterable[str]) -> None:
        missing = [rid for rid in dict.fromkeys(run_ids) if rid and rid not in self._by_run]
        if not missing:
            return
        if hasattr(self._repo, "list_by_runs"):
            loaded = self._repo.list_by_runs(missing)
            for rid in missing:
                self._by_run[rid] = list(loaded.get(rid, []))
            return
        if hasattr(self._repo, "list_by_run"):
            for rid in missing:
                self._by_run[rid] = list(self._repo.list_by_run(rid))

    def list_by_run(self, run_id: str, limit: int | None = None) -> list[Any]:
        if run_id not in self._by_run:
            if hasattr(self._repo, "list_by_run"):
                rows = (
                    list(self._repo.list_by_run(run_id, limit=limit))
                    if limit is not None
                    else list(self._repo.list_by_run(run_id))
                )
            else:
                rows = []
            self._by_run[run_id] = rows
        rows = self._by_run[run_id]
        return list(rows[:limit]) if limit is not None else list(rows)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._repo, name)


class RequestScopedReadUow:
    """Shares repository reads for a single request without cross-request state."""

    _PROJECT_REPOS = (
        "projects",
        "orchestration_runs",
        "changes",
        "jobs",
        "reviews",
        "audits",
        "budget_ledger",
        "budget_reservations",
    )
    _RUN_REPOS = ("orchestration_stage_events", "operator_actions")

    def __init__(self, uow: Any) -> None:
        self._uow = uow
        self._wrapped: dict[str, Any] = {}
        for name in self._PROJECT_REPOS:
            repo = getattr(uow, name, None)
            if repo is not None:
                self._wrapped[name] = _MemoizedListRepo(repo)
        for name in self._RUN_REPOS:
            repo = getattr(uow, name, None)
            if repo is not None:
                self._wrapped[name] = _BatchRunRepo(repo)

    def preload_run_telemetry(self, run_ids: Iterable[str]) -> None:
        ids = [rid for rid in dict.fromkeys(run_ids) if rid]
        if not ids:
            return
        for name in self._RUN_REPOS:
            repo = self._wrapped.get(name)
            if isinstance(repo, _BatchRunRepo):
                repo.preload(ids)

    def __getattr__(self, name: str) -> Any:
        if name in self._wrapped:
            return self._wrapped[name]
        return getattr(self._uow, name)
