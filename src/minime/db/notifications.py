"""Transactional PostgreSQL notifications for persisted orchestration transitions."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

RUN_TRANSITION_CHANNEL = "minime_run_transition"
PROJECTION_CHANGED_CHANNEL = "minime_projection_changed"
PROJECTION_CHANGED_MAX_PAYLOAD_BYTES = 512
SCHEDULER_WAKEUP_CHANNEL = "minime_scheduler_wakeup"
SCHEDULER_WAKEUP_MAX_PAYLOAD_BYTES = 512


def notify_scheduler_wakeup(
    session: Session, *, project_id: str, run_id: str, action_id: str, reason: str
) -> None:
    """Queue an ephemeral Scheduler hint in the current transaction."""
    payload: dict[str, Any] = {
        "project_id": project_id,
        "run_id": run_id,
        "action_id": action_id,
        "reason": reason,
    }
    serialized = json.dumps(payload, separators=(",", ":"))
    if len(serialized.encode("utf-8")) > SCHEDULER_WAKEUP_MAX_PAYLOAD_BYTES:
        raise ValueError("Scheduler wake-up notification payload exceeds 512 bytes")
    session.execute(
        text("SELECT pg_notify(:channel, :payload)"),
        {"channel": SCHEDULER_WAKEUP_CHANNEL, "payload": serialized},
    )


def notify_run_transition(
    session: Session, *, project_id: str, run_id: str, stage: str
) -> None:
    """Queue a minimal Run transition hint in the current database transaction."""
    payload: dict[str, Any] = {
        "project_id": project_id,
        "run_id": run_id,
        "stage": stage,
    }
    serialized = json.dumps(payload, separators=(",", ":"))
    if len(serialized.encode("utf-8")) > 512:
        raise ValueError("Run transition notification payload exceeds 512 bytes")

    session.execute(
        text("SELECT pg_notify(:channel, :payload)"),
        {"channel": RUN_TRANSITION_CHANNEL, "payload": serialized},
    )


def notify_projection_changed(
    session: Session,
    *,
    project_id: str,
    projection: str,
    run_id: str | None = None,
    reservation_id: str | None = None,
) -> None:
    """Queue a scoped invalidation hint in the writer's transaction."""
    if projection not in {"budget", "improvement", "projects"}:
        raise ValueError("Unsupported projection notification")
    identity = {"project_id": project_id, "projection": projection}
    if run_id is not None:
        identity["run_id"] = run_id
    if reservation_id is not None:
        identity["reservation_id"] = reservation_id
    payload = json.dumps(identity, separators=(",", ":"))
    if len(payload.encode("utf-8")) > PROJECTION_CHANGED_MAX_PAYLOAD_BYTES:
        raise ValueError("Projection notification payload exceeds 512 bytes")
    session.execute(
        text("SELECT pg_notify(:channel, :payload)"),
        {"channel": PROJECTION_CHANGED_CHANNEL, "payload": payload},
    )
