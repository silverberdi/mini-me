from __future__ import annotations

import asyncio
import json

import pytest

from minime.domain.enums import OrchestrationStage
from minime.services.event_broker import EventBroker
from minime.services.postgres_run_event_listener import PostgresRunEventListener


@pytest.mark.asyncio
async def test_listener_relays_only_valid_run_transition_payloads():
    published = []

    async def publish(event_type, data):
        published.append((event_type, data))

    listener = PostgresRunEventListener("postgresql://unused", publish)
    await listener._handle_notification(
        "minime_run_transition",
        json.dumps({"project_id": "p1", "run_id": "r1", "stage": OrchestrationStage.IMPLEMENTING.value}),
    )
    await listener._handle_notification("minime_run_transition", "{}")
    await listener._handle_notification("wrong_channel", "{}")
    await listener._handle_notification(
        "minime_run_transition",
        json.dumps({"project_id": "p" * 600, "run_id": "r1", "stage": "IMPLEMENTING"}),
    )

    assert published == [
        ("run.transition", {"project_id": "p1", "run_id": "r1", "stage": "IMPLEMENTING"})
    ]


@pytest.mark.asyncio
async def test_listener_validates_and_relays_scoped_projection_notifications():
    published = []

    async def publish(event_type, data):
        published.append((event_type, data))

    listener = PostgresRunEventListener("postgresql://unused", publish)
    await listener._handle_notification(
        "minime_projection_changed",
        json.dumps({"project_id": "project-a", "projection": "budget"}),
    )
    await listener._handle_notification(
        "minime_projection_changed",
        json.dumps({
            "project_id": "project-a",
            "projection": "budget",
            "run_id": "run-a",
            "reservation_id": "reservation-a",
        }),
    )
    await listener._handle_notification(
        "minime_projection_changed",
        json.dumps({"project_id": "project-a", "projection": "unknown"}),
    )
    await listener._handle_notification(
        "minime_projection_changed",
        json.dumps({"project_id": "project-a", "projection": "budget", "run_id": ""}),
    )
    await listener._handle_notification(
        "minime_projection_changed",
        json.dumps({"project_id": "project-a", "projection": "improvement", "secret": "x"}),
    )
    assert published == [
        ("projection.changed", {"project_id": "project-a", "projection": "budget"}),
        (
            "projection.changed",
            {
                "project_id": "project-a",
                "projection": "budget",
                "run_id": "run-a",
                "reservation_id": "reservation-a",
            },
        ),
    ]


@pytest.mark.asyncio
async def test_listener_relays_global_and_project_mcp_projection_invalidations_safely():
    published = []

    async def publish(event_type, data):
        published.append((event_type, data))

    listener = PostgresRunEventListener("postgresql://unused", publish)
    for projection in ("providers", "notices"):
        await listener._handle_notification(
            "minime_projection_changed",
            json.dumps({"project_id": None, "projection": projection}),
        )
    await listener._handle_notification(
        "minime_projection_changed",
        json.dumps({"project_id": None, "projection": "operator_notifications", "entity_id": "operator-a"}),
    )
    await listener._handle_notification(
        "minime_projection_changed",
        json.dumps({"project_id": "project-a", "projection": "mcp_connections", "entity_id": "connection-a"}),
    )
    await listener._handle_notification(
        "minime_projection_changed",
        json.dumps({"project_id": None, "projection": "budget"}),
    )
    await listener._handle_notification(
        "minime_projection_changed",
        json.dumps({"project_id": "project-a", "projection": "notices", "secret": "must-not-relay"}),
    )

    assert published == [
        ("projection.changed", {"project_id": None, "projection": "providers"}),
        ("projection.changed", {"project_id": None, "projection": "notices"}),
        ("projection.changed", {"project_id": None, "projection": "operator_notifications", "entity_id": "operator-a"}),
        ("projection.changed", {"project_id": "project-a", "projection": "mcp_connections", "entity_id": "connection-a"}),
    ]


@pytest.mark.asyncio
async def test_transition_queue_overflow_disconnects_only_slow_subscriber():
    broker = EventBroker(queue_size=1, keepalive_seconds=0.01)
    slow = broker.subscribe()
    healthy = broker.subscribe()
    slow_initial = asyncio.create_task(anext(slow))
    healthy_initial = asyncio.create_task(anext(healthy))
    await asyncio.sleep(0)

    await broker.publish("run.transition", {"run_id": "r1"})
    assert (await slow_initial).startswith("event: run.transition")
    assert (await healthy_initial).startswith("event: run.transition")

    await broker.publish("run.transition", {"run_id": "r2"})
    assert '"run_id":"r2"' in await anext(healthy)
    await broker.publish("run.transition", {"run_id": "r3"})

    # The healthy subscriber receives the queued event and remains connected.
    assert '"run_id":"r3"' in await anext(healthy)
    # The slow subscriber stream closes so the browser reconnects and re-reads its snapshot.
    with pytest.raises(StopAsyncIteration):
        await anext(slow)
    assert len(broker._subscribers) == 1
    await healthy.aclose()


@pytest.mark.asyncio
async def test_projection_queue_overflow_reconnects_only_slow_subscriber():
    broker = EventBroker(queue_size=1, keepalive_seconds=0.01)
    slow, healthy = broker.subscribe(), broker.subscribe()
    slow_initial = asyncio.create_task(anext(slow))
    healthy_initial = asyncio.create_task(anext(healthy))
    await asyncio.sleep(0)
    await broker.publish("projection.changed", {"project_id": "p1", "projection": "budget"})
    await slow_initial
    await healthy_initial
    await broker.publish("projection.changed", {"project_id": "p1", "projection": "budget"})
    await anext(healthy)
    await broker.publish("projection.changed", {"project_id": "p1", "projection": "budget"})
    assert "event: projection.changed" in await anext(healthy)
    assert len(broker._reconnect_required) == 1
    assert next(iter(broker._reconnect_required)) in broker._subscribers
    await healthy.aclose()
    await slow.aclose()
