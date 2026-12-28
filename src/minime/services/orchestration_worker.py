"""Canonical worker boundary for scheduler and API Run deliveries."""

from __future__ import annotations

from contextlib import ExitStack
from pathlib import Path
from typing import Any, Callable

from minime.db.repository import PostgresPersistenceUnitOfWork
from minime.services.agent_runner import CliAgentRunner
from minime.services.capacity_lifecycle_service import CapacityLifecycleService
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator
from minime.services.worktree_manager import WorktreeManager


async def execute_orchestration_worker(
    *,
    project_id: str,
    request: Any,
    session_factory: Callable[[], Any],
    adapter_registry: Any,
    target_run_id: str | None = None,
) -> Any:
    """Execute exactly one durable delivery in a fresh worker session.

    The caller owns scheduler/API admission and notification policy. This function
    owns the worker session, adapter leases, coordinator construction, and commit.
    """
    session = session_factory()
    uow = PostgresPersistenceUnitOfWork(session)
    leases = ExitStack()
    try:
        project = uow.projects.get_by_id(project_id)
        if project is None:
            raise ValueError(f"Project '{project_id}' not found")
        binding = uow.project_managed_repository_bindings.get_by_project_id(project_id)
        if binding is None or not binding.managed_repository_root:
            raise ValueError("Verified managed repository binding is required")

        runner = CliAgentRunner.for_project_profiles(
            project.agent_profiles,
            capacity_service=CapacityLifecycleService(uow),
        )
        git_pr_adapter = leases.enter_context(adapter_registry.acquire(project, "git_pr"))
        ticket_adapter = leases.enter_context(adapter_registry.acquire(project, "tickets"))
        coordinator = NativeOrchestrationCoordinator(
            uow_factory=lambda: uow,
            github_adapter=git_pr_adapter,
            ticket_adapter=ticket_adapter,
            worktree_manager=WorktreeManager(
                project_root=Path(binding.managed_repository_root),
                uow=uow,
                github_adapter=git_pr_adapter,
            ),
            agent_runner=runner,
            semantic_pr_agent=True,
            watchdog_mechanical_remediation=bool(
                getattr(request, "watchdog_mechanical_remediation", False)
            ),
        )
        result = await coordinator.execute_project_request(
            project_id,
            operator_ack=bool(getattr(request, "operator_ack", False)),
            operator_clarification=(
                getattr(request, "operator_clarification", None)
                or getattr(request, "operator_response", None)
            ),
            explore_recovery_authorization_id=getattr(
                request, "explore_recovery_authorization_id", None
            ),
            propose_recovery_authorization_id=getattr(
                request, "propose_recovery_authorization_id", None
            ),
            validating_recovery_authorization_id=getattr(
                request, "validating_recovery_authorization_id", None
            ),
            proposal_review_recovery_authorization_id=getattr(
                request, "proposal_review_recovery_authorization_id", None
            ),
            code_review_recovery_authorization_id=getattr(
                request, "code_review_recovery_authorization_id", None
            ),
            operator_action_id=(
                getattr(request, "operator_action_id", None)
                or (
                    getattr(request, "intent_key", None)
                    if (
                        getattr(request, "operator_ack", False)
                        or getattr(request, "operator_clarification", None)
                        or getattr(request, "operator_response", None)
                    )
                    else None
                )
            ),
            thinker_provider=runner.provider_for_role("thinker"),
            implementer_provider=runner.provider_for_role("implementer"),
            reviewer_provider=runner.provider_for_role("reviewer"),
            mcp_connection_id=getattr(request, "mcp_connection_id", None),
            target_run_id=target_run_id or getattr(request, "target_run_id", None),
        )
        session.commit()
        return result
    except Exception:
        session.rollback()
        raise
    finally:
        leases.close()
        session.close()
