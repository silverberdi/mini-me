"""Deterministic regression for the scheduler/future dispatch handoff."""

from __future__ import annotations

from types import SimpleNamespace

from minime.domain.enums import OrchestrationStage
from minime.services.durable_sequential_dispatch import (
    DispatchDecision,
    DurableSequentialDispatcher,
)


class _EmptySession:
    def scalars(self, _statement):
        return SimpleNamespace(all=lambda: [])


def test_reconcile_excludes_registered_future_before_take() -> None:
    dispatcher = DurableSequentialDispatcher(_EmptySession())
    runs = {
        project_id: SimpleNamespace(
            project_id=project_id,
            id=f"run-{project_id}",
            current_stage=OrchestrationStage.EXPLORING,
            current_generation=1,
            current_candidate_sha=None,
        )
        for project_id in ("project-a", "project-b")
    }
    dispatcher._waiting_by_project = lambda: {project_id: [run] for project_id, run in runs.items()}
    taken: list[str] = []

    def take(**kwargs):
        taken.append(kwargs["project_id"])
        return DispatchDecision("DISPATCH")

    dispatcher.take = take

    dispatcher.reconcile_pending(
        owner_instance_id="scheduler-test",
        excluded_projects={"project-a"},
    )

    assert taken == ["project-b"]
