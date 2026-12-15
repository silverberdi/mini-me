"""Tests for operational notices inbox, preferences, and promotion failure evaluation (#704)."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from minime.api.app import app, get_current_operator, get_uow
from minime.db.models import Base
from minime.db.repository import PostgresPersistenceUnitOfWork
from minime.domain.models import AuthorizedOperator


@pytest.fixture
def sqlite_uow_factory() -> Any:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    return SessionLocal


@pytest.fixture
def client(sqlite_uow_factory: Any) -> TestClient:
    operator = AuthorizedOperator(
        operator_id="op-1",
        email="operator@example.com",
        display_name="Operator",
        role="operator",
        is_active=True,
    )

    def _override_uow() -> Any:
        session = sqlite_uow_factory()
        uow = PostgresPersistenceUnitOfWork(session)
        try:
            yield uow
        finally:
            session.close()

    app.dependency_overrides[get_current_operator] = lambda: operator
    app.dependency_overrides[get_uow] = _override_uow
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_promotion_failure_records_idempotent_notice_and_marks_read(client: TestClient) -> None:
    empty = client.get("/api/v1/notices")
    assert empty.status_code == 200
    assert empty.json() == {"items": [], "unread_count": 0}

    payload = {
        "project_id": "multiplo",
        "target_kind": "pages",
        "issue_number": 152,
        "run_id": "run-152",
        "workflow_status": "success",
        "deploy_step_conclusion": "failure",
        "retries_exhausted": True,
        "planned_skip": False,
        "published": False,
        "failure_url": "https://github.com/Pilopia/multiplo/actions/runs/12345",
        "candidate_version": "abc1234",
        "published_version": None,
    }
    first = client.post("/api/v1/notices/promotion-outcomes", json=payload)
    assert first.status_code == 200
    assert first.json()["created"] is True
    assert first.json()["recorded"] is True
    item = first.json()["item"]
    assert item["project_id"] == "multiplo"
    assert item["issue_number"] == 152
    assert item["candidate_version"] == "abc1234"
    assert item["published_version"] is None
    assert item["failure_url"] == "https://github.com/Pilopia/multiplo/actions/runs/12345"

    # Reprocessing same failure must not duplicate
    second = client.post("/api/v1/notices/promotion-outcomes", json=payload)
    assert second.status_code == 200
    assert second.json()["created"] is False
    assert second.json()["recorded"] is True

    listed = client.get("/api/v1/notices").json()
    assert len(listed["items"]) == 1
    assert listed["unread_count"] == 1

    marked = client.post(f"/api/v1/notices/{item['id']}/read")
    assert marked.status_code == 200
    assert marked.json()["unread_count"] == 0
    assert marked.json()["item"]["is_read"] is True


def test_planned_skip_and_pending_retries_create_no_notice(client: TestClient) -> None:
    skip_res = client.post(
        "/api/v1/notices/promotion-outcomes",
        json={
            "project_id": "multiplo",
            "target_kind": "pages",
            "issue_number": 153,
            "deploy_step_conclusion": "skipped",
            "planned_skip": True,
            "retries_exhausted": True,
        },
    )
    assert skip_res.status_code == 200
    assert skip_res.json()["recorded"] is False

    retry_res = client.post(
        "/api/v1/notices/promotion-outcomes",
        json={
            "project_id": "multiplo",
            "target_kind": "pages",
            "issue_number": 154,
            "deploy_step_conclusion": "failure",
            "retries_exhausted": False,
        },
    )
    assert retry_res.status_code == 200
    assert retry_res.json()["recorded"] is False
    assert client.get("/api/v1/notices").json()["items"] == []


def test_disabling_external_delivery_preserves_inbox_and_skips_push(
    client: TestClient, sqlite_uow_factory: Any
) -> None:
    # Seed a push subscription for operator@example.com
    session = sqlite_uow_factory()
    uow = PostgresPersistenceUnitOfWork(session)
    uow.push_subscriptions.save(
        operator_id="operator@example.com",
        endpoint="https://fcm.googleapis.com/fcm/send/op-device",
        p256dh="p256dh",
        auth="auth",
    )
    uow.commit()
    session.close()

    # Disable external delivery in Administration -> Notifications
    upd = client.put(
        "/api/v1/notifications/preferences",
        json={
            "external_delivery_enabled": False,
            "human_required": True,
            "terminal_outcomes": True,
            "stage_transitions": True,
        },
    )
    assert upd.status_code == 200
    assert upd.json()["external_delivery_enabled"] is False

    with patch("minime.services.web_push_service.webpush") as mock_webpush:
        res = client.post(
            "/api/v1/notices/promotion-outcomes",
            json={
                "project_id": "boxio",
                "target_kind": "production",
                "issue_number": 99,
                "deploy_step_conclusion": "failure",
                "retries_exhausted": True,
                "failure_url": "https://github.com/Pilopia/boxio/actions/runs/999",
            },
        )
        assert res.status_code == 200
        assert res.json()["created"] is True
        mock_webpush.assert_not_called()

        # Re-enabling applies to future notices only, never resending historical notices
        re_enable = client.put(
            "/api/v1/notifications/preferences",
            json={
                "external_delivery_enabled": True,
                "human_required": True,
                "terminal_outcomes": True,
                "stage_transitions": True,
            },
        )
        assert re_enable.status_code == 200
        assert re_enable.json()["external_delivery_enabled"] is True
        mock_webpush.assert_not_called()

    # In-app inbox still has the notice
    inbox = client.get("/api/v1/notices").json()
    assert len(inbox["items"]) == 1
    assert inbox["items"][0]["project_id"] == "boxio"
