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


def _execute_pg_notify(session: Session, channel: str, payload: str) -> None:
    """Queue a notification only when backed by a PostgreSQL session."""
    get_bind = getattr(session, "get_bind", None)
    if callable(get_bind):
        bind = get_bind()
        if getattr(getattr(bind, "dialect", None), "name", None) != "postgresql":
            return
    execute = getattr(session, "execute", None)
    if not callable(execute):
        return
    execute(
        text("SELECT pg_notify(:channel, :payload)"),
        {"channel": channel, "payload": payload},
    )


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
    _execute_pg_notify(session, SCHEDULER_WAKEUP_CHANNEL, serialized)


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

    _execute_pg_notify(session, RUN_TRANSITION_CHANNEL, serialized)


def notify_projection_changed(
    session: Session,
    *,
    project_id: str | None,
    projection: str,
    run_id: str | None = None,
    reservation_id: str | None = None,
    entity_id: str | None = None,
) -> None:
    """Queue a scoped invalidation hint in the writer's transaction."""
    global_projections = {"providers", "notices", "operator_notifications", "mcp_connections"}
    if projection not in {"budget", "improvement", "projects", *global_projections}:
        raise ValueError("Unsupported projection notification")
    if (project_id is None and projection not in global_projections) or (
        project_id is not None and projection in global_projections - {"mcp_connections"}
    ):
        raise ValueError("Projection scope does not match its project identity")
    identity = {"project_id": project_id, "projection": projection}
    if run_id is not None:
        identity["run_id"] = run_id
    if reservation_id is not None:
        identity["reservation_id"] = reservation_id
    if entity_id is not None:
        identity["entity_id"] = entity_id
    payload = json.dumps(identity, separators=(",", ":"))
    if len(payload.encode("utf-8")) > PROJECTION_CHANGED_MAX_PAYLOAD_BYTES:
        raise ValueError("Projection notification payload exceeds 512 bytes")
    _execute_pg_notify(session, PROJECTION_CHANGED_CHANNEL, payload)
