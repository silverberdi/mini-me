"""Deterministic project selection for the single scheduler authority."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any


def _policy(project: Any) -> dict[str, Any]:
    value = getattr(project, "execution_policy", {}) or {}
    return value if isinstance(value, dict) else {}


class ProjectRotationSelector:
    """Derive the next project from durable projects and run history."""

    @staticmethod
    def authorized_projects(projects: Iterable[Any]) -> list[Any]:
        candidates = []
        for project in projects:
            policy = _policy(project)
            status = getattr(getattr(project, "status", None), "value", getattr(project, "status", None))
            if status != "ACTIVE" or not policy.get("is_executor", False):
                continue
            if policy.get("effective_pause") or policy.get("global_pause"):
                continue
            candidates.append(project)
        candidates.sort(key=lambda project: str(project.project_id))
        return candidates

    @staticmethod
    def parallel_authorized_projects(projects: Iterable[Any]) -> list[Any]:
        return ProjectRotationSelector.authorized_projects(projects)

    @staticmethod
    def latest_project_id(run_repository: Any) -> str | None:
        runs = run_repository.list_runs() if run_repository is not None else []
        return getattr(runs[0], "project_id", None) if runs else None

    def choose(self, projects: Iterable[Any], run_repository: Any) -> Any | None:
        projects = list(projects)
        candidates = self.parallel_authorized_projects(projects)
        if not candidates:
            return None
        last_id = self.latest_project_id(run_repository)
        if last_id is None:
            return candidates[0]
        for index, candidate in enumerate(candidates):
            if str(candidate.project_id) == str(last_id):
                return candidates[(index + 1) % len(candidates)]
        return candidates[0]
