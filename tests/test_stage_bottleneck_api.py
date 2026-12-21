"""API endpoint tests for /api/v1/dashboard/stage-bottlenecks (Issue #768)."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

from fastapi.testclient import TestClient

from minime.api.app import app, get_current_operator, get_uow
from minime.domain.models import AuthorizedOperator
from tests.test_stage_bottleneck_service import _make_uow


def test_stage_bottlenecks_endpoint_requires_auth_and_filters():
    now = datetime(2026, 12, 21, 19, 0, tzinfo=UTC)
    uow, _ = _make_uow(now)
    uow.orchestration_worktree_ownerships = SimpleNamespace(list_active=lambda: [])

    app.dependency_overrides[get_uow] = lambda: uow
    try:
        unauth = TestClient(app).get("/api/v1/dashboard/stage-bottlenecks")
        assert unauth.status_code in {401, 403}

        app.dependency_overrides[get_current_operator] = lambda: AuthorizedOperator(
            email="operator@example.com"
        )
        resp = TestClient(app).get("/api/v1/dashboard/stage-bottlenecks?window_days=30&project_id=proj-a")
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    body = resp.json()
    assert body["unit"] == "min-run"
    assert body["contradictory_intervals_excluded"] == 1
    stages = {s["stage_key"]: s for s in body["stages"]}
    assert stages["IMPLEMENTING"]["effective_work_min"] == 9.0
    assert stages["IMPLEMENTING"]["capacity_wait_min"] == 2.0
    assert stages["IMPLEMENTING"]["human_approval_wait_min"] == 1.0
