"""Shared admission decisions for the single scheduler authority."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any


def _policy(project: Any) -> dict[str, Any]:
    value = getattr(project, "execution_policy", {}) or {}
    return value if isinstance(value, dict) else {}


class ProjectAdmissionPolicy:
    """Pure project-policy helpers reused by scheduler and durable dispatch."""

    @staticmethod
    def authorized_projects(projects: Iterable[Any]) -> list[Any]:
        selected = []
        for project in projects:
            status = getattr(getattr(project, "status", None), "value", getattr(project, "status", None))
            policy = _policy(project)
            if status != "ACTIVE" or not policy.get("is_executor", False):
                continue
            if policy.get("effective_pause") or policy.get("global_pause"):
                continue
            selected.append(project)
        return sorted(selected, key=lambda item: str(item.project_id))

    @staticmethod
    def resource_config(project: Any) -> tuple[str, int] | None:
        return ProjectAdmissionPolicy.resource_config_from_policy(_policy(project))

    @staticmethod
    def resource_config_from_policy(policy: dict[str, Any] | None) -> tuple[str, int] | None:
        policy = policy if isinstance(policy, dict) else {}
        resource = policy.get("shared_capacity_resource")
        capacity = policy.get("shared_capacity_limit")
        if not isinstance(resource, str) or not resource.strip():
            return None
        if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity < 1:
            return None
        return resource.strip(), capacity

    @staticmethod
    def sequential_fallback_enabled(projects: Iterable[Any]) -> bool:
        return any(bool(_policy(project).get("sequential_fallback_enabled")) for project in projects)
