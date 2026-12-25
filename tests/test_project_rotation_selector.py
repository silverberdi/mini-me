from types import SimpleNamespace

from minime.services.project_rotation_selector import ProjectRotationSelector
from minime.services.project_service import ProjectService
from minime.domain.models import Project


def project(project_id, *, executor=True, paused=False, rotation=False):
    return SimpleNamespace(
        project_id=project_id,
        status="ACTIVE",
        execution_policy={
            "is_executor": executor,
            "effective_pause": paused,
            "rotation_enabled": rotation,
        },
    )


def test_round_robin_uses_latest_durable_run_and_wraps():
    projects = [project("b", rotation=True), project("a", rotation=True), project("c", rotation=True)]
    runs = SimpleNamespace(list_runs=lambda **_: [SimpleNamespace(project_id="b")])
    selector = ProjectRotationSelector()
    assert selector.choose(projects, runs).project_id == "c"
    runs.list_runs = lambda **_: [SimpleNamespace(project_id="c")]
    assert selector.choose(projects, runs).project_id == "a"


def test_six_turns_are_a1_b1_c1_a2_b2_c2_without_a_cursor():
    projects = [project("c", rotation=True), project("a", rotation=True), project("b", rotation=True)]
    history = []
    runs = SimpleNamespace(list_runs=lambda **_: [SimpleNamespace(project_id=history[-1])] if history else [])
    selector = ProjectRotationSelector()
    for _ in range(6):
        history.append(selector.choose(projects, runs).project_id)
    assert history == ["a", "b", "c", "a", "b", "c"]


def test_selector_skips_paused_and_defaults_to_single_executor():
    projects = [project("a", paused=True), project("b"), project("c")]
    runs = SimpleNamespace(list_runs=lambda **_: [])
    assert ProjectRotationSelector().choose(projects, runs).project_id == "b"


def test_rotation_mode_is_off_when_legacy_policy_has_no_value():
    projects = [project("a", rotation=False), project("b", rotation=False)]
    assert ProjectRotationSelector.rotation_enabled(projects) is False


def test_parallel_scheduler_selects_all_authorized_projects_without_rotation():
    from minime.cli.main import _select_active_scheduler_projects

    projects = [
        project("b", rotation=False),
        project("a", rotation=False),
        project("unauthorized", executor=False, rotation=False),
    ]
    runs = SimpleNamespace(list_runs=lambda *, project_id, is_active=True: [])

    selected = _select_active_scheduler_projects(projects, runs)

    assert [item.project_id for item in selected] == ["a", "b"]


def test_parallel_scheduler_keeps_authorized_idle_and_active_projects_only():
    from minime.cli.main import _select_active_scheduler_projects

    projects = [
        project("active", rotation=False),
        project("idle", rotation=False),
        project("unauthorized", executor=False, rotation=False),
    ]
    runs = SimpleNamespace(
        list_runs=lambda *, project_id, is_active=True: [object()]
        if project_id == "active"
        else []
    )

    selected = _select_active_scheduler_projects(projects, runs)

    assert [item.project_id for item in selected] == ["idle", "active"]


class _Projects:
    def __init__(self, values): self.values = {p.project_id: p for p in values}
    def list_all(self): return list(self.values.values())
    def get_by_id(self, project_id): return self.values.get(project_id)
    def save(self, project): self.values[project.project_id] = project


class _Runs:
    def __init__(self, active=None): self.active = active or {}
    def list_runs(self, project_id=None, **_):
        return [self.active[project_id]] if project_id in self.active else []


class _Uow:
    def __init__(self, values, active=None):
        self.projects = _Projects(values)
        self.orchestration_runs = _Runs(active)
    def commit(self): pass


def test_global_mode_persists_in_existing_policy_and_does_not_resume_paused_projects():
    values = [project("a", rotation=True), project("b", rotation=True)]
    uow = _Uow(values)
    service = ProjectService(uow)
    assert service.set_rotation_enabled(True)["rotation_enabled"] is True
    service.set_rotation_enabled(False)
    assert all(p.execution_policy["rotation_enabled"] is False for p in uow.projects.list_all())
    assert uow.projects.get_by_id("b").execution_policy["global_pause"] is True
    service.set_rotation_enabled(True)
    assert uow.projects.get_by_id("b").execution_policy["global_pause"] is True


def test_participation_is_exclusive_when_global_rotation_is_off():
    values = [
        Project(
            project_id="a", display_name="a", repository="org/a", execution_policy={"is_executor": False}
        ),
        Project(
            project_id="b", display_name="b", repository="org/b", execution_policy={"is_executor": False}
        ),
    ]
    uow = _Uow(values)
    result = ProjectService(uow).set_project_participation("b", enabled=True)
    assert result["execution_policy"]["is_executor"] is True
    assert uow.projects.get_by_id("a").execution_policy["is_executor"] is False
