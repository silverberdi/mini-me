"""Deterministic project selection for the single scheduler authority."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any


def _policy(project: Any) -> dict[str, Any]:
    value = getattr(project, "execution_policy", {}) or {}
    return value if isinstance(value, dict) else {}


class ProjectRotationSelector:
    """Derive the next project from durable projects and run history.

    The selector deliberately owns no cursor or queue.  Its input is the
    persisted project list and the existing orchestration run repository.
    """

    @staticmethod
    def rotation_enabled(projects: Iterable[Any]) -> bool:
        for project in projects:
            value = _policy(project).get("rotation_enabled")
            if value is not None:
                return bool(value)
        return False

    @staticmethod
    def authorized_projects(projects: Iterable[Any], *, rotation_enabled: bool) -> list[Any]:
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
        if rotation_enabled:
            return candidates
        return candidates[:1]

    @staticmethod
    def parallel_authorized_projects(projects: Iterable[Any]) -> list[Any]:
        """Return every authorized project for the normal parallel scheduler path."""
        return ProjectRotationSelector.authorized_projects(projects, rotation_enabled=True)

    @staticmethod
    def latest_project_id(run_repository: Any) -> str | None:
        runs = run_repository.list_runs() if run_repository is not None else []
        return getattr(runs[0], "project_id", None) if runs else None

    def choose(self, projects: Iterable[Any], run_repository: Any) -> Any | None:
        projects = list(projects)
        enabled = self.rotation_enabled(projects)
        candidates = self.authorized_projects(projects, rotation_enabled=enabled)
        if not candidates:
            return None
        if not enabled:
            return candidates[0]
        last_id = self.latest_project_id(run_repository)
        if last_id is None:
            return candidates[0]
        for index, candidate in enumerate(candidates):
            if str(candidate.project_id) == str(last_id):
                return candidates[(index + 1) % len(candidates)]
        return candidates[0]
