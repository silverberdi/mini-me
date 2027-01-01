"""Regression for the #831 scheduler admission boundary.

This is deliberately narrow: the private PostgreSQL test exercises the real
CLI entry point and controls the executor at the durable boundary. These tests
pin the selection invariant that made the preserved campaign omit B.
"""

from types import SimpleNamespace

from minime.cli.main import _select_active_scheduler_projects


def _project(project_id: str, *, executor: bool = True):
    return SimpleNamespace(
        project_id=project_id,
        status="ACTIVE",
        execution_policy={"is_executor": executor, "rotation_enabled": False},
    )


def test_active_project_does_not_hide_independent_idle_project():
    projects = [_project("agenda"), _project("inventory"), _project("not-authorized", executor=False)]
    runs = SimpleNamespace(
        list_runs=lambda *, project_id, is_active=True: [object()]
        if project_id == "agenda" and is_active
        else []
    )

    selected = _select_active_scheduler_projects(projects, runs)

    assert [project.project_id for project in selected] == ["inventory", "agenda"]


def test_repeated_selection_preserves_project_fifo_inputs_without_duplicate_projects():
    projects = [_project("agenda"), _project("inventory")]
    runs = SimpleNamespace(list_runs=lambda *, project_id, is_active=True: [])

    first = _select_active_scheduler_projects(projects, runs)
    second = _select_active_scheduler_projects(projects, runs)

    assert [project.project_id for project in first] == ["agenda", "inventory"]
    assert [project.project_id for project in second] == ["agenda", "inventory"]
    assert len({project.project_id for project in first + second}) == 2
