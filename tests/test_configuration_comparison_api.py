"""API endpoint tests for /api/v1/dashboard/configuration-comparison (Issue #767)."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

from fastapi.testclient import TestClient

from minime.api.app import app, get_current_operator, get_uow
from minime.domain.models import AuthorizedOperator
from tests.test_configuration_comparison_service import _make_uow


def test_configuration_comparison_endpoint_requires_auth_and_filters():
    now = datetime(2026, 12, 21, 18, 0, tzinfo=UTC)
    uow, _ = _make_uow(now)
    uow.orchestration_worktree_ownerships = SimpleNamespace(list_active=lambda: [])

    app.dependency_overrides[get_uow] = lambda: uow
    try:
        # Unauthenticated request must fail closed
        unauth = TestClient(app).get("/api/v1/dashboard/configuration-comparison")
        assert unauth.status_code in {401, 403}

        app.dependency_overrides[get_current_operator] = lambda: AuthorizedOperator(
            email="operator@example.com"
        )
        resp = TestClient(app).get(
            "/api/v1/dashboard/configuration-comparison?window_days=30&cohort_id=benchmark:bench-1"
        )
        filtered = TestClient(app).get(
            "/api/v1/dashboard/configuration-comparison?window_days=30&project_id=proj-b"
        )
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    body = resp.json()
    assert body["ranking_allowed"] is True
    assert len(body["points"]) == 3
    assert len(body["unplotted"]) == 1

    assert filtered.status_code == 200
    f_body = filtered.json()
    assert f_body["ranking_allowed"] is False
    assert {p["run_id"] for p in f_body["points"]} == {"run-zero-no-verdict", "run-failed-cost"}
