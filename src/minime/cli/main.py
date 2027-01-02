"""Small operator CLI retained after F1 legacy retirement."""

from __future__ import annotations

import asyncio
import getpass
import json
import os
import subprocess
from pathlib import Path
from typing import Any
from uuid import uuid4

import typer
import uvicorn

from minime.config import discover_and_load_env_file, load_config
from minime.db.repository import PostgresPersistenceUnitOfWork
from minime.db.session import db_manager
from minime.domain.models import ProjectConfigurationInput, ProjectConfigurationPatch, utc_now
from minime.logging import configure_logging
from minime.services.budget_service import BudgetService
from minime.services.context_discovery_service import ContextDiscoveryService
from minime.services.greenfield_bootstrap import GreenfieldBootstrapCoordinator
from minime.services.project_catalog_service import ProjectCatalogService
from minime.services.project_connection_service import ProjectConnectionService
from minime.services.project_service import ProjectService
from minime.services.provider_health_service import ProviderHealthService
from minime.services.run_cancellation_service import RunCancellationError, RunCancellationService
from minime.services.status_service import StatusService

discover_and_load_env_file()

app = typer.Typer(
    name="minime",
    help="mini me — configuration and read-only diagnostics.",
    add_completion=False,
)
project_app = typer.Typer(help="Manage retained project configuration.")
project_catalog_app = typer.Typer(help="Read-only provider and agent capability catalogs.")
scheduler_app = typer.Typer(help="Retired in F1; F3 owns its replacement.")
queue_app = typer.Typer(help="Retired in F1; F3 owns its replacement.")
orchestrate_app = typer.Typer(help="Retired in F1; F3 owns its replacement.")
action_app = typer.Typer(help="Retired in F1; F3 owns its replacement.")
request_app = typer.Typer(help="F3 native OpenSpec request orchestration.")
providers_app = typer.Typer(help="Read-only provider diagnostics.")
budget_app = typer.Typer(help="Read-only budget diagnostics.")
app.add_typer(project_app, name="project")
project_app.add_typer(project_catalog_app, name="catalog")
app.add_typer(request_app, name="request")
app.add_typer(scheduler_app, name="scheduler")
app.add_typer(queue_app, name="queue")
app.add_typer(orchestrate_app, name="orchestrate")
app.add_typer(action_app, name="action")
app.add_typer(providers_app, name="providers")
app.add_typer(budget_app, name="budget")


@app.callback()
def main_callback(
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable verbose logging"),
    json_logs: bool = typer.Option(False, "--json-logs", help="Emit JSON logs"),
) -> None:
    """Configure only the retained local CLI process."""
    configure_logging(level=10 if verbose else 20, json_output=json_logs)


@app.command("status")
def status_cmd(json_output: bool = typer.Option(False, "--json")) -> None:
    """Show read-only database health and registered projects."""
    try:
        with db_manager.session() as session:
            data = StatusService(PostgresPersistenceUnitOfWork(session)).get_system_status()
    except Exception as exc:
        typer.echo(f"status unavailable: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    if json_output:
        typer.echo(json.dumps(data, indent=2, default=str))
        return
    typer.echo(f"Database: {data['database']['message']}")
    typer.echo(f"Registered projects: {data['projects_count']}")


@project_app.command("list")
def list_projects(json_output: bool = typer.Option(False, "--json")) -> None:
    """List retained project configuration."""
    try:
        with db_manager.session() as session:
            projects = ProjectService(PostgresPersistenceUnitOfWork(session)).list_projects()
    except Exception as exc:
        typer.echo(f"project listing unavailable: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    if json_output:
        typer.echo(
            json.dumps(
                [ProjectService.public_project_payload(project) for project in projects],
                indent=2,
                default=str,
            )
        )
        return
    for project in projects:
        typer.echo(f"{project.project_id} {project.repository} [{project.status.value}]")


@project_catalog_app.command("providers")
def list_project_provider_catalog() -> None:
    """Show provider metadata without project connections or credential values."""
    catalog = ProjectCatalogService().provider_catalog()
    typer.echo(json.dumps(catalog, indent=2))


@project_catalog_app.command("agents")
def list_project_agent_catalog(
    project_id: str | None = typer.Option(None, "--project-id"),
) -> None:
    """Discover local capabilities, optionally checking a bound project workspace."""
    try:
        project_root = None
        if project_id:
            with db_manager.session() as session:
                service = ProjectService(PostgresPersistenceUnitOfWork(session))
                if service.get_project(project_id) is None:
                    raise ValueError(f"Project '{project_id}' not found")
                project_root = service.verified_managed_workspace_root(project_id)
                if project_root is None:
                    raise ValueError("Project managed workspace identity is unavailable or invalid")
        catalog = asyncio.run(ProjectCatalogService().agent_catalog(project_root))
    except Exception as exc:
        typer.echo(f"agent catalog unavailable: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(json.dumps(catalog, indent=2))


@project_app.command("create")
def create_project(config_path: str = typer.Argument(..., exists=True, readable=True)) -> None:
    """Create a Brownfield project from a non-secret JSON configuration file."""
    try:
        with open(config_path, encoding="utf-8") as stream:
            raw = json.load(stream)
        if "github_app_credentials" in raw:
            raise ValueError(
                "Do not put GitHub App credentials in the configuration file; enter them only at the hidden prompt"
            )
        if any(
            isinstance(value, dict) and value.get("auth_mode") == "project_app"
            for value in raw.get("provider_connections", {}).values()
        ):
            raw["github_app_credentials"] = {
                "app_id": typer.prompt("GitHub App ID"),
                "installation_id": typer.prompt("GitHub installation ID"),
                "private_key": typer.prompt("GitHub App private key", hide_input=True),
            }
        configuration = ProjectConfigurationInput.model_validate(raw)
        asyncio.run(
            ProjectCatalogService().validate_project_profiles(
                configuration.agent_profiles
            )
        )
        with db_manager.session() as session:
            project = ProjectService(PostgresPersistenceUnitOfWork(session)).create_configured_project(
                configuration
            )
    except Exception as exc:
        typer.echo(f"project creation failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"created {project.project_id} [{project.onboarding_status.value}]")


@project_app.command("bootstrap")
def bootstrap_greenfield(
    config_path: str = typer.Argument(..., exists=True, readable=True),
    zip_path: str = typer.Argument(..., exists=True, readable=True),
) -> None:
    """Bootstrap a Greenfield project from a ZIP through its first PR."""
    try:
        with open(config_path, encoding="utf-8") as stream:
            raw = json.load(stream)
        if "github_app_credentials" in raw:
            raise ValueError("Do not put GitHub App credentials in the configuration file")
        configuration = ProjectConfigurationInput.model_validate(raw)
        if configuration.project_type.value != "GREENFIELD":
            raise ValueError("project_type must be GREENFIELD")
        asyncio.run(ProjectCatalogService().validate_project_profiles(configuration.agent_profiles))
        with open(zip_path, "rb") as stream:
            archive = stream.read()
        with db_manager.session() as session:
            result = GreenfieldBootstrapCoordinator(
                PostgresPersistenceUnitOfWork(session),
                trusted_managed_root=load_config().paths.repos_root,
            ).bootstrap(configuration, archive)
    except Exception as exc:
        typer.echo(f"project bootstrap failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(json.dumps(result, indent=2, default=str))


@project_app.command("show")
def show_project(project_id: str = typer.Argument(...), json_output: bool = typer.Option(False, "--json")) -> None:
    try:
        with db_manager.session() as session:
            project = ProjectService(PostgresPersistenceUnitOfWork(session)).get_project(project_id)
    except Exception as exc:
        typer.echo(f"project lookup unavailable: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    if project is None:
        typer.echo(f"project not found: {project_id}", err=True)
        raise typer.Exit(code=1)
    if json_output:
        typer.echo(json.dumps(ProjectService.public_project_payload(project), indent=2, default=str))
    else:
        typer.echo(
            f"{project.project_id} {project.repository} "
            f"[{project.status.value}/{project.onboarding_status.value}]"
        )


@project_app.command("context")
def show_project_context(project_id: str = typer.Argument(...)) -> None:
    """Read context from the project's verified managed repository binding."""
    try:
        with db_manager.session() as session:
            report = ContextDiscoveryService(
                PostgresPersistenceUnitOfWork(session)
            ).discover_context_pure(project_id)
    except Exception as exc:
        typer.echo(f"project context unavailable: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(report.model_dump_json(indent=2))


@project_app.command("onboarding-status")
def onboarding_status(project_id: str = typer.Argument(...)) -> None:
    """Show sanitized, read-only project onboarding progress."""
    try:
        with db_manager.session() as session:
            service = ProjectService(PostgresPersistenceUnitOfWork(session))
            project = service.get_project(project_id)
            if project is None:
                raise ValueError("project not found")
            state = service.public_onboarding_state(project)
    except Exception as exc:
        typer.echo(f"project onboarding status unavailable: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(json.dumps(state, indent=2, default=str))


@project_app.command("add-context")
def add_project_context(
    project_id: str = typer.Argument(...),
    zip_path: str = typer.Argument(..., exists=True, readable=True),
) -> None:
    """Publish incremental project context on a separate PR."""
    try:
        with open(zip_path, "rb") as stream:
            archive = stream.read()
        with db_manager.session() as session:
            result = GreenfieldBootstrapCoordinator(
                PostgresPersistenceUnitOfWork(session),
                trusted_managed_root=load_config().paths.repos_root,
            ).add_context(project_id, archive)
    except Exception as exc:
        typer.echo(f"project context update failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(json.dumps(result, indent=2, default=str))


@project_app.command("observe-context-merge")
def observe_context_merge(project_id: str = typer.Argument(...)) -> None:
    """Read the incremental context PR and advance approved context only on exact merge proof."""
    try:
        with db_manager.session() as session:
            result = ProjectService(
                PostgresPersistenceUnitOfWork(session)
            ).observe_context_merge(project_id)
    except Exception as exc:
        typer.echo(f"context merge observation unavailable: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(json.dumps(result, indent=2, default=str))
    if result.get("observed") is False:
        raise typer.Exit(code=2)


@project_app.command("observe-bootstrap-merge")
def observe_bootstrap_merge(project_id: str = typer.Argument(...)) -> None:
    """Read the recorded Greenfield PR and update status only on exact merge proof."""
    try:
        with db_manager.session() as session:
            result = ProjectService(
                PostgresPersistenceUnitOfWork(session)
            ).observe_bootstrap_merge(project_id)
    except Exception as exc:
        typer.echo(f"bootstrap merge observation unavailable: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(json.dumps(result, indent=2, default=str))
    if result.get("observed") is False:
        raise typer.Exit(code=2)


@project_app.command("update")
def update_project(
    project_id: str = typer.Argument(...),
    config_path: str = typer.Argument(..., exists=True, readable=True),
) -> None:
    """Update mutable project settings from a non-secret JSON patch."""
    try:
        with open(config_path, encoding="utf-8") as stream:
            raw = json.load(stream)
        if "github_app_credentials" in raw:
            raise ValueError(
                "Do not put GitHub App credentials in the configuration file; enter them only at the hidden prompt"
            )
        if any(
            isinstance(value, dict) and value.get("auth_mode") == "project_app"
            for value in raw.get("provider_connections", {}).values()
        ):
            raw["github_app_credentials"] = {
                "app_id": typer.prompt("GitHub App ID"),
                "installation_id": typer.prompt("GitHub installation ID"),
                "private_key": typer.prompt("GitHub App private key", hide_input=True),
            }
        patch = ProjectConfigurationPatch.model_validate(raw)
        with db_manager.session() as session:
            service = ProjectService(PostgresPersistenceUnitOfWork(session))
            if patch.agent_profiles is not None:
                binding = service.uow.project_managed_repository_bindings.get_by_project_id(
                    project_id
                )
                workspace_root = service.verified_managed_workspace_root(project_id)
                if binding is not None and workspace_root is None:
                    raise ValueError(
                        "Project agent profiles cannot be changed while its managed workspace identity is invalid"
                    )
                asyncio.run(
                    ProjectCatalogService().validate_project_profiles(
                        patch.agent_profiles, project_root=workspace_root
                    )
                )
            project = service.update_configuration(project_id, patch)
    except Exception as exc:
        typer.echo(f"project update failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"updated {project.project_id} [{project.onboarding_status.value}]")


def _set_project_lifecycle(project_id: str, active: bool) -> None:
    try:
        with db_manager.session() as session:
            project = ProjectService(PostgresPersistenceUnitOfWork(session)).set_lifecycle(
                project_id, active=active
            )
    except Exception as exc:
        typer.echo(f"project lifecycle update failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"{project.project_id} [{project.status.value}]")


@project_app.command("pause")
def pause_project(project_id: str = typer.Argument(...)) -> None:
    _set_project_lifecycle(project_id, active=False)


@project_app.command("activate")
def activate_project(project_id: str = typer.Argument(...)) -> None:
    _set_project_lifecycle(project_id, active=True)


@project_app.command("verify-connections")
def verify_project_connections(project_id: str = typer.Argument(...)) -> None:
    """Read-only verify configured GitHub identities and App grants."""
    try:
        with db_manager.session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            project = uow.projects.get_by_id(project_id)
            if project is None:
                raise ValueError("project not found")
            connections = ProjectConnectionService().verify(project)
    except Exception as exc:
        typer.echo(f"connection verification unavailable: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(json.dumps({"project_id": project_id, "connections": connections}, indent=2))
    if any(not result["verified"] for result in connections.values()):
        raise typer.Exit(code=2)


@app.command("serve")
def serve(host: str = "127.0.0.1", port: int = 8000) -> None:
    """Run the retained FastAPI daemon; it never starts the scheduler."""
    uvicorn.run("minime.api.app:app", host=host, port=port)


@providers_app.command("health")
def providers_health_cmd(json_output: bool = typer.Option(False, "--json")) -> None:
    """Inspect persisted provider health without probing or dispatching."""
    try:
        with db_manager.session() as session:
            health = ProviderHealthService(
                PostgresPersistenceUnitOfWork(session)
            ).list_all_health_with_capacity()
    except Exception as exc:
        typer.echo(f"provider diagnostics unavailable: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    if json_output:
        typer.echo(
            json.dumps(
                [
                    {"health": entry.model_dump(), "capacity": capacity.model_dump() if capacity else None}
                    for entry, capacity in health
                ],
                indent=2,
                default=str,
            )
        )
        return
    for entry, capacity in health:
        typer.echo(f"{entry.provider}: {entry.status.value}")
        if capacity and capacity.capacity_reset_at:
            typer.echo(f"  Expected Reset: {capacity.capacity_reset_at.isoformat()}")
        if capacity and capacity.retry_after_seconds is not None:
            typer.echo(f"  Retry After: {capacity.retry_after_seconds}s")


@budget_app.command("status")
def budget_status_cmd(project_id: str | None = typer.Option(None, "--project-id")) -> None:
    """Inspect retained provider usage evidence without reserving or spending."""
    try:
        with db_manager.session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            projects = uow.projects.list_all()
            resolved_project_id = project_id or (projects[0].project_id if projects else "")
            ledger = uow.budget_ledger.list_by_project(resolved_project_id) if resolved_project_id else []
            reservations = uow.budget_reservations.list_by_project(resolved_project_id) if resolved_project_id else []
            usage = BudgetService(uow).get_token_usage_breakdown(resolved_project_id) if resolved_project_id else {}
    except Exception as exc:
        typer.echo(f"budget diagnostics unavailable: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(json.dumps({"project_id": resolved_project_id, "usage_records": [row.model_dump() for row in ledger], "reservations": [row.model_dump() for row in reservations], "token_usage_by_model": usage}, default=str))


@request_app.command("run")
def request_run_cmd(
    project_id: str = typer.Argument(..., help="Target project ID"),
    operator_ack: bool = typer.Option(False, "--ack", help="Acknowledge high complexity changes"),
    operator_response: str | None = typer.Option(
        None, "--response", help="Respond to the current human gate of the active Run"
    ),
    explore_recovery_authorization_id: str | None = typer.Option(
        None,
        "--explore-recovery-authorization-id",
        help="Authenticated one-use OperatorActionRecord reference for Explore recovery",
    ),
    propose_recovery_authorization_id: str | None = typer.Option(
        None,
        "--propose-recovery-authorization-id",
        help="Authenticated one-use OperatorActionRecord reference for Propose recovery",
    ),
    json_output: bool = typer.Option(False, "--json", help="Emit output as JSON"),
) -> None:
    """Run or resume the next eligible OpenSpec request for a project."""
    from minime.adapters.github import GitHubAdapter
    from minime.api.app import (
        ProjectRequestRunPayload,
        complete_gate_response,
        prepare_gate_response,
    )
    from minime.services.agent_runner import CliAgentRunner
    from minime.services.capacity_lifecycle_service import CapacityLifecycleService
    from minime.services.agent_confinement import process_identity as local_process_identity
    from minime.services.durable_sequential_dispatch import DurableSequentialDispatcher
    from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator
    from minime.services.worktree_manager import WorktreeManager

    try:
        with db_manager.session() as session:
            def uow_factory() -> PostgresPersistenceUnitOfWork:
                return PostgresPersistenceUnitOfWork(session)
            uow = uow_factory()
            proj = uow.projects.get_by_id(project_id)
            if not proj:
                typer.echo(f"Project '{project_id}' not found.", err=True)
                raise typer.Exit(code=1)
            request_body = ProjectRequestRunPayload(
                operator_ack=operator_ack,
                operator_response=operator_response,
            )
            accepted_action = None
            if operator_response or operator_ack:
                _, accepted_action, early_result = prepare_gate_response(
                    uow, project_id, request_body, require_active_gate=True
                )
                if early_result is not None:
                    if json_output:
                        typer.echo(json.dumps(early_result, indent=2))
                    else:
                        typer.echo(str(early_result.get("message") or early_result.get("status")))
                    return

            binding = None
            if hasattr(uow, "project_managed_repository_bindings"):
                binding = uow.project_managed_repository_bindings.get_by_project_id(project_id)
            if binding is None or not binding.managed_repository_root:
                typer.echo("Verified managed repository binding is required.", err=True)
                raise typer.Exit(code=1)
            repo_root = Path(binding.managed_repository_root)

            wt_manager = WorktreeManager(project_root=repo_root, uow=uow)
            github = GitHubAdapter()
            try:
                agent_runner = CliAgentRunner.for_project_profiles(
                    proj.agent_profiles,
                    capacity_service=CapacityLifecycleService(uow),
                    provider_model_repository=getattr(uow, "provider_model_registry", None),
                )
            except (ValueError, OSError) as exc:
                typer.echo(f"Verified F2 agent profiles unavailable: {exc}", err=True)
                raise typer.Exit(code=1) from exc

            dispatch_lease = None
            active_runs = uow.orchestration_runs.list_runs(project_id=project_id, is_active=True)
            if active_runs:
                active_run = active_runs[0]
                decision = DurableSequentialDispatcher(session).take(
                    project_id=project_id, run_id=active_run.run_id,
                    stage=active_run.current_stage.value,
                    generation=getattr(active_run, "current_generation", None) or 1,
                    candidate_sha=getattr(active_run, "current_candidate_sha", None),
                    owner_instance_id=f"cli-request:{project_id}",
                    process_identity=local_process_identity(),
                )
                uow.commit()
                if decision.status != "DISPATCH":
                    payload = {
                        "status": "WAITING",
                        "run_id": active_run.run_id,
                        "current_stage": active_run.current_stage.value,
                        "message": decision.reason,
                    }
                    if json_output:
                        typer.echo(json.dumps(payload, indent=2))
                    else:
                        typer.echo(f"Status: {payload['status']}")
                        typer.echo(f"Stage: {payload['current_stage']}")
                        typer.echo(f"Message: {payload['message']}")
                    return
                dispatch_lease = decision.lease

            coordinator = NativeOrchestrationCoordinator(
                uow_factory=uow_factory,
                github_adapter=github,
                worktree_manager=wt_manager,
                agent_runner=agent_runner,
                semantic_pr_agent=True,
                dispatch_lease=dispatch_lease,
            )
            result = asyncio.run(
                coordinator.execute_project_request(
                    project_id=project_id,
                    operator_ack=operator_ack,
                    operator_clarification=request_body.operator_clarification,
                    explore_recovery_authorization_id=explore_recovery_authorization_id,
                    propose_recovery_authorization_id=propose_recovery_authorization_id,
                    operator_action_id=(
                        accepted_action.action_request_id if accepted_action is not None else None
                    ),
                    target_run_id=request_body.target_run_id,
                    thinker_provider=agent_runner.provider_for_role("thinker"),
                    implementer_provider=agent_runner.provider_for_role("implementer"),
                    reviewer_provider=agent_runner.provider_for_role("reviewer"),
                )
            )
            if accepted_action is not None:
                complete_gate_response(uow, accepted_action.action_request_id, result)
                uow.commit()

            payload = {
                "status": result.status,
                "run_id": result.run_id,
                "current_stage": result.current_stage.value if result.current_stage else None,
                "message": result.message,
                "pr1_url": result.pr1_url,
                "pr2_url": result.pr2_url,
                "human_payload": result.human_payload,
            }
            if json_output:
                typer.echo(json.dumps(payload, indent=2))
            else:
                typer.echo(f"Status: {result.status}")
                typer.echo(f"Stage: {result.current_stage}")
                typer.echo(f"Message: {result.message}")
    except Exception as exc:
        typer.echo(f"request run error: {getattr(exc, 'detail', None) or exc}", err=True)
        raise typer.Exit(code=1) from exc


@request_app.command("list")
def request_list_cmd(
    project_id: str = typer.Argument(..., help="Target project ID"),
    json_output: bool = typer.Option(False, "--json", help="Emit output as JSON"),
) -> None:
    """List open and eligible remote requests for a project."""
    from minime.adapters.github import GitHubAdapter
    from minime.services.remote_request_intake import RemoteRequestIntakeService

    try:
        with db_manager.session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            proj = uow.projects.get_by_id(project_id)
            if not proj:
                typer.echo(f"Project '{project_id}' not found.", err=True)
                raise typer.Exit(code=1)

            intake = RemoteRequestIntakeService(github_adapter=GitHubAdapter(), uow=uow)
            eligible = intake.get_eligible_requests(proj.repository)

            if json_output:
                typer.echo(json.dumps(eligible, indent=2, default=str))
            else:
                typer.echo(f"Eligible requests for '{project_id}' ({len(eligible)} total):")
                for item in eligible:
                    typer.echo(f"  #{item.get('number')}: {item.get('title')}")
    except Exception as exc:
        typer.echo(f"request list error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@request_app.command("ack")
def request_ack_cmd(
    project_id: str = typer.Argument(..., help="Target project ID"),
    json_output: bool = typer.Option(False, "--json", help="Emit output as JSON"),
) -> None:
    """Acknowledge («Estoy enterado») high-complexity PR merge and continue."""
    return request_run_cmd(
        project_id=project_id,
        operator_ack=True,
        operator_response=None,
        json_output=json_output,
    )


@request_app.command("complete")
def request_complete_cmd(
    project_id: str = typer.Argument(..., help="Target project ID"),
    reason: str = typer.Option(
        "Physical validation accepted by operator",
        "--reason",
        help="Closure reason recorded on the run",
    ),
    json_output: bool = typer.Option(False, "--json", help="Emit output as JSON"),
) -> None:
    """Close the active run as COMPLETED (accept pending physical validation).

    Operator-only escape hatch for runs blocked on NOT_VERIFIED physical
    validation that has now been performed on real devices. Marks the run's
    stage and outcome COMPLETED and deactivates it through the run repository
    (not raw SQL), so the scheduler stops re-dispatching it.
    """
    from minime.domain.enums import OrchestrationStage, OrchestrationStopOutcome

    with db_manager.session() as session:
        uow = PostgresPersistenceUnitOfWork(session)
        active = uow.orchestration_runs.list_runs(project_id=project_id, is_active=True)
        if not active:
            typer.echo(f"No active run for project '{project_id}'.", err=True)
            raise typer.Exit(code=1)
        run = active[0]
        details = dict(run.stop_details or {})
        prior_stage = run.current_stage
        gate_id = f"physical-validation:{run.run_id}"
        resolved_gates = list(details.get("resolved_human_gates") or [])
        if not any(isinstance(gate, dict) and gate.get("gate_id") == gate_id for gate in resolved_gates):
            resolved_gates.append({
                "gate_id": gate_id,
                "gate": "physical_validation",
                "type": "governance",
                "stage": prior_stage.value if hasattr(prior_stage, "value") else str(prior_stage),
                "response": reason,
                "resolved_at": utc_now().isoformat(),
            })
        details["resolved_human_gates"] = resolved_gates
        details["physical_validation_accepted"] = True
        run.current_stage = OrchestrationStage.COMPLETED
        run.resumable_stage = OrchestrationStage.COMPLETED
        run.stop_outcome = OrchestrationStopOutcome.COMPLETED
        run.updated_at = utc_now()
        run.human_gate = None
        run.is_active = False
        run.stop_details = details
        uow.orchestration_runs.save(run)
        from minime.domain.models import OrchestrationStageEvent
        if not uow.orchestration_stage_events.get_by_transition_key(f"run-completed:{run.run_id}"):
            uow.orchestration_stage_events.save(OrchestrationStageEvent(
                run_id=run.run_id,
                from_stage=prior_stage,
                to_stage=OrchestrationStage.COMPLETED,
                event_type="RUN_COMPLETED",
                transition_key=f"run-completed:{run.run_id}",
                actor="operator",
                evidence_references={"completed_at": run.updated_at.isoformat(), "reason": reason, "gate_id": gate_id, "governance_authorization": True},
            ))
        uow.commit()
        if json_output:
            typer.echo(json.dumps({
                "status": "COMPLETED",
                "run_id": run.run_id,
                "change_name": run.change_name,
            }))
        else:
            typer.echo(f"Run {run.run_id} ({run.change_name}) closed as COMPLETED.")


@request_app.command("cancel")
def request_cancel_cmd(
    project_id: str = typer.Argument(..., help="Target project ID"),
    run_id: str = typer.Option(..., "--run-id", help="Exact active Run ID to cancel"),
    reason: str = typer.Option(..., "--reason", help="Why the operator is cancelling this Run"),
    idempotency_key: str | None = typer.Option(
        None, "--idempotency-key", help="Stable key to safely repeat the same cancellation"
    ),
    json_output: bool = typer.Option(False, "--json", help="Emit output as JSON"),
) -> None:
    """Cancel a settled human-gated Run without changing request-complete semantics."""
    try:
        with db_manager.session() as session:
            result = asyncio.run(
                RunCancellationService(PostgresPersistenceUnitOfWork(session)).cancel(
                    project_id=project_id,
                    run_id=run_id,
                    reason=reason,
                    actor_identity=getpass.getuser(),
                    source_interface="cli",
                    idempotency_key=idempotency_key or str(uuid4()),
                )
            )
    except RunCancellationError as exc:
        typer.echo(f"Run cancellation rejected: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    except Exception as exc:
        typer.echo(f"Run cancellation failed: {type(exc).__name__}", err=True)
        raise typer.Exit(code=1) from exc

    if json_output:
        typer.echo(json.dumps(result, indent=2))
    else:
        typer.echo(f"Run {run_id} cancelled. Workspace cleanup: {result['workspace_cleanup']}.")


@request_app.command("reconcile-orphan")
def request_reconcile_orphan_cmd(
    project_id: str = typer.Argument(..., help="Target project ID"),
    run_id: str = typer.Option(..., "--run-id", help="Exact active Run ID to reconcile"),
    reason: str = typer.Option(..., "--reason", help="Why the operator is reconciling this Run"),
    idempotency_key: str | None = typer.Option(
        None, "--idempotency-key", help="Stable key to safely repeat the same reconciliation"
    ),
    json_output: bool = typer.Option(False, "--json", help="Emit output as JSON"),
) -> None:
    """Reconcile an orphaned stage invocation (dead process, expired claim, stale job) so cancellation can proceed."""
    try:
        with db_manager.session() as session:
            result = RunCancellationService(
                PostgresPersistenceUnitOfWork(session)
            ).reconcile_orphaned_stage_invocation(
                project_id=project_id,
                run_id=run_id,
                reason=reason,
                actor_identity=getpass.getuser(),
                source_interface="cli",
                idempotency_key=idempotency_key or str(uuid4()),
            )
    except RunCancellationError as exc:
        typer.echo(f"Orphan reconciliation rejected: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    except Exception as exc:
        typer.echo(f"Orphan reconciliation failed: {type(exc).__name__}", err=True)
        raise typer.Exit(code=1) from exc

    if json_output:
        typer.echo(json.dumps(result, indent=2))
    else:
        typer.echo(
            f"Run {run_id} reconciled: abandoned={len(result['abandoned_attempts'])}, "
            f"released_claims={len(result['released_claims'])}, unbound_job={result['unbound_job_id']}."
        )


def _resolve_watchdog_worktree_path(uow: Any, active_run: Any) -> str | None:
    """Resolve an existing worktree or managed repo path for F3 and legacy runs."""
    owner_repo = getattr(uow, "orchestration_worktree_ownerships", None)
    if owner_repo is not None:
        if getattr(active_run, "active_job_id", None):
            owner = owner_repo.get_by_job_id(active_run.active_job_id)
            if owner and owner.canonical_worktree_path and Path(owner.canonical_worktree_path).is_dir():
                return str(owner.canonical_worktree_path)
        list_by_project = getattr(owner_repo, "list_by_project", None)
        if callable(list_by_project):
            for owner in list_by_project(active_run.project_id):
                if (
                    getattr(owner, "run_id", None) == active_run.run_id
                    and getattr(owner, "canonical_worktree_path", None)
                    and Path(owner.canonical_worktree_path).is_dir()
                ):
                    return str(owner.canonical_worktree_path)
    bindings_repo = getattr(uow, "project_managed_repository_bindings", None)
    if bindings_repo is not None and callable(getattr(bindings_repo, "get_by_project_id", None)):
        binding = bindings_repo.get_by_project_id(active_run.project_id)
        root = getattr(binding, "managed_repository_root", None) if binding else None
        if root and Path(root).is_dir():
            return str(root)
    return None


def _pause_run_for_structural_improvement(
    uow: Any,
    active_run: Any,
    observation: dict[str, Any],
    structured: dict[str, Any],
) -> None:
    """Stop retrying a non-runtime blocker, record RCA in Mejora Continua, and notify operator."""
    from uuid import uuid4
    from minime.domain.enums import HumanGate, OrchestrationStopOutcome

    notice = str(structured.get("human_notice") or "").strip() or (
        "El Watchdog determinó que este bloqueo no puede resolverse en runtime y requiere un ajuste "
        "a otro nivel (código, skill o infraestructura). El diagnóstico y la solución óptima quedaron "
        "registrados en Mejora Continua."
    )
    details = dict(active_run.stop_details or {})
    details["structural_improvement_recorded"] = {
        "diagnosis_id": observation.get("id"),
        "classification": "structural_improvement_required",
        "what_is_happening": structured.get("what_is_happening"),
        "why_it_is_happening": structured.get("why_it_is_happening"),
        "optimal_solution": structured.get("optimal_solution"),
        "recorded_at": utc_now().isoformat(),
    }
    stage_val = getattr(active_run.current_stage, "value", active_run.current_stage)
    details["human_payload"] = {
        "gate_id": str(uuid4()),
        "gate": "structural_improvement_required",
        "stage": stage_val,
        "run_id": active_run.run_id,
        "question": notice,
        "question_es": notice,
        "description": observation.get("improvement_suggestion") or notice,
        "options": [],
        "options_es": [],
    }
    active_run.stop_details = details
    active_run.human_gate = HumanGate.NEEDS_HUMAN
    active_run.stop_outcome = OrchestrationStopOutcome.NEEDS_HUMAN
    active_run.stop_reason = notice
    uow.orchestration_runs.save(active_run)


def _record_scheduler_preflight_error(
    uow_factory: Any, project_id: str | None, exc: BaseException
) -> None:
    """Persist redacted scheduler preflight error on the active Run without repeating identical ticks."""
    if not project_id:
        return
    try:
        from minime.domain.models import utc_now
        from minime.services.watchdog_service import redact_secrets

        message = redact_secrets(str(exc) or type(exc).__name__).strip()[:500]
        with uow_factory() as err_uow:
            run = err_uow.orchestration_runs.get_active_for_project(project_id)
            if run is None:
                return
            stage_val = getattr(run.current_stage, "value", str(run.current_stage))
            details = dict(run.stop_details or {})
            existing = details.get("last_preflight_error")
            if (
                isinstance(existing, dict)
                and existing.get("message") == message
                and existing.get("stage") == stage_val
            ):
                return
            details["last_preflight_error"] = {
                "message": message,
                "error_type": type(exc).__name__,
                "stage": stage_val,
                "observed_at": utc_now().isoformat(),
            }
            run.stop_details = details
            err_uow.orchestration_runs.save(run)
            err_uow.commit()
    except Exception:
        pass


def _clear_scheduler_preflight_error(uow_factory: Any, project_id: str | None) -> None:
    """Clear any prior preflight error once a scheduler cycle succeeds for the active Run."""
    if not project_id:
        return
    try:
        with uow_factory() as clear_uow:
            run = clear_uow.orchestration_runs.get_active_for_project(project_id)
            if run is None or not isinstance(run.stop_details, dict):
                return
            if "last_preflight_error" not in run.stop_details:
                return
            details = dict(run.stop_details)
            details.pop("last_preflight_error", None)
            run.stop_details = details
            clear_uow.orchestration_runs.save(run)
            clear_uow.commit()
    except Exception:
        pass


def _is_project_paused(p: Any) -> bool:
    """Return True when a project is paused by status or execution policy."""
    if not getattr(p, "is_active", True) or getattr(p, "status", "ACTIVE") == "PAUSED":
        return True
    policy = getattr(p, "execution_policy", None)
    if not policy:
        return False
    if isinstance(policy, dict):
        return bool(policy.get("global_pause") or policy.get("effective_pause"))
    return bool(
        getattr(policy, "global_pause", False)
        or getattr(policy, "effective_pause", False)
    )


def _select_active_scheduler_projects(projects: list[Any], runs_repo: Any) -> list[Any]:
    """Select active work and idle projects that may be admitted concurrently."""
    from minime.services.project_rotation_selector import ProjectRotationSelector

    eligible_projects = ProjectRotationSelector.parallel_authorized_projects(
        [p for p in projects if not _is_project_paused(p)]
    )
    active_run_projects = [
        p
        for p in eligible_projects
        if runs_repo.list_runs(project_id=p.project_id, is_active=True)
    ]
    if active_run_projects:
        active_ids = {p.project_id for p in active_run_projects}
        idle_projects = [p for p in eligible_projects if p.project_id not in active_ids]
        # Start idle projects before entering a potentially long active Run.
        # Their admission is then independent of the active project's executor.
        return idle_projects + active_run_projects
    return eligible_projects


def _should_redispatch_returned_stage(active_run: Any) -> bool:
    """Return True when a worker-returned stage has durable pending work for the next dispatch."""
    if active_run is None or getattr(active_run, "human_gate", None) is not None:
        return False
    details = getattr(active_run, "stop_details", None) or {}
    stage = getattr(active_run, "current_stage", None)
    stage_val = getattr(stage, "value", stage)
    if stage_val == "RUNNING_TESTS":
        return bool(details.get("test_evidence"))
    if stage_val == "IMPLEMENTING":
        return bool(details.get("pending_corrections"))
    if stage_val == "PROPOSING":
        review = details.get("proposal_review")
        return isinstance(review, dict) and review.get("status") == "changes_required"
    return False


def _find_accepted_recovery_action(run_actions: list[Any]) -> Any | None:
    """Return the first ACCEPTED RETRY action targeting a scheduler-recoverable stage."""
    from minime.domain.enums import OperatorActionStatus, OperatorActionType

    recoverable_stages = {
        "explore",
        "propose",
        "validating",
        "proposal_review",
        "running_tests",
        "verifying",
        "code_review",
    }
    return next(
        (
            action
            for action in run_actions
            if action.action_type == OperatorActionType.RETRY
            and getattr(action.status, "value", action.status)
            == OperatorActionStatus.ACCEPTED.value
            and str((getattr(action, "parameters_json", None) or {}).get("stage") or "")
            .strip()
            .lower()
            .replace("proposing", "propose")
            .replace("exploring", "explore")
            in recoverable_stages
        ),
        None,
    )


@scheduler_app.command("run")
def scheduler_run_cmd(
    poll_interval: int = typer.Option(30, "--interval", "-i", help="Poll interval in seconds"),
    max_iterations: int | None = typer.Option(None, "--max-iterations", help="Exit after N iterations"),
) -> None:
    """Run autonomous background runner for active project."""
    import hashlib
    import json
    import atexit
    import signal
    from contextlib import ExitStack
    from threading import Event
    from concurrent.futures import Future, ThreadPoolExecutor

    from minime.services.github_adapter_registry import GitHubAdapterRegistry
    from minime.domain.enums import OperatorActionStatus, OperatorActionType, OrchestrationStage
    from minime.services.agent_runner import CliAgentRunner
    from minime.services.capacity_lifecycle_service import CapacityLifecycleService
    from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator
    from minime.services.scheduler_wakeup import SchedulerWakeupBridge
    from minime.services.watchdog_service import (
        WatchdogObservationService,
        fetch_pr1_state_for_watchdog,
        is_post_pr1_e2e_ready_to_advance,
        is_pr_ci_failing,
        is_pr_ready_for_merge_attempt,
    )
    from minime.services.worktree_manager import WorktreeManager
    from minime.services.durable_sequential_dispatch import DurableSequentialDispatcher
    from minime.services.agent_confinement import process_identity as local_process_identity

    iterations = 0
    shutdown_requested = Event()
    database_url = db_manager.engine.url.set(drivername="postgresql").render_as_string(
        hide_password=False
    )
    wakeup = SchedulerWakeupBridge(database_url)
    github_adapter_registry = GitHubAdapterRegistry()
    github_adapter_registry.start()
    prior_signal_handlers: dict[int, Any] = {}
    runtime_closed = False
    background_project_futures: dict[str, Future[Any]] = {}
    background_executor = ThreadPoolExecutor(
        max_workers=max(2, int(os.environ.get("MINIME_SCHEDULER_PROJECT_WORKERS", "4"))),
        thread_name_prefix="minime-project-worker",
    )

    def request_shutdown(_signum: int, _frame: Any) -> None:
        shutdown_requested.set()
        wakeup.wake()

    def close_scheduler_runtime() -> None:
        nonlocal runtime_closed
        if runtime_closed:
            return
        runtime_closed = True
        try:
            wakeup.stop()
        finally:
            try:
                background_executor.shutdown(wait=True, cancel_futures=False)
            finally:
                try:
                    github_adapter_registry.close_all()
                finally:
                    for signum, handler in prior_signal_handlers.items():
                        signal.signal(signum, handler)

    def submit_project_worker(
        project_id: str,
        *,
        target_run_id: str | None = None,
        dispatch_lease: Any | None = None,
        idempotency_key: str | None = None,
        operator_clarification: str | None = None,
        explore_recovery_authorization_id: str | None = None,
        propose_recovery_authorization_id: str | None = None,
        validating_recovery_authorization_id: str | None = None,
        proposal_review_recovery_authorization_id: str | None = None,
        code_review_recovery_authorization_id: str | None = None,
        intent_key: str | None = None,
    ) -> Future[Any]:
        def run_project() -> None:
            from minime.api.app import (
                ProjectRequestRunPayload,
                _execute_request_in_fresh_session,
            )

            asyncio.run(
                _execute_request_in_fresh_session(
                    project_id,
                    ProjectRequestRunPayload(
                        target_run_id=target_run_id,
                        idempotency_key=idempotency_key,
                        operator_clarification=operator_clarification,
                        explore_recovery_authorization_id=explore_recovery_authorization_id,
                        propose_recovery_authorization_id=propose_recovery_authorization_id,
                        validating_recovery_authorization_id=validating_recovery_authorization_id,
                        proposal_review_recovery_authorization_id=proposal_review_recovery_authorization_id,
                        code_review_recovery_authorization_id=code_review_recovery_authorization_id,
                    ),
                    intent_key=intent_key,
                    target_run_id=target_run_id,
                    dispatch_lease=dispatch_lease,
                )
            )

        return background_executor.submit(run_project)

    for signum in (signal.SIGTERM, signal.SIGINT):
        prior_signal_handlers[signum] = signal.signal(signum, request_shutdown)
    atexit.register(close_scheduler_runtime)
    try:
        wakeup.start()
    except BaseException:
        close_scheduler_runtime()
        atexit.unregister(close_scheduler_runtime)
        raise
    typer.echo(f"Autonomous SDLC scheduler started (poll_interval={poll_interval}s).")
    scheduler_owner = f"cli-scheduler:{os.getpid()}"

    while True:
        if shutdown_requested.is_set():
            close_scheduler_runtime()
            atexit.unregister(close_scheduler_runtime)
            break
        if max_iterations is not None and iterations >= max_iterations:
            close_scheduler_runtime()
            atexit.unregister(close_scheduler_runtime)
            break
        iterations += 1

        for project_id, future in list(background_project_futures.items()):
            if not future.done():
                continue
            background_project_futures.pop(project_id, None)
            try:
                future.result()
            except Exception as exc:
                typer.echo(f"[{project_id}] Background project execution failed: {exc}", err=True)

        active_work_progress = False
        try:
            with db_manager.session() as session:
                def uow_factory() -> PostgresPersistenceUnitOfWork:
                    return PostgresPersistenceUnitOfWork(session)

                uow = uow_factory()
                recovered = DurableSequentialDispatcher(session).reconcile_pending(
                    owner_instance_id=scheduler_owner,
                    excluded_projects=set(background_project_futures),
                )
                session.commit()
                recovered_leases = {
                    observation.run_id: observation.lease
                    for observation in recovered
                    if observation.status == "DISPATCH" and observation.lease is not None
                }
                projects = uow.projects.list_all()
                active_projects = _select_active_scheduler_projects(projects, uow.orchestration_runs)

                if not active_projects:
                    wakeup.wait(poll_interval)
                    continue

                for proj in active_projects:
                    project_id = proj.project_id
                    binding = None
                    if hasattr(uow, "project_managed_repository_bindings"):
                        binding = uow.project_managed_repository_bindings.get_by_project_id(project_id)
                    if not binding or not getattr(binding, "managed_repository_root", None):
                        continue

                    # Check if there is an active run
                    active_runs = uow.orchestration_runs.list_runs(project_id=project_id, is_active=True)
                    if project_id in background_project_futures:
                        continue
                    if not active_runs:
                        if getattr(proj, "agent_profiles", None):
                            try:
                                CliAgentRunner.for_project_profiles(
                                    proj.agent_profiles,
                                    capacity_service=CapacityLifecycleService(uow),
                                    provider_model_repository=getattr(uow, "provider_model_registry", None),
                                )
                            except Exception as err:
                                typer.echo(f"[{project_id}] Agent profiles error: {err}")
                                continue
                        background_project_futures[project_id] = submit_project_worker(project_id)
                        active_work_progress = True
                        typer.echo(f"[{project_id}] Dispatched independent project worker.")
                        continue
                    watchdog_settings = None
                    watchdog_observation = None
                    pr_state = None
                    accepted_gate_action = None
                    accepted_recovery_action = None
                    if active_runs:
                        active_run = active_runs[0]
                        dispatch_lease = recovered_leases.get(active_run.run_id)
                        recovered_dispatch_lease = dispatch_lease is not None
                        watchdog_repo = getattr(uow, "watchdog", None)
                        stage_events_repo = getattr(uow, "orchestration_stage_events", None)
                        if watchdog_repo is not None and stage_events_repo is not None:
                            settings = watchdog_repo.get_settings()
                            watchdog_settings = settings
                            stage_events = stage_events_repo.list_by_run(active_run.run_id)
                            job_logs = (
                                uow.job_logs.list_by_job(active_run.active_job_id, limit=500)
                                if active_run.active_job_id and getattr(uow, "job_logs", None)
                                else []
                            )
                            watchdog_service = WatchdogObservationService()
                            pr_state = fetch_pr1_state_for_watchdog(uow, active_run, github_adapter_registry)
                            observation = watchdog_service.observe(
                                active_run,
                                stage_events,
                                job_logs=job_logs,
                                threshold_minutes=settings["inactivity_threshold_minutes"],
                                pr_state=pr_state,
                            )
                            gate_payload = (active_run.stop_details or {}).get("human_payload")
                            gate_observation = (
                                watchdog_service.observe_human_gate(active_run, gate_payload)
                                if observation is None and isinstance(gate_payload, dict)
                                else None
                            )
                            if gate_observation is not None:
                                observation = gate_observation
                            partial_gate_opened = False
                            if observation is not None:
                                worktree_for_partial_recovery = _resolve_watchdog_worktree_path(
                                    uow, active_run
                                )
                                partial_gate_opened = (
                                    watchdog_service.prepare_partial_implementation_gate(
                                        uow,
                                        active_run,
                                        observation,
                                        worktree_path=worktree_for_partial_recovery,
                                    )
                                    is not None
                                )
                                if partial_gate_opened:
                                    watchdog_repo.save_diagnosis(observation)
                                    uow.commit()
                            watchdog_observation = observation
                            if observation and observation.get("trigger") == "proposal_feasibility_human_gate":
                                worktree_for_wd = _resolve_watchdog_worktree_path(uow, active_run)
                                gate_identity = hashlib.sha256(json.dumps({
                                    "run_id": active_run.run_id,
                                    "stage": active_run.current_stage.value,
                                    "gate_id": gate_payload.get("gate_id"),
                                }, sort_keys=True).encode()).hexdigest()[:40]
                                attempt_key = f"sre-unblocker:gate-attempt:{gate_identity}"
                                if (
                                    worktree_for_wd
                                    and settings.get("provider_id")
                                    and not stage_events_repo.get_by_transition_key(attempt_key)
                                ):
                                    watchdog_service.record_intervention_event(
                                        uow, active_run,
                                        event_type="SRE_UNBLOCKER_ATTEMPTED",
                                        transition_key=attempt_key,
                                        evidence={
                                            "trigger": "proposal_feasibility_human_gate",
                                            "action": "diagnose_and_preserve_operator_gate",
                                            "original_question": gate_payload.get("question"),
                                            "original_options": gate_payload.get("options"),
                                            "gate_id": gate_payload.get("gate_id"),
                                        },
                                    )
                                    uow.commit()
                                    observation = asyncio.run(
                                        watchdog_service.add_semantic_diagnosis(
                                            observation, settings,
                                            worktree_path=worktree_for_wd,
                                            human_payload=gate_payload,
                                        )
                                    )
                                    analysis = observation.get("evidence", {}).get("semantic_analysis")
                                    escalation_key = f"sre-unblocker:gate-escalated:{gate_identity}"
                                    watchdog_service.record_intervention_event(
                                        uow, active_run,
                                        event_type="SRE_UNBLOCKER_ESCALATED",
                                        transition_key=escalation_key,
                                        evidence={
                                            "trigger": "proposal_feasibility_human_gate",
                                            "action": "preserve_operator_gate",
                                            "observed_result": "NEEDS_HUMAN",
                                            "root_cause": observation.get("root_cause"),
                                            "diagnosis": analysis or observation.get("evidence", {}).get("semantic_model_status"),
                                            "provider_id": observation.get("evidence", {}).get("semantic_model_provider_id"),
                                            "harness_id": observation.get("evidence", {}).get("semantic_model_harness_id"),
                                            "model_id": observation.get("evidence", {}).get("semantic_model_id"),
                                            "original_question": gate_payload.get("question"),
                                            "original_options": gate_payload.get("options"),
                                            "gate_id": gate_payload.get("gate_id"),
                                        },
                                    )
                                    observation["evidence"]["sre_intervention_transition_key"] = escalation_key
                                    if analysis and watchdog_service.has_prior_sre_pattern(
                                        watchdog_repo, observation
                                    ):
                                        observation["improvement_suggestion"] = analysis
                                    watchdog_repo.save_diagnosis(observation)
                                    details = dict(active_run.stop_details or {})
                                    preserved_payload = dict(gate_payload)
                                    preserved_payload["sre_unblocker_diagnostic"] = {
                                        "status": observation.get("evidence", {}).get("semantic_model_status"),
                                        "analysis": analysis,
                                    }
                                    details["human_payload"] = preserved_payload
                                    active_run.stop_details = details
                                    uow.orchestration_runs.save(active_run)
                                    uow.commit()
                            elif observation and not partial_gate_opened and not watchdog_service.has_persisted_event(
                                watchdog_repo, observation
                            ):
                                worktree_for_wd = _resolve_watchdog_worktree_path(uow, active_run)
                                observation = asyncio.run(
                                    WatchdogObservationService().add_semantic_diagnosis(
                                        observation,
                                        settings,
                                        worktree_path=worktree_for_wd,
                                    )
                                )
                                if observation.get("evidence", {}).get("semantic_model_status") in {
                                    "COMPLETED", "UNAVAILABLE",
                                }:
                                    attempt_identity = hashlib.sha256(
                                        f"{active_run.run_id}:{observation['stage']}:{observation['candidate_sha']}:{observation['candidate_generation']}".encode()
                                    ).hexdigest()[:40]
                                    attempt_key = f"sre-unblocker:watchdog-attempt:{attempt_identity}"
                                    watchdog_service.record_intervention_event(
                                        uow, active_run,
                                        event_type="SRE_UNBLOCKER_ATTEMPTED",
                                        transition_key=attempt_key,
                                        evidence={
                                            "trigger": observation.get("root_cause"),
                                            "action": "diagnose_observed_watchdog_stall",
                                            "observed_result": observation.get("evidence", {}).get("semantic_model_status"),
                                        },
                                    )
                                    observation["evidence"]["sre_intervention_transition_key"] = attempt_key
                                    structured = observation.get("evidence", {}).get("semantic_structured")
                                    is_structural = (
                                        isinstance(structured, dict)
                                        and structured.get("classification") == "structural_improvement_required"
                                    )
                                    if not is_structural and not watchdog_service.has_prior_sre_pattern(
                                        watchdog_repo, observation
                                    ):
                                        observation["improvement_suggestion"] = None
                                    if is_structural:
                                        _pause_run_for_structural_improvement(
                                            uow, active_run, observation, structured
                                        )
                                watchdog_repo.save_diagnosis(observation)
                                uow.commit()

                            if (
                                not partial_gate_opened
                                and
                                observation
                                and watchdog_settings
                                and watchdog_settings.get("mode") == "mechanical_remediation"
                                and getattr(uow, "operator_actions", None) is not None
                            ):
                                watchdog_service.create_mechanical_recovery_action(
                                    uow, active_run, observation, actor_identity="system:watchdog_autonomous"
                                )
                        actions = getattr(uow, "operator_actions", None)
                        run_actions = actions.list_by_run(active_run.run_id, limit=100) if actions else []
                        gate_payload = (active_run.stop_details or {}).get("human_payload")
                        gate_fingerprint = None
                        if isinstance(gate_payload, dict):
                            gate_fingerprint = hashlib.sha256(json.dumps({
                                "run_id": active_run.run_id,
                                "stage": active_run.current_stage.value,
                                "gate_id": gate_payload.get("gate_id"),
                                "gate": gate_payload.get("gate"),
                                "question": gate_payload.get("question"),
                                "options": gate_payload.get("options"),
                            }, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
                        stale_doc_actions = []
                        for action in run_actions:
                            if (
                                action.action_type == OperatorActionType.RESOLVE_GATE
                                and getattr(action.status, "value", action.status) == OperatorActionStatus.ACCEPTED.value
                                and action.precondition_stage == OrchestrationStage.DOC_CLOSING.value
                                and (
                                    active_run.current_stage != OrchestrationStage.DOC_CLOSING
                                    or action.parameters_json.get("gate_fingerprint") != gate_fingerprint
                                )
                            ):
                                action.status = OperatorActionStatus.COMPLETED
                                action.summary = "DOC_CLOSING response was consumed or superseded by a later durable Run state."
                                action.result_payload_json = {
                                    "run_id": active_run.run_id,
                                    "current_stage": active_run.current_stage.value,
                                    "superseded": True,
                                }
                                actions.save(action)
                                stale_doc_actions.append(action)
                        if stale_doc_actions:
                            uow.commit()
                        if gate_fingerprint is not None:
                            accepted_gate_action = next((action for action in run_actions
                                if action.action_type == OperatorActionType.RESOLVE_GATE
                                and getattr(action.status, "value", action.status) == OperatorActionStatus.ACCEPTED.value
                                and action.precondition_stage == active_run.current_stage.value
                                and action.parameters_json.get("gate_fingerprint") == gate_fingerprint
                                and isinstance(action.parameters_json.get("accepted_response"), str)
                            ), None)
                        accepted_recovery_action = _find_accepted_recovery_action(run_actions)
                        run_details = dict(active_run.stop_details or {})
                        is_auto_recoverable_gate = isinstance(gate_payload, dict) and (
                            gate_payload.get("gate") == "watchdog_escalation"
                            or (
                                gate_payload.get("gate") == "apply_gate_update"
                                and not (run_details.get("apply_gate_update") or {}).get("operator_action_id")
                            )
                        )
                        if getattr(active_run, "human_gate", None) in (
                            "NEEDS_HUMAN",
                            "READY_FOR_HUMAN_MERGE",
                        ) and accepted_gate_action is None and accepted_recovery_action is None and not is_auto_recoverable_gate:
                            # Awaiting human attention: check if the remote issue was closed in GitHub
                            ticket_connection = (
                                (getattr(proj, "provider_connections", {}) or {}).get("tickets", {})
                                if proj else {}
                            )
                            ticket_repository = (
                                ticket_connection.get("repository_url")
                                if isinstance(ticket_connection, dict)
                                else None
                            )
                            if ticket_repository:
                                from minime.services.remote_request_intake import RemoteRequestIntakeService
                                with github_adapter_registry.acquire(proj, "tickets") as ticket_adapter:
                                    intake_check = RemoteRequestIntakeService(github_adapter=ticket_adapter, uow=uow)
                                    issue_is_closed = intake_check.reconcile_closed_issue(
                                        project_id, ticket_repository, active_run
                                    )
                                if issue_is_closed:
                                    typer.echo(f"[{project_id}] Stale active run {active_run.run_id} was reconciled (issue closed remotely on GitHub).")
                                    continue
                            continue

                    if (
                        active_runs
                        and dispatch_lease is None
                        and (
                            accepted_gate_action is not None
                            or accepted_recovery_action is not None
                            or watchdog_observation is not None
                        )
                    ):
                        decision = DurableSequentialDispatcher(session).take(
                            project_id=project_id, run_id=active_run.run_id,
                            stage=active_run.current_stage.value,
                            generation=active_run.current_generation or 1,
                            candidate_sha=active_run.current_candidate_sha,
                            owner_instance_id=scheduler_owner,
                            process_identity=local_process_identity(),
                        )
                        session.commit()
                        if decision.status != "DISPATCH":
                            continue
                        dispatch_lease = decision.lease

                    if (
                        active_run is not None
                        and dispatch_lease is None
                        and accepted_gate_action is None
                        and accepted_recovery_action is None
                        and _should_redispatch_returned_stage(active_run)
                    ):
                        # A worker can disappear after durable test evidence
                        # is saved but before it advances to VERIFYING. Re-enter
                        # the saved stage once through the normal dispatcher;
                        # no external action or state transition is replayed.
                        # The same durable re-entry is used for an evidence-based
                        # Apply correction left by a worker before it could
                        # launch the next attempt.  It is bounded by the
                        # coordinator's correction budget and does not create a
                        # second queue or bypass the dispatcher.
                        # The worker may have died between saving test evidence
                        # and freezing the candidate. Recover that durable
                        # identity from the owned worktree, never from SQL or
                        # an unbound filesystem path.
                        if active_run.current_stage == OrchestrationStage.RUNNING_TESTS:
                            ownership_repo = getattr(uow, "orchestration_worktree_ownerships", None)
                            ownerships = (
                                ownership_repo.list_by_run(active_run.run_id)
                                if ownership_repo is not None
                                else []
                            )
                            if len(ownerships) == 1:
                                candidate_probe = subprocess.run(
                                    ["git", "-C", ownerships[0].canonical_worktree_path, "rev-parse", "HEAD"],
                                    capture_output=True, text=True, check=False,
                                )
                                candidate_sha = candidate_probe.stdout.strip()
                                if candidate_probe.returncode == 0 and len(candidate_sha) in {40, 64}:
                                    active_run.current_candidate_sha = candidate_sha
                                    details = dict(active_run.stop_details or {})
                                    details["verify_candidate_recovered"] = {
                                        "sha": candidate_sha,
                                        "reason": "worker_lost_after_tests_before_candidate_freeze",
                                        "recorded_at": utc_now().isoformat(),
                                    }
                                    active_run.stop_details = details
                                    uow.orchestration_runs.save(active_run)
                                    session.commit()
                        decision = DurableSequentialDispatcher(session).take(
                            project_id=project_id, run_id=active_run.run_id,
                            stage=active_run.current_stage.value,
                            generation=active_run.current_generation or 1,
                            candidate_sha=active_run.current_candidate_sha,
                            owner_instance_id=scheduler_owner,
                            process_identity=local_process_identity(),
                        )
                        session.commit()
                        if decision.status == "DISPATCH":
                            dispatch_lease = decision.lease
                            recovered_dispatch_lease = dispatch_lease is not None

                    if (
                        active_run is not None
                        and dispatch_lease is None
                        and accepted_gate_action is None
                        and accepted_recovery_action is None
                        and not getattr(active_run, "human_gate", None)
                        and active_run.current_stage in {
                            OrchestrationStage.PR1_PENDING,
                            OrchestrationStage.PR2_PENDING,
                            OrchestrationStage.POST_PR1_E2E_PENDING,
                        }
                        and (
                            lambda effective_pr_state: (
                                is_post_pr1_e2e_ready_to_advance(effective_pr_state)
                                if active_run.current_stage == OrchestrationStage.POST_PR1_E2E_PENDING
                                else (
                                    is_pr_ready_for_merge_attempt(effective_pr_state)
                                    or (
                                        active_run.current_stage == OrchestrationStage.PR1_PENDING
                                        and is_pr_ci_failing(effective_pr_state)
                                    )
                                )
                            )
                        )(
                            pr_state
                            if pr_state is not None
                            else fetch_pr1_state_for_watchdog(
                                uow, active_run, github_adapter_registry
                            )
                        )
                    ):
                        decision = DurableSequentialDispatcher(session).take(
                            project_id=project_id,
                            run_id=active_run.run_id,
                            stage=active_run.current_stage.value,
                            generation=active_run.current_generation or 1,
                            candidate_sha=active_run.current_candidate_sha,
                            owner_instance_id=scheduler_owner,
                            process_identity=local_process_identity(),
                        )
                        session.commit()
                        if decision.status == "DISPATCH":
                            dispatch_lease = decision.lease
                            recovered_dispatch_lease = dispatch_lease is not None

                    if (
                        active_run is not None
                        and not recovered_dispatch_lease
                        and accepted_gate_action is None
                        and accepted_recovery_action is None
                        and watchdog_observation is None
                    ):
                        # An active Run already owned by another execution path is
                        # observed, not re-entered by the scheduler. Recovery is
                        # the only path that may re-submit it.
                        continue

                    if (
                        active_run is not None
                        and watchdog_observation is not None
                        and accepted_gate_action is None
                        and accepted_recovery_action is None
                        and active_run.current_stage != OrchestrationStage.DOC_CLOSING
                        and not (
                            active_run.current_stage in {
                                OrchestrationStage.PR1_PENDING,
                                OrchestrationStage.PR2_PENDING,
                                OrchestrationStage.POST_PR1_E2E_PENDING,
                            }
                            and recovered_dispatch_lease
                        )
                        and not (
                            active_run.current_stage == OrchestrationStage.EXPLORING
                            and isinstance(
                                (active_run.stop_details or {}).get("explore_checkpoint"),
                                dict,
                            )
                            and (active_run.stop_details or {})["explore_checkpoint"].get(
                                "status"
                            )
                            == "RESOLVED"
                            and bool(
                                (active_run.stop_details or {}).get("resolved_human_gates")
                            )
                        )
                    ):
                        # Watchdog observation/diagnosis is scheduler work; do
                        # not re-enter the native executor unless it produced
                        # an explicit accepted recovery action. Release any
                        # recovered dispatch lease first so it is not leaked.
                        if dispatch_lease is not None:
                            DurableSequentialDispatcher(session).release(dispatch_lease)
                            session.commit()
                        continue

                    # The admission transaction is complete. Provider/native
                    # execution belongs to an independent worker so one slow
                    # project cannot hold the scheduler sweep or block other
                    # projects from reaching their own FIFO authority. This
                    # includes recovered retries and accepted gate/recovery
                    # actions; DOC_CLOSING remains scheduler-owned.
                    if (
                        active_run is not None
                        and dispatch_lease is not None
                        and active_run.current_stage != OrchestrationStage.DOC_CLOSING
                        and (
                            recovered_dispatch_lease
                            or accepted_gate_action is not None
                            or accepted_recovery_action is not None
                        )
                    ):
                        if getattr(proj, "agent_profiles", None):
                            try:
                                CliAgentRunner.for_project_profiles(
                                    proj.agent_profiles,
                                    capacity_service=CapacityLifecycleService(uow),
                                    provider_model_repository=getattr(uow, "provider_model_registry", None),
                                )
                            except Exception as err:
                                typer.echo(f"[{project_id}] Agent profiles error: {err}")
                                continue
                        recovery_stage = (
                            str(accepted_recovery_action.parameters_json.get("stage") or "")
                            .strip().lower().replace("proposing", "propose").replace("exploring", "explore")
                            if accepted_recovery_action else None
                        )
                        action_id = (
                            accepted_gate_action.action_request_id
                            if accepted_gate_action else (
                                accepted_recovery_action.action_request_id
                                if accepted_recovery_action else None
                            )
                        )
                        background_project_futures[project_id] = submit_project_worker(
                            project_id,
                            target_run_id=active_run.run_id,
                            dispatch_lease=dispatch_lease,
                            idempotency_key=action_id,
                            operator_clarification=(
                                accepted_gate_action.parameters_json.get("accepted_response")
                                if accepted_gate_action else None
                            ),
                            explore_recovery_authorization_id=(
                                action_id if recovery_stage == "explore" else None
                            ),
                            propose_recovery_authorization_id=(
                                action_id if recovery_stage == "propose" else None
                            ),
                            validating_recovery_authorization_id=(
                                action_id if recovery_stage == "validating" else None
                            ),
                            proposal_review_recovery_authorization_id=(
                                action_id if recovery_stage == "proposal_review" else None
                            ),
                            code_review_recovery_authorization_id=(
                                action_id if recovery_stage == "code_review" else None
                            ),
                            intent_key=action_id,
                        )
                        active_work_progress = True
                        typer.echo(f"[{project_id}] Dispatched admitted Run to independent worker.")
                        continue

                    repo_root = Path(binding.managed_repository_root)
                    try:
                        agent_runner = CliAgentRunner.for_project_profiles(
                            proj.agent_profiles,
                            capacity_service=CapacityLifecycleService(uow),
                            provider_model_repository=getattr(uow, "provider_model_registry", None),
                        )
                    except Exception as err:
                        typer.echo(f"[{project_id}] Agent profiles error: {err}")
                        continue

                    typer.echo(f"[{project_id}] Checking / executing eligible request...")
                    recovery_stage = (
                        str(accepted_recovery_action.parameters_json.get("stage") or "").strip().lower().replace("proposing", "propose").replace("exploring", "explore")
                        if accepted_recovery_action else None
                    )
                    adapter_leases = ExitStack()
                    try:
                        ticket_adapter = adapter_leases.enter_context(
                            github_adapter_registry.acquire(proj, "tickets")
                        )
                        git_pr_adapter = adapter_leases.enter_context(
                            github_adapter_registry.acquire(proj, "git_pr")
                        )
                        wt_manager = WorktreeManager(
                            project_root=repo_root,
                            uow=uow,
                            github_adapter=git_pr_adapter,
                        )
                        coordinator = NativeOrchestrationCoordinator(
                            uow_factory=uow_factory,
                            github_adapter=git_pr_adapter,
                            ticket_adapter=ticket_adapter,
                            worktree_manager=wt_manager,
                            agent_runner=agent_runner,
                            semantic_pr_agent=True,
                            dispatch_lease=dispatch_lease,
                            watchdog_mechanical_remediation=bool(
                                watchdog_settings
                                and watchdog_settings.get("mode") == "mechanical_remediation"
                            ),
                        )
                        result = asyncio.run(
                            coordinator.execute_project_request(
                                project_id=project_id,
                                operator_clarification=(
                                    accepted_gate_action.parameters_json["accepted_response"]
                                    if accepted_gate_action else None
                                ),
                                operator_action_id=(
                                    accepted_gate_action.action_request_id
                                    if accepted_gate_action else (
                                        accepted_recovery_action.action_request_id
                                        if accepted_recovery_action else None
                                    )
                                ),
                                explore_recovery_authorization_id=(
                                    accepted_recovery_action.action_request_id
                                    if recovery_stage == "explore" else None
                                ),
                                propose_recovery_authorization_id=(
                                    accepted_recovery_action.action_request_id
                                    if recovery_stage == "propose" else None
                                ),
                                validating_recovery_authorization_id=(
                                    accepted_recovery_action.action_request_id
                                    if recovery_stage == "validating" else None
                                ),
                                proposal_review_recovery_authorization_id=(
                                    accepted_recovery_action.action_request_id
                                    if recovery_stage == "proposal_review" else None
                                ),
                                code_review_recovery_authorization_id=(
                                    accepted_recovery_action.action_request_id
                                    if recovery_stage == "code_review" else None
                                ),
                                thinker_provider=agent_runner.provider_for_role("thinker"),
                                implementer_provider=agent_runner.provider_for_role("implementer"),
                                reviewer_provider=agent_runner.provider_for_role("reviewer"),
                                target_run_id=(
                                    accepted_gate_action.run_id
                                    if accepted_gate_action else (
                                        accepted_recovery_action.run_id
                                        if accepted_recovery_action else None
                                    )
                                ),
                            )
                        )
                    finally:
                        adapter_leases.close()
                    if accepted_gate_action is not None:
                        accepted_gate_action.status = OperatorActionStatus.COMPLETED
                        accepted_gate_action.summary = "Accepted response for the current human gate processed by Scheduler."
                        accepted_gate_action.result_payload_json = {
                            "status": result.status,
                            "run_id": result.run_id,
                            "current_stage": result.current_stage.value if result.current_stage else None,
                            "message": result.message,
                            "human_payload": result.human_payload,
                        }
                        uow.operator_actions.save(accepted_gate_action)
                        uow.commit()
                    if accepted_recovery_action is not None and result.status != "PAUSED":
                        accepted_recovery_action.status = OperatorActionStatus.COMPLETED
                        accepted_recovery_action.summary = f"Accepted {recovery_stage} recovery processed by Scheduler."
                        accepted_recovery_action.result_payload_json = {
                            "status": result.status,
                            "run_id": result.run_id,
                            "current_stage": result.current_stage.value if result.current_stage else None,
                            "message": result.message,
                        }
                        uow.operator_actions.save(accepted_recovery_action)
                        if watchdog_repo is not None:
                            diag_id = (accepted_recovery_action.parameters_json or {}).get("diagnosis_identity")
                            if diag_id:
                                diag = watchdog_repo.get_by_event_identity(diag_id)
                                if diag:
                                    diag["action_result"] = {
                                        "status": "RESOLVED",
                                        "result": result.status,
                                        "completed_at": utc_now().isoformat(),
                                    }
                                    watchdog_repo.save_diagnosis(diag)
                        stage_events_repo = getattr(uow, "orchestration_stage_events", None)
                        if stage_events_repo is not None:
                            watchdog_service = WatchdogObservationService()
                            watchdog_service.record_intervention_event(
                                uow,
                                active_run,
                                event_type="SRE_UNBLOCKER_RESOLVED",
                                transition_key=f"sre-unblocker:recovery-resolved:{accepted_recovery_action.action_request_id}",
                                evidence={
                                    "trigger": "watchdog_autonomous_remediation",
                                    "action": "mechanical_retry",
                                    "observed_result": result.status,
                                    "recovery_stage": recovery_stage,
                                    "run_id": active_run.run_id,
                                },
                            )
                        uow.commit()
                    if result.status in ("RUNNING", "CONTINUED", "COMPLETED"):
                        active_work_progress = True
                    elif accepted_recovery_action is not None and result.status != "PAUSED":
                        active_work_progress = True
                    elif accepted_gate_action is not None and result.status != "PAUSED":
                        active_work_progress = True
                    _clear_scheduler_preflight_error(uow_factory, project_id)
                    typer.echo(f"[{project_id}] Result: status={result.status}, run_id={result.run_id}, message={result.message}")

        except Exception as exc:
            typer.echo(f"Scheduler loop error: {exc}", err=True)
            _record_scheduler_preflight_error(uow_factory, locals().get("project_id"), exc)

        if shutdown_requested.is_set() or (
            max_iterations is not None and iterations >= max_iterations
        ):
            close_scheduler_runtime()
            atexit.unregister(close_scheduler_runtime)
            break

        if active_work_progress:
            wakeup.wait(0.05)
        else:
            wakeup.wait(poll_interval)


if __name__ == "__main__":
    app()
