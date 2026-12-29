"""Project registry and repository binding service."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator
from uuid import uuid4

from minime.domain.enums import EventType, ProjectOnboardingStatus, ProjectStatus, ProjectType
from minime.domain.interfaces import (
    PersistenceUnitOfWork,
)
from minime.domain.models import (
    DeferredTransition,
    Event,
    Project,
    ProjectConfigurationInput,
    ProjectConfigurationPatch,
    utc_now,
)
from minime.logging import redact_secrets
from minime.services.project_admission_policy import ProjectAdmissionPolicy
from minime.services.project_credential_store import ProjectCredentialStore
from minime.services.project_profile_independence import validate_independent_project_profiles
from minime.services.project_rotation_selector import ProjectRotationSelector
from minime.services.repository_identity import (
    normalize_repository_identity as _normalize_repository_identity,
)


def normalize_repository_identity(repo_input: str) -> str:
    """Normalize repository input using the shared host-sensitive identity rule."""
    normalized = _normalize_repository_identity(repo_input)
    if not normalized:
        raise ValueError("Repository identifier cannot be empty.")
    return normalized


class ProjectService:
    """Manage validated project configuration and lifecycle without onboarding side effects."""

    def __init__(
        self,
        uow: PersistenceUnitOfWork,
        credential_store: ProjectCredentialStore | None = None,
        adapter_registry: Any | None = None,
    ):
        self.uow = uow
        self.credential_store = credential_store or ProjectCredentialStore()
        self.adapter_registry = adapter_registry

    @contextmanager
    def _project_adapter(
        self,
        project: Project,
        responsibility: str,
        connection_override: dict[str, Any] | None = None,
    ) -> Iterator[Any]:
        """Lease API-owned adapters; close one-off service adapters otherwise."""
        target = project
        if connection_override is not None:
            connections = dict(project.provider_connections or {})
            connections[responsibility] = connection_override
            target = project.model_copy(update={"provider_connections": connections})
        if self.adapter_registry is not None:
            with self.adapter_registry.acquire(target, responsibility) as adapter:
                yield adapter
            return

        from minime.services.project_connection_service import ProjectConnectionService

        adapter = ProjectConnectionService(self.credential_store).adapter_for(target, responsibility)
        try:
            yield adapter
        finally:
            close = getattr(adapter, "close", None)
            if callable(close):
                close()

    def _validate_shared_capacity_write(
        self, project_id: str, execution_policy: dict[str, Any]
    ) -> None:
        """Reject conflicting resource capacities before a project policy is mutated."""
        requested = ProjectAdmissionPolicy.resource_config_from_policy(execution_policy)
        if requested is None:
            return
        resource_id, requested_capacity = requested
        session = getattr(self.uow, "session", None)
        if session is not None:
            bind = session.get_bind()
            if "postgres" in str(getattr(getattr(bind, "url", None), "drivername", bind)).lower():
                from sqlalchemy import text

                session.execute(
                    text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                    {"key": f"project:shared-capacity:{resource_id}"},
                )
        for other in self.uow.projects.list_all():
            if other.project_id == project_id:
                continue
            existing = ProjectAdmissionPolicy.resource_config(other)
            if existing is None or existing[0] != resource_id or existing[1] == requested_capacity:
                continue
            raise ValueError(
                f"Shared capacity conflict for resource '{resource_id}': "
                f"project '{other.project_id}' has capacity {existing[1]}, "
                f"requested capacity {requested_capacity}; previous configuration remains unchanged"
            )

    def create_configured_project(
        self,
        configuration: ProjectConfigurationInput,
        *,
        allow_greenfield: bool = False,
        onboarding_checkpoint: dict[str, Any] | None = None,
        validate_grants: bool = False,
    ) -> Project:
        """Persist a validated project configuration without claiming bootstrap readiness.

        Greenfield creation is deliberately refused here: it must be paired with a
        validated context package and the durable bootstrap coordinator.
        """
        if configuration.project_type == ProjectType.GREENFIELD and not allow_greenfield:
            raise ValueError("GREENFIELD requires a validated ZIP bootstrap operation")
        project_id = configuration.project_id.strip()
        repository = normalize_repository_identity(configuration.repository)
        validate_independent_project_profiles(configuration.agent_profiles)
        normalized_connections: dict[str, dict[str, Any]] = {}
        for key, value in configuration.provider_connections.items():
            connection_repository = normalize_repository_identity(value.repository_url)
            if not connection_repository or connection_repository.startswith(("/", "file:")):
                raise ValueError(f"Provider connection '{key}' requires a GitHub repository identity")
            if "://" in value.repository_url and "github.com/" not in value.repository_url.lower():
                raise ValueError(f"Provider connection '{key}' must use a GitHub repository URL")
            normalized_connections[key] = value.model_dump(mode="json")
            normalized_connections[key]["repository_url"] = connection_repository
        if normalized_connections["git_pr"]["repository_url"] != repository:
            raise ValueError("Git/PR connection repository must match the immutable project repository")
        if self.uow.projects.get_by_id(project_id):
            raise ValueError(f"Project with ID '{project_id}' is already registered")
        for existing in self.uow.projects.list_all():
            if normalize_repository_identity(existing.repository) == repository:
                raise ValueError(
                    f"Repository '{repository}' is already bound to project '{existing.project_id}'"
                )

        credential_ref: str | None = None
        commit_started = False
        try:
            if configuration.github_app_credentials:
                credentials = configuration.github_app_credentials
                credential_ref = self.credential_store.store_github_app(
                    project_id,
                    credentials.app_id,
                    credentials.installation_id,
                    credentials.private_key.get_secret_value(),
                )
            connections = normalized_connections
            for key, value in configuration.provider_connections.items():
                connection = connections[key]
                if value.auth_mode == "project_app" and credential_ref:
                    connection["secret_reference"] = credential_ref
                connections[key] = connection

            now = utc_now()
            exec_policy = configuration.execution_policy.model_dump(mode="json")
            exec_policy["effective_pause"] = True
            self._validate_shared_capacity_write(project_id, exec_policy)

            provisional_project = Project(
                project_id=project_id,
                display_name=configuration.display_name.strip(),
                repository=repository,
                project_type=configuration.project_type,
                base_branch=configuration.base_branch.strip() or "main",
                provider_connections=connections,
                test_database=configuration.test_database,
                agent_profiles={
                    key: value.model_dump(mode="json")
                    for key, value in configuration.agent_profiles.items()
                },
                execution_policy=exec_policy,
                deployment_preview=configuration.deployment_preview.model_dump(mode="json"),
                onboarding_status=(
                    ProjectOnboardingStatus.BOOTSTRAPPING
                    if configuration.project_type == ProjectType.GREENFIELD
                    else ProjectOnboardingStatus.CONFIGURED
                ),
                onboarding_reasons=[
                    "Greenfield bootstrap is pending."
                    if configuration.project_type == ProjectType.GREENFIELD
                    else "Brownfield adaptation is deferred; project is configuration-only."
                ],
                onboarding_checkpoint=onboarding_checkpoint or {},
                status=ProjectStatus.PAUSED,
                created_at=now,
                updated_at=now,
            )
            provisional_project.sync_role_providers_from_profiles()

            if validate_grants:
                with self._project_adapter(provisional_project, "git_pr") as git_adapter:
                    grant_validator = getattr(git_adapter, "validate_repository_grants", None)
                    if callable(grant_validator):
                        res = grant_validator(repository)
                    else:
                        res = git_adapter.verify_repository(repository)
                if res.outcome.value != "SUCCESS":
                    raise ValueError(res.error_message or "GitHub App lacks required repository grants.")

            project = provisional_project
            self.uow.projects.save(project)
            self.uow.events.save(
                Event(
                    project_id=project.project_id,
                    event_type=EventType.PROJECT_REGISTERED,
                    payload={
                        "project_type": project.project_type.value,
                        "repository": project.repository,
                        "onboarding_status": project.onboarding_status.value,
                    },
                    timestamp=now,
                )
            )
            commit_started = True
            self.uow.commit()
            return project
        except Exception:
            if credential_ref and not commit_started:
                self.credential_store.remove_github_app(project_id, credential_ref)
            self.uow.rollback()
            raise

    def set_lifecycle(self, project_id: str, *, active: bool) -> Project:
        project = self.uow.projects.get_by_id(project_id)
        if project is None:
            raise ValueError(f"Project '{project_id}' not found")
        if (
            active
            and project.project_type == ProjectType.GREENFIELD
            and project.onboarding_status != ProjectOnboardingStatus.PREPARED
        ):
            raise ValueError(
                "Greenfield project cannot be activated before its exact bootstrap PR merge is observed"
            )
        project.status = ProjectStatus.ACTIVE if active else ProjectStatus.PAUSED
        project.updated_at = utc_now()
        self.uow.projects.save(project)
        self.uow.commit()
        return project

    def observe_bootstrap_merge(self, project_id: str) -> dict[str, Any]:
        """Advance Greenfield readiness only from an exact provider-observed PR merge."""
        from minime.domain.enums import ExternalOutcome
        project = self.uow.projects.get_by_id(project_id)
        if project is None:
            raise ValueError(f"Project '{project_id}' not found")
        if project.project_type != ProjectType.GREENFIELD:
            raise ValueError("Bootstrap merge observation applies only to Greenfield projects")
        retryable_block = project.onboarding_status == ProjectOnboardingStatus.BLOCKED and any(
            reason.startswith("BOOTSTRAP_PR_") or reason.startswith("BOOTSTRAP_MERGE_")
            for reason in project.onboarding_reasons
        )
        if project.onboarding_status not in {
            ProjectOnboardingStatus.PR_PENDING,
            ProjectOnboardingStatus.BOOTSTRAP_PENDING,
            ProjectOnboardingStatus.AWAITING_REVIEW,
        } and not retryable_block:
            return {
                "project_id": project_id,
                "onboarding_status": project.onboarding_status.value,
                "observed": False,
                "reason": "project_has_no_pending_bootstrap_pr",
            }
        checkpoint = project.onboarding_checkpoint
        required = (
            "pull_request_number",
            "pull_request_url",
            "bootstrap_branch",
            "head_sha",
            "base_branch",
        )
        if any(not checkpoint.get(field) for field in required):
            return self._block_bootstrap_observation(project, "BOOTSTRAP_PR_IDENTITY_INCOMPLETE")
        try:
            pr_number = int(checkpoint["pull_request_number"])
        except (TypeError, ValueError):
            pr_number = 0
        if pr_number <= 0:
            return self._block_bootstrap_observation(project, "BOOTSTRAP_PR_IDENTITY_INCOMPLETE")
        try:
            with self._project_adapter(project, "git_pr") as adapter:
                result = adapter.get_pull_request_details(
                    project.provider_connections["git_pr"]["repository_url"],
                    pr_number,
                )
        except (ValueError, RuntimeError):
            return self._block_bootstrap_observation(project, "BOOTSTRAP_PR_CONNECTION_UNAVAILABLE")
        except Exception:
            return self._block_bootstrap_observation(project, "BOOTSTRAP_PR_UNOBSERVABLE")
        if result.outcome != ExternalOutcome.SUCCESS or not isinstance(result.data, dict):
            return self._block_bootstrap_observation(project, "BOOTSTRAP_PR_UNOBSERVABLE")
        details = result.data
        try:
            configured_repository = normalize_repository_identity(
                project.provider_connections["git_pr"]["repository_url"]
            )
            observed_repository = normalize_repository_identity(str(details.get("repository", "")))
        except (KeyError, TypeError, ValueError):
            configured_repository = observed_repository = ""
        exact_identity = bool(configured_repository) and (
            observed_repository == configured_repository
            and details.get("number") == pr_number
            and details.get("url") == checkpoint["pull_request_url"]
            and details.get("head_branch") == checkpoint["bootstrap_branch"]
            and details.get("head_sha") == checkpoint["head_sha"]
            and details.get("base_branch") == checkpoint["base_branch"] == project.base_branch
        )
        if not exact_identity:
            return self._block_bootstrap_observation(project, "BOOTSTRAP_PR_IDENTITY_MISMATCH")
        if not details.get("is_merged"):
            if details.get("state") == "closed":
                return self._block_bootstrap_observation(project, "BOOTSTRAP_PR_CLOSED_UNMERGED")
            return {
                "project_id": project_id,
                "onboarding_status": project.onboarding_status.value,
                "observed": True,
                "merged": False,
                "pull_request_number": pr_number,
            }
        if not details.get("merge_commit_sha") or not details.get("merged_at"):
            return self._block_bootstrap_observation(project, "BOOTSTRAP_MERGE_POSTCONDITION_INCOMPLETE")
        project.onboarding_status = ProjectOnboardingStatus.PREPARED
        project.onboarding_reasons = []
        project.onboarding_checkpoint = {
            **checkpoint,
            "merge_commit_sha": details["merge_commit_sha"],
            "merge_observed_at": utc_now().isoformat(),
        }
        project.updated_at = utc_now()
        self.uow.projects.save(project)
        self.uow.commit()
        return {
            "project_id": project_id,
            "onboarding_status": project.onboarding_status.value,
            "observed": True,
            "merged": True,
            "merge_commit_sha": details["merge_commit_sha"],
        }

    def observe_context_merge(self, project_id: str) -> dict[str, Any]:
        """Advance approved context only after exact incremental PR merge proof."""
        from minime.domain.enums import ExternalOutcome
        project = self.uow.projects.get_by_id(project_id)
        if project is None:
            raise ValueError(f"Project '{project_id}' not found")
        pending = project.onboarding_checkpoint.get("pending_context")
        retryable_block = project.onboarding_status == ProjectOnboardingStatus.BLOCKED and any(
            reason.startswith("CONTEXT_PR_") or reason.startswith("CONTEXT_MERGE_")
            for reason in project.onboarding_reasons
        )
        if (
            project.onboarding_status != ProjectOnboardingStatus.PREPARED and not retryable_block
        ) or not isinstance(pending, dict):
            return {
                "project_id": project_id,
                "observed": False,
                "reason": "project_has_no_pending_context_pr",
            }
        required = (
            "pull_request_number",
            "pull_request_url",
            "head_sha",
            "base_sha",
            "base_branch",
        )
        if any(not pending.get(field) for field in required):
            return self._block_context_observation(project, "CONTEXT_PR_IDENTITY_INCOMPLETE")
        try:
            pr_number = int(pending["pull_request_number"])
        except (TypeError, ValueError):
            pr_number = 0
        if pr_number <= 0:
            return self._block_context_observation(project, "CONTEXT_PR_IDENTITY_INCOMPLETE")
        try:
            with self._project_adapter(project, "git_pr") as adapter:
                result = adapter.get_pull_request_details(
                    project.provider_connections["git_pr"]["repository_url"], pr_number
                )
        except Exception:
            return self._block_context_observation(project, "CONTEXT_PR_UNOBSERVABLE")
        if result.outcome != ExternalOutcome.SUCCESS or not isinstance(result.data, dict):
            return self._block_context_observation(project, "CONTEXT_PR_UNOBSERVABLE")
        details = result.data
        try:
            repository_ok = normalize_repository_identity(str(details.get("repository", ""))) == normalize_repository_identity(
                project.provider_connections["git_pr"]["repository_url"]
            )
        except (KeyError, TypeError, ValueError):
            repository_ok = False
        branch = pending.get("context_branch") or pending.get("bootstrap_branch")
        exact_identity = repository_ok and (
            details.get("number") == pr_number
            and details.get("url") == pending["pull_request_url"]
            and details.get("head_branch") == branch
            and details.get("head_sha") == pending["head_sha"]
            and details.get("base_branch") == pending["base_branch"] == project.base_branch
        )
        if not exact_identity:
            return self._block_context_observation(project, "CONTEXT_PR_IDENTITY_MISMATCH")
        if not details.get("is_merged"):
            if details.get("state") == "closed":
                return self._block_context_observation(project, "CONTEXT_PR_CLOSED_UNMERGED")
            return {
                "project_id": project_id,
                "observed": True,
                "merged": False,
                "pending_context": pending,
            }
        merge_sha = details.get("merge_commit_sha")
        if not merge_sha or not details.get("merged_at"):
            return self._block_context_observation(project, "CONTEXT_MERGE_POSTCONDITION_INCOMPLETE")
        checkpoint = {key: value for key, value in project.onboarding_checkpoint.items() if key != "pending_context"}
        checkpoint.update(
            {
                "approved_context_sha": merge_sha,
                "approved_context_source_zip_sha256": pending.get("source_zip_sha256"),
                "context_merge_commit_sha": merge_sha,
                "context_merge_observed_at": utc_now().isoformat(),
            }
        )
        project.onboarding_checkpoint = checkpoint
        project.onboarding_status = ProjectOnboardingStatus.PREPARED
        project.onboarding_reasons = []
        project.updated_at = utc_now()
        self.uow.projects.save(project)
        self.uow.commit()
        return {
            "project_id": project_id,
            "observed": True,
            "merged": True,
            "approved_context_sha": merge_sha,
        }

    def _block_context_observation(self, project: Project, reason: str) -> dict[str, Any]:
        project.onboarding_status = ProjectOnboardingStatus.BLOCKED
        project.onboarding_reasons = [reason]
        project.updated_at = utc_now()
        self.uow.projects.save(project)
        self.uow.commit()
        return {
            "project_id": project.project_id,
            "onboarding_status": project.onboarding_status.value,
            "observed": False,
            "reason": reason.lower(),
        }

    def _block_bootstrap_observation(self, project: Project, reason: str) -> dict[str, Any]:
        """Persist a bounded bootstrap observation blocker without exposing provider detail."""
        project.onboarding_status = ProjectOnboardingStatus.BLOCKED
        project.onboarding_reasons = [reason]
        project.updated_at = utc_now()
        self.uow.projects.save(project)
        self.uow.commit()
        return {
            "project_id": project.project_id,
            "onboarding_status": project.onboarding_status.value,
            "observed": False,
            "reason": reason.lower(),
        }

    def update_configuration(
        self, project_id: str, patch: ProjectConfigurationPatch
    ) -> Project:
        project = self.uow.projects.get_by_id(project_id)
        if project is None:
            raise ValueError(f"Project '{project_id}' not found")
        if patch.github_app_credentials and patch.provider_connections is None:
            raise ValueError("updating GitHub App credentials requires an explicit provider connection update")
        if patch.agent_profiles is not None:
            validate_independent_project_profiles(patch.agent_profiles)

        binding = self.uow.project_managed_repository_bindings.get_by_project_id(project_id)
        changed_base_branch = (
            patch.base_branch is not None and patch.base_branch.strip() != project.base_branch
        )
        if changed_base_branch and binding is not None:
            from minime.domain.enums import ExternalOutcome
            from minime.services.workspace_guard import (
                ManagedWorkspaceGuard,
                is_binding_fully_valid,
            )

            if not is_binding_fully_valid(binding) or normalize_repository_identity(
                binding.canonical_repository_identity
            ) != normalize_repository_identity(project.repository):
                raise ValueError("Cannot change base branch while repository binding is invalid")
            guard = ManagedWorkspaceGuard(self.uow)
            marker_ok, _, _, _ = guard.verify_managed_repository_ownership_marker(
                binding.managed_repository_root,
                project_id,
                binding.canonical_repository_identity,
                binding.ownership_marker_filename,
            )
            if not marker_ok:
                raise ValueError("Cannot change base branch without a valid managed-repository marker")
            git_connection = (
                patch.provider_connections.get("git_pr")
                if patch.provider_connections is not None
                else project.provider_connections.get("git_pr")
            )
            if not isinstance(git_connection, dict):
                raise ValueError("Cannot change base branch without a configured Git/PR connection")
            identity_ok, identity_reason = guard.verify_git_repository_identity(
                binding.managed_repository_root,
                binding.canonical_repository_identity,
                remote_name="origin",
            )
            if not identity_ok:
                raise ValueError(f"Cannot change base branch: repository identity failed: {identity_reason}")
            with self._project_adapter(project, "git_pr", git_connection) as adapter:
                branch_result = adapter.get_remote_branch_head(
                    binding.managed_repository_root, patch.base_branch.strip(), remote="origin"
                )
            if branch_result.outcome != ExternalOutcome.SUCCESS or not branch_result.data:
                raise ValueError(
                    "Cannot change base branch because the configured remote branch is absent or unobservable"
                )

        credential_ref: str | None = None
        commit_started = False
        try:
            if patch.github_app_credentials:
                credentials = patch.github_app_credentials
                credential_ref = self.credential_store.store_github_app(
                    project_id,
                    credentials.app_id,
                    credentials.installation_id,
                    credentials.private_key.get_secret_value(),
                )
            if patch.display_name is not None:
                project.display_name = patch.display_name.strip()
            if patch.base_branch is not None:
                project.base_branch = patch.base_branch.strip()
                if changed_base_branch and binding is not None:
                    binding.default_base_branch = project.base_branch
                    binding.updated_at = utc_now()
                    self.uow.project_managed_repository_bindings.save(binding)
            if patch.provider_connections is not None:
                connections: dict[str, dict[str, Any]] = {}
                for key, value in patch.provider_connections.items():
                    connection_repository = normalize_repository_identity(value.repository_url)
                    if not connection_repository or connection_repository.startswith(("/", "file:")):
                        raise ValueError(
                            f"Provider connection '{key}' requires a GitHub repository identity"
                        )
                    if "://" in value.repository_url and "github.com/" not in value.repository_url.lower():
                        raise ValueError(f"Provider connection '{key}' must use a GitHub repository URL")
                    connection = value.model_dump(mode="json")
                    connection["repository_url"] = connection_repository
                    if value.auth_mode == "project_app":
                        reference = credential_ref or connection.get("secret_reference")
                        if not reference:
                            existing = project.provider_connections.get(key, {})
                            reference = existing.get("secret_reference")
                        if not reference:
                            raise ValueError("project_app connection has no protected credential")
                        connection["secret_reference"] = reference
                    connections[key] = connection
                if connections["git_pr"]["repository_url"] != normalize_repository_identity(
                    project.repository
                ):
                    raise ValueError(
                        "Git/PR connection repository must match the immutable project repository"
                    )
                project.provider_connections = connections
            if patch.agent_profiles is not None:
                expected = {"thinking", "execution", "independent_review", "fallback"}
                missing = expected - set(patch.agent_profiles)
                if missing:
                    raise ValueError("Missing agent profiles: " + ", ".join(sorted(missing)))
                project.agent_profiles = {
                    key: value.model_dump(mode="json")
                    for key, value in patch.agent_profiles.items()
                }
                project.sync_role_providers_from_profiles()
            if patch.execution_policy is not None:
                execution_policy = patch.execution_policy.model_dump(mode="json")
                self._validate_shared_capacity_write(project_id, execution_policy)
                project.execution_policy = execution_policy
            if patch.deployment_preview is not None:
                project.deployment_preview = patch.deployment_preview.model_dump(mode="json")
            if "test_database" in patch.model_fields_set:
                project.test_database = patch.test_database
            project.updated_at = utc_now()
            self.uow.projects.save(project)
            commit_started = True
            self.uow.commit()
            return project
        except Exception:
            if credential_ref and not commit_started:
                self.credential_store.remove_github_app(project_id, credential_ref)
            self.uow.rollback()
            raise

    def get_project(self, project_id: str) -> Project | None:
        return self.uow.projects.get_by_id(project_id)

    def list_projects(self) -> list[Project]:
        return self.uow.projects.list_all()

    def verified_managed_workspace_root(self, project_id: str) -> Path | None:
        """Resolve a workspace only when its durable binding, marker, and remote agree."""
        from minime.services.workspace_guard import ManagedWorkspaceGuard, is_binding_fully_valid

        binding = self.uow.project_managed_repository_bindings.get_by_project_id(project_id)
        if binding is None or not is_binding_fully_valid(binding):
            return None
        root = Path(binding.managed_repository_root)
        if root.is_symlink() or not root.is_dir():
            return None
        try:
            guard = ManagedWorkspaceGuard(self.uow)
            marker_ok, _, _, _ = guard.verify_managed_repository_ownership_marker(
                str(root), project_id, binding.canonical_repository_identity,
                binding.ownership_marker_filename,
            )
            identity_ok, _ = guard.verify_git_repository_identity(
                str(root), binding.canonical_repository_identity, remote_name=binding.remote_name
            )
        except (OSError, RuntimeError, ValueError):
            return None
        return root if marker_ok and identity_ok else None

    @staticmethod
    def public_project_payload(project: Project) -> dict[str, Any]:
        """Serialize project configuration without host-secret references."""
        payload = project.model_dump(mode="json")
        # Project responses and onboarding-status must share the same safe
        # checkpoint projection. Never expose bounded private CLI diagnostics,
        # even to callers of the general project list/get endpoints.
        payload["onboarding_checkpoint"] = ProjectService.public_onboarding_state(project)[
            "checkpoint"
        ]
        for connection in payload.get("provider_connections", {}).values():
            if not isinstance(connection, dict):
                continue
            credential_configured = bool(connection.pop("secret_reference", None))
            connection["credential_configured"] = credential_configured
        policy = payload.setdefault("execution_policy", {})
        policy.setdefault("is_executor", False)
        policy.setdefault("rotation_enabled", False)
        policy.setdefault("shared_capacity_resource", None)
        policy.setdefault("shared_capacity_limit", None)
        policy.setdefault("effective_pause", False)
        policy.setdefault("global_pause", False)
        preview = payload.get("deployment_preview")
        if not isinstance(preview, dict):
            preview = {}
            payload["deployment_preview"] = preview
        preview.setdefault("enabled", False)
        preview.setdefault("environment_name", "staging")
        preview.setdefault("e2e_check_name", "e2e-staging")
        return payload

    def public_project_runtime_payload(self, project: Project) -> dict[str, Any]:
        payload = self.public_project_payload(project)
        runs = []
        try:
            if hasattr(self.uow, "orchestration_runs"):
                runs = self.uow.orchestration_runs.list_runs(project_id=project.project_id)
        except Exception:
            runs = []
        active = next((run for run in runs if getattr(run, "is_active", False)), None)
        payload["active_run"] = {
            "run_id": active.run_id,
            "stage": active.current_stage.value if hasattr(active.current_stage, "value") else str(active.current_stage),
            "is_active": True,
        } if active else None
        transitions = []
        try:
            if hasattr(self.uow, "deferred_transitions"):
                transitions = [
                    {
                        "id": transition.id,
                        "transition_type": transition.transition_type,
                        "status": transition.status,
                    }
                    for transition in self.uow.deferred_transitions.get_pending_by_project(project.project_id)
                ]
        except Exception:
            transitions = []
        payload["deferred_transitions"] = transitions
        return payload

    @staticmethod
    def public_onboarding_state(project: Project) -> dict[str, Any]:
        """Expose truthful onboarding progress without returning arbitrary checkpoint data."""
        checkpoint_fields = {
            "operation_revision",
            "source_zip_sha256",
            "provenance_reference",
            "bootstrap_branch",
            "base_branch",
            "base_sha",
            "head_sha",
            "pull_request_number",
            "pull_request_url",
            "expected_base_sha",
            "merge_commit_sha",
            "merge_observed_at",
            "approved_context_sha",
            "approved_context_source_zip_sha256",
            "context_merge_commit_sha",
            "context_merge_observed_at",
        }
        checkpoint = {
            key: value
            for key, value in project.onboarding_checkpoint.items()
            if key in checkpoint_fields
        }
        attempt = project.onboarding_checkpoint.get("thinking_agent_attempt")
        if isinstance(attempt, dict):
            # Authenticated status exposes bounded operational metadata only.
            # Raw stderr/stdout and secret-bearing provider diagnostics stay in
            # the durable checkpoint, never in the public onboarding payload.
            checkpoint["thinking_agent_attempt"] = {
                key: attempt[key]
                for key in (
                    "status",
                    "agent",
                    "model",
                    "effort",
                    "usage_status",
                    "exit_code",
                    "timed_out",
                    "duration_ms",
                    "environment_error",
                    "started_at",
                    "finished_at",
                )
                if key in attempt
            }
        recovery = project.onboarding_checkpoint.get("bootstrap_recovery")
        if isinstance(recovery, dict):
            checkpoint["bootstrap_recovery"] = {
                key: recovery[key]
                for key in (
                    "status",
                    "reason",
                    "checked_at",
                    "safe_to_resume",
                    "bootstrap_branch",
                    "remote_branch_sha",
                )
                if key in recovery
            }
        grant = project.onboarding_checkpoint.get("thinking_agent_retry_authorization")
        if isinstance(grant, dict):
            checkpoint["thinking_agent_retry_authorization"] = {
                key: grant[key]
                for key in (
                    "authorization_reference",
                    "project_id",
                    "source_zip_sha256",
                    "repository",
                    "base_branch",
                    "base_sha",
                    "purpose",
                    "max_new_invocations",
                    "single_use",
                    "used",
                    "used_at",
                )
                if key in grant
            }
        pending = project.onboarding_checkpoint.get("pending_context")
        if isinstance(pending, dict):
            checkpoint["pending_context"] = {
                key: pending.get(key)
                for key in (
                    "source_zip_sha256",
                    "context_branch",
                    "base_sha",
                    "head_sha",
                    "pull_request_number",
                    "pull_request_url",
                )
                if pending.get(key) is not None
            }
        return {
            "project_id": project.project_id,
            "project_type": project.project_type.value,
            "lifecycle": project.status.value,
            "onboarding_status": project.onboarding_status.value,
            "reasons": [redact_secrets(reason) for reason in project.onboarding_reasons],
            "checkpoint": checkpoint,
        }

    def get_executor_project(self) -> Project | None:
        projects = self.uow.projects.list_all() if hasattr(self.uow.projects, "list_all") else []
        for p in projects:
            if (p.execution_policy or {}).get("is_executor"):
                return p
        return projects[0] if projects else None

    def set_executor_project(
        self, project_id: str, *, defer_if_active: bool = True
    ) -> dict[str, Any]:
        target = self.uow.projects.get_by_id(project_id)
        if target is None:
            raise ValueError(f"Project {project_id} not found")

        current_executor = self.get_executor_project()
        has_active_run = False
        if current_executor and hasattr(self.uow, "orchestration_runs"):
            runs = (
                self.uow.orchestration_runs.list_by_project(current_executor.project_id)
                if hasattr(self.uow.orchestration_runs, "list_by_project")
                else []
            )
            has_active_run = any(getattr(r, "is_active", False) for r in runs)

        if has_active_run and defer_if_active and current_executor and current_executor.project_id != project_id:
            transition = DeferredTransition(
                id=str(uuid4()),
                project_id=current_executor.project_id,
                transition_type="change_executor",
                target_project_id=project_id,
                payload={"target_project_id": project_id},
                status="PENDING",
            )
            if hasattr(self.uow, "deferred_transitions"):
                self.uow.deferred_transitions.save(transition)
            # Remove legacy unmanaged field if present
            policy = dict(current_executor.execution_policy or {})
            policy.pop("deferred_transition", None)
            current_executor.execution_policy = policy
            current_executor.updated_at = utc_now()
            self.uow.projects.save(current_executor)
            self.uow.commit()
            return {
                "status": "DEFERRED",
                "message": f"Change to executor {project_id} deferred until active run completes.",
                "target_project_id": project_id,
                "transition_id": transition.id,
            }

        projects = self.uow.projects.list_all() if hasattr(self.uow.projects, "list_all") else []
        now = utc_now()
        for p_item in projects:
            policy = dict(p_item.execution_policy or {})
            policy["is_executor"] = (p_item.project_id == project_id)
            policy.pop("deferred_transition", None)
            p_item.execution_policy = policy
            p_item.updated_at = now
            self.uow.projects.save(p_item)

        if hasattr(self.uow, "deferred_transitions"):
            pending = self.uow.deferred_transitions.get_pending_by_project(project_id)
            for t in pending:
                if t.transition_type == "change_executor":
                    t.status = "APPLIED"
                    t.applied_at = now
                    self.uow.deferred_transitions.save(t)

        self.uow.commit()
        return {
            "status": "APPLIED",
            "message": f"Project {project_id} is now the selected executor.",
            "target_project_id": project_id,
        }

    def set_project_participation(self, project_id: str, *, enabled: bool) -> dict[str, Any]:
        target = self.uow.projects.get_by_id(project_id)
        if target is None:
            raise ValueError(f"Project {project_id} not found")
        projects = self.uow.projects.list_all()
        rotation_enabled = self.rotation_enabled()
        if not rotation_enabled and enabled:
            for project in projects:
                policy = dict(project.execution_policy or {})
                policy["is_executor"] = project.project_id == project_id
                project.execution_policy = policy
                project.updated_at = utc_now()
                self.uow.projects.save(project)
        else:
            policy = dict(target.execution_policy or {})
            policy["is_executor"] = enabled
            target.execution_policy = policy
            target.updated_at = utc_now()
            self.uow.projects.save(target)
        self.uow.commit()
        return self.public_project_runtime_payload(target)

    def rotation_enabled(self) -> bool:
        return ProjectRotationSelector.rotation_enabled(self.uow.projects.list_all())

    def set_rotation_enabled(self, enabled: bool) -> dict[str, Any]:
        projects = self.uow.projects.list_all()
        active_project_id = None
        for project in projects:
            runs = self.uow.orchestration_runs.list_runs(project_id=project.project_id) if hasattr(self.uow, "orchestration_runs") else []
            if any(getattr(run, "is_active", False) for run in runs):
                active_project_id = project.project_id
                break
        now = utc_now()
        for project in projects:
            policy = dict(project.execution_policy or {})
            policy["rotation_enabled"] = enabled
            if not enabled and project.project_id != active_project_id and policy.get("is_executor"):
                policy["global_pause"] = True
            project.execution_policy = policy
            project.updated_at = now
            self.uow.projects.save(project)
        self.uow.commit()
        return {"rotation_enabled": enabled, "active_project_id": active_project_id}

    def pause_project(self, project_id: str, *, defer_if_active: bool = True) -> dict[str, Any]:
        target = self.uow.projects.get_by_id(project_id)
        if target is None:
            raise ValueError(f"Project {project_id} not found")

        has_active_run = False
        if hasattr(self.uow, "orchestration_runs"):
            runs = (
                self.uow.orchestration_runs.list_by_project(project_id)
                if hasattr(self.uow.orchestration_runs, "list_by_project")
                else []
            )
            has_active_run = any(getattr(r, "is_active", False) for r in runs)

        if has_active_run and defer_if_active:
            transition = DeferredTransition(
                id=str(uuid4()),
                project_id=project_id,
                transition_type="project_pause",
                payload={"project_id": project_id},
                status="PENDING",
            )
            if hasattr(self.uow, "deferred_transitions"):
                self.uow.deferred_transitions.save(transition)
            self.uow.commit()
            return {
                "status": "DEFERRED",
                "message": "Project pause deferred until active run completes.",
                "project_id": project_id,
                "transition_id": transition.id,
            }

        # Immediate pause distinct from F2 administrative is_active
        policy = dict(target.execution_policy or {})
        policy["effective_pause"] = True
        target.execution_policy = policy
        target.updated_at = utc_now()
        self.uow.projects.save(target)
        self.uow.commit()
        return {
            "status": "APPLIED",
            "message": f"Project {project_id} is effectively paused.",
            "project_id": project_id,
        }

    def resume_project(self, project_id: str) -> dict[str, Any]:
        target = self.uow.projects.get_by_id(project_id)
        if target is None:
            raise ValueError(f"Project {project_id} not found")

        policy = dict(target.execution_policy or {})
        policy["effective_pause"] = False
        target.execution_policy = policy
        target.status = ProjectStatus.ACTIVE
        target.updated_at = utc_now()
        self.uow.projects.save(target)

        if hasattr(self.uow, "deferred_transitions"):
            pending = self.uow.deferred_transitions.get_pending_by_project(project_id)
            for t in pending:
                if t.transition_type == "project_pause":
                    t.status = "CANCELLED"
                    self.uow.deferred_transitions.save(t)

        self.uow.commit()
        return {
            "status": "RESUMED",
            "message": f"Project {project_id} execution resumed.",
            "project_id": project_id,
        }

    def pause_global(self, *, defer_if_active: bool = True) -> dict[str, Any]:
        active_project = None
        if hasattr(self.uow, "orchestration_runs"):
            projects = self.uow.projects.list_all() if hasattr(self.uow.projects, "list_all") else []
            for p_item in projects:
                runs = (
                    self.uow.orchestration_runs.list_by_project(p_item.project_id)
                    if hasattr(self.uow.orchestration_runs, "list_by_project")
                    else []
                )
                if any(getattr(r, "is_active", False) for r in runs):
                    active_project = p_item.project_id
                    break

        if active_project and defer_if_active:
            transition = DeferredTransition(
                id=str(uuid4()),
                project_id=active_project,
                transition_type="global_pause",
                payload={},
                status="PENDING",
            )
            if hasattr(self.uow, "deferred_transitions"):
                self.uow.deferred_transitions.save(transition)
            self.uow.commit()
            return {
                "status": "DEFERRED",
                "message": "Global pause deferred until active run completes.",
                "transition_id": transition.id,
            }

        projects = self.uow.projects.list_all() if hasattr(self.uow.projects, "list_all") else []
        now = utc_now()
        for p_item in projects:
            policy = dict(p_item.execution_policy or {})
            policy["global_pause"] = True
            p_item.execution_policy = policy
            p_item.updated_at = now
            self.uow.projects.save(p_item)
        self.uow.commit()
        return {
            "status": "APPLIED",
            "message": "Global pause applied immediately.",
        }

    def resume_global(self) -> dict[str, Any]:
        projects = self.uow.projects.list_all() if hasattr(self.uow.projects, "list_all") else []
        now = utc_now()
        for p_item in projects:
            policy = dict(p_item.execution_policy or {})
            policy.pop("global_pause", None)
            p_item.execution_policy = policy
            p_item.updated_at = now
            self.uow.projects.save(p_item)

        if hasattr(self.uow, "deferred_transitions"):
            pending = self.uow.deferred_transitions.list_pending()
            for t in pending:
                if t.transition_type == "global_pause":
                    t.status = "CANCELLED"
                    self.uow.deferred_transitions.save(t)

        self.uow.commit()
        return {
            "status": "RESUMED",
            "message": "Global execution resumed.",
        }


def is_f7_governed_admissible(
    uow: Any,
    project_id: str,
    issue_number: int = 189,
    change_name: str = "gacela-07-capacidades-diferidas",
) -> bool:
    """Durably verify explicit authorization for Issue #189 and Change gacela-07-capacidades-diferidas,
    plus F6 closure and removal of disabled through the governed path before admission or execution.
    """
    if hasattr(uow, "orchestration_runs"):
        runs = (
            uow.orchestration_runs.list_by_project(project_id)
            if hasattr(uow.orchestration_runs, "list_by_project")
            else []
        )
        f6_closed = any(
            (getattr(r, "stop_details", {}) or {}).get("issue_number") == 174
            and getattr(r, "stop_outcome", None) == "COMPLETED"
            for r in runs
        )
        if not f6_closed:
            return False

        change_matches = {
            "gacela-07-capacidades-diferidas",
            "req-189-f7-capacidades-funcionales-posteriores-a",
        }
        has_run_auth = any(
            (getattr(r, "stop_details", {}) or {}).get("issue_number") == issue_number
            and (
                getattr(r, "change_name", "") in change_matches
                or (getattr(r, "stop_details", {}) or {}).get("change_name") in change_matches
            )
            for r in runs
        )
        if has_run_auth:
            return True

    if hasattr(uow, "projects"):
        p = uow.projects.get_by_id(project_id) if hasattr(uow.projects, "get_by_id") else None
        if p:
            policy = getattr(p, "execution_policy", {}) or {}
            f7_auth = policy.get("f7_authorization") or {}
            auth_issue = f7_auth.get("issue_number") or policy.get("authorized_issue_number")
            auth_change = f7_auth.get("change_name") or policy.get("authorized_change_name")
            if auth_issue == issue_number and (
                auth_change in ("gacela-07-capacidades-diferidas", "req-189-f7-capacidades-funcionales-posteriores-a")
                or not auth_change
            ):
                return True
    return False
