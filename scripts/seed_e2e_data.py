"""Deterministic database seeder for Playwright browser E2E test suite."""

from __future__ import annotations

import hashlib
import logging
import os
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from minime.db.models import (
    AuthorizedOperatorModel,
    AuthSessionModel,
    OrchestrationRunModel,
    ProjectManagedRepositoryBindingModel,
    ProjectModel,
    ProviderModelRegistryModel,
    JobModel,
    OpenRouterPricingSnapshotModel,
    BudgetReservationModel,
    BudgetLedgerModel,
)
from minime.db.session import db_manager

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger("seed_e2e_data")

E2E_OPERATOR_EMAIL = "e2e-operator@minime.local"
E2E_SESSION_TOKEN = "e2e-session-token-32-chars-long-xxx"
E2E_TOKEN_HASH = hashlib.sha256(E2E_SESSION_TOKEN.encode("utf-8")).hexdigest()


def seed_e2e_state() -> None:
    now = datetime.now(UTC)
    expires = now + timedelta(days=30)

    with db_manager.sessionmaker() as session:
        # 1. Seed Authorized Operator
        operator = session.execute(
            select(AuthorizedOperatorModel).where(
                AuthorizedOperatorModel.email == E2E_OPERATOR_EMAIL
            )
        ).scalar_one_or_none()

        if operator is None:
            logger.info("Creating E2E authorized operator...")
            operator = AuthorizedOperatorModel(
                id="e2e-operator-id",
                email=E2E_OPERATOR_EMAIL,
                display_name="E2E Operator",
                is_active=True,
                created_at=now,
                updated_at=now,
            )
            session.add(operator)
        else:
            operator.is_active = True
            operator.updated_at = now

        # 2. Seed Auth Session
        auth_session = session.execute(
            select(AuthSessionModel).where(
                AuthSessionModel.session_token_hash == E2E_TOKEN_HASH
            )
        ).scalar_one_or_none()

        if auth_session is None:
            logger.info("Creating E2E authenticated session...")
            auth_session = AuthSessionModel(
                id="e2e-session-id",
                session_token_hash=E2E_TOKEN_HASH,
                operator_email=E2E_OPERATOR_EMAIL,
                created_at=now,
                expires_at=expires,
                last_seen_at=now,
            )
            session.add(auth_session)
        else:
            auth_session.expires_at = expires
            auth_session.revoked_at = None
            auth_session.last_seen_at = now

        # 3. Seed or reset E2E project
        project = session.execute(
            select(ProjectModel).where(ProjectModel.id == "e2e-project")
        ).scalar_one_or_none()

        profiles = {
            "thinking": {
                "agent_id": "opencode",
                "provider_id": "deepseek",
                "harness_id": "opencode",
                "model_id": "deepseek/deepseek-flash",
                "route": "deepseek_direct",
                "effort": "medium",
            },
            "execution": {
                "agent_id": "codex",
                "provider_id": "codex",
                "harness_id": "codex",
                "model_id": "gpt-5.6-luna",
                "effort": "medium",
            },
            "independent_review": {
                "agent_id": "codex",
                "provider_id": "codex",
                "harness_id": "codex",
                "model_id": "gpt-5.4",
                "effort": "medium",
            },
            "fallback": {
                "agent_id": "codex",
                "provider_id": "codex",
                "harness_id": "codex",
                "model_id": "gpt-5.5-mini",
                "effort": "medium",
            },
        }

        if project is None:
            logger.info("Creating e2e-project in database...")
            project = ProjectModel(
                id="e2e-project",
                display_name="E2E Test Project",
                repository="test-owner/e2e-project",
                project_type="BROWNFIELD",
                base_branch="main",
                provider_connections={"tickets": {}, "git_pr": {}},
                agent_profiles=profiles,
                execution_policy={"effective_pause": False},
                status="ACTIVE",
                created_at=now,
                updated_at=now,
            )
            session.add(project)
        else:
            logger.info("Resetting e2e-project to active state...")
            project.status = "ACTIVE"
            project.execution_policy = {"effective_pause": False}
            project.agent_profiles = profiles
            project.updated_at = now
        session.flush()

        # Keep gate-response fixtures out of the project lifecycle reset target.
        gate_projects = ("e2e-human-gate-project", "e2e-pwa-gate-project")
        for gate_project_id in gate_projects:
            gate_project = session.execute(
                select(ProjectModel).where(ProjectModel.id == gate_project_id)
            ).scalar_one_or_none()
            if gate_project is None:
                logger.info("Creating %s in database...", gate_project_id)
                gate_project = ProjectModel(
                    id=gate_project_id,
                    display_name=gate_project_id.replace("-", " ").title(),
                    repository=f"test-owner/{gate_project_id}",
                    project_type="BROWNFIELD",
                    base_branch="main",
                    provider_connections={"tickets": {}, "git_pr": {}},
                    agent_profiles=profiles,
                    execution_policy={"effective_pause": False},
                    status="ACTIVE",
                    created_at=now,
                    updated_at=now,
                )
                session.add(gate_project)
            else:
                gate_project.status = "ACTIVE"
                gate_project.execution_policy = {"effective_pause": False}
                gate_project.agent_profiles = profiles
                gate_project.updated_at = now
        session.flush()

        # 3.b Ensure managed repository binding exists for e2e-project
        os.makedirs("/tmp/e2e-project-repo", exist_ok=True)
        os.makedirs("/tmp/e2e-project-worktrees", exist_ok=True)
        binding = session.execute(
            select(ProjectManagedRepositoryBindingModel).where(
                ProjectManagedRepositoryBindingModel.project_id == "e2e-project"
            )
        ).scalar_one_or_none()
        if binding is None:
            logger.info("Creating e2e-project repository binding...")
            binding = ProjectManagedRepositoryBindingModel(
                id="e2e-project-binding",
                project_id="e2e-project",
                canonical_repository_identity="github.com/test-owner/e2e-project",
                remote_name="origin",
                managed_repository_root="/tmp/e2e-project-repo",
                worktree_parent_dir="/tmp/e2e-project-worktrees",
                default_base_branch="main",
                ownership_marker_filename=".minime-managed-project.json",
                is_valid=True,
                mismatch_reasons=[],
                created_at=now,
                updated_at=now,
            )
            session.add(binding)
        else:
            logger.info("Resetting e2e-project repository binding...")
            binding.managed_repository_root = "/tmp/e2e-project-repo"
            binding.worktree_parent_dir = "/tmp/e2e-project-worktrees"
            binding.is_valid = True
            binding.updated_at = now

        for gate_project_id in gate_projects:
            managed_root = f"/tmp/{gate_project_id}-repo"
            worktree_root = f"/tmp/{gate_project_id}-worktrees"
            os.makedirs(managed_root, exist_ok=True)
            os.makedirs(worktree_root, exist_ok=True)
            gate_binding = session.execute(
                select(ProjectManagedRepositoryBindingModel).where(
                    ProjectManagedRepositoryBindingModel.project_id == gate_project_id
                )
            ).scalar_one_or_none()
            if gate_binding is None:
                gate_binding = ProjectManagedRepositoryBindingModel(
                    id=f"{gate_project_id}-binding",
                    project_id=gate_project_id,
                    canonical_repository_identity=f"github.com/test-owner/{gate_project_id}",
                    remote_name="origin",
                    managed_repository_root=managed_root,
                    worktree_parent_dir=worktree_root,
                    default_base_branch="main",
                    ownership_marker_filename=".minime-managed-project.json",
                    is_valid=True,
                    mismatch_reasons=[],
                    created_at=now,
                    updated_at=now,
                )
                session.add(gate_binding)
            else:
                gate_binding.managed_repository_root = managed_root
                gate_binding.worktree_parent_dir = worktree_root
                gate_binding.is_valid = True
                gate_binding.mismatch_reasons = []
                gate_binding.updated_at = now

        # 4. Ensure deepseek-chat provider model is active and enabled
        model = session.execute(
            select(ProviderModelRegistryModel).where(
                ProviderModelRegistryModel.id == "static-deepseek-chat"
            )
        ).scalar_one_or_none()

        if model is None:
            logger.info("Creating static-deepseek-chat model in registry...")
            model = ProviderModelRegistryModel(
                id="static-deepseek-chat",
                provider_id="deepseek",
                harness_id="direct",
                canonical_model_id="deepseek-chat",
                origin="static",
                capabilities={"model_route": "direct", "thinking": True},
                discovery_status="available",
                diagnostic_code="ok",
                diagnostic_summary="Static compatibility metadata for E2E",
                is_enabled=True,
                version=1,
                created_at=now,
                updated_at=now,
            )
            session.add(model)
        else:
            logger.info("Resetting static-deepseek-chat to enabled state...")
            model.is_enabled = True
            model.discovery_status = "available"
            model.updated_at = now

        flash_model = session.execute(
            select(ProviderModelRegistryModel).where(
                ProviderModelRegistryModel.provider_id == "deepseek",
                ProviderModelRegistryModel.harness_id == "opencode",
                ProviderModelRegistryModel.canonical_model_id == "deepseek/deepseek-flash",
            )
        ).scalar_one_or_none()
        flash_caps = {
            "model_route": "deepseek_direct",
            "thinking": True,
            "workflow": True,
            "file_edit": True,
            "read_only_review": True,
            "account_fingerprint": "e2e-deepseek-acct",
            "native_operations": ["apply", "verify"],
        }
        if flash_model is None:
            session.add(
                ProviderModelRegistryModel(
                    id="e2e-deepseek-flash",
                    provider_id="deepseek",
                    harness_id="opencode",
                    canonical_model_id="deepseek/deepseek-flash",
                    origin="discovered",
                    capabilities=flash_caps,
                    discovery_status="available",
                    diagnostic_code="ok",
                    diagnostic_summary="Observed E2E metadata",
                    is_enabled=True,
                    version=1,
                    created_at=now,
                    updated_at=now,
                )
            )
        else:
            flash_model.is_enabled = True
            flash_model.discovery_status = "available"
            flash_model.diagnostic_code = "ok"
            flash_model.capabilities = flash_caps
            flash_model.updated_at = now

        # 5. Seed independent active human-gate fixtures for each browser flow.
        human_payload = {
            "gate": "explore_clarification",
            "stage": "EXPLORING",
            "question": "¿Desea persistir los datos en PostgreSQL o en memoria local?",
            "options": [
                {"id": "postgres", "label": "PostgreSQL"},
                {"id": "memory", "label": "Memoria local"},
            ],
            "explanation_es": "El agente en etapa Explore requiere aclarar la estrategia de persistencia.",
        }

        for run_id, gate_project_id in (
            ("e2e-human-gate-run", "e2e-human-gate-project"),
            ("e2e-pwa-human-gate-run", "e2e-pwa-gate-project"),
        ):
            e2e_run = session.execute(
                select(OrchestrationRunModel).where(OrchestrationRunModel.id == run_id)
            ).scalar_one_or_none()
            if e2e_run is None:
                logger.info("Creating %s in database...", run_id)
                e2e_run = OrchestrationRunModel(
                    id=run_id,
                    project_id=gate_project_id,
                    change_name="issue-321-human-gate-test",
                    base_sha="0274272890abcdef1234567890abcdef12345678",
                    current_stage="EXPLORING",
                    resumable_stage="EXPLORING",
                    stop_outcome="NEEDS_HUMAN",
                    human_gate="NEEDS_HUMAN",
                    stop_reason="Clarification required",
                    stop_details={"human_payload": human_payload},
                    is_active=True,
                    created_at=now,
                    updated_at=now,
                )
                session.add(e2e_run)
            else:
                logger.info("Resetting %s to initial HUMAN_REQUIRED state...", run_id)
                e2e_run.project_id = gate_project_id
                e2e_run.current_stage = "EXPLORING"
                e2e_run.resumable_stage = "EXPLORING"
                e2e_run.stop_outcome = "NEEDS_HUMAN"
                e2e_run.human_gate = "NEEDS_HUMAN"
                e2e_run.stop_reason = "Clarification required"
                e2e_run.stop_details = {"human_payload": human_payload}
                e2e_run.is_active = True
                e2e_run.updated_at = now
        session.flush()

        # 6. Ensure sample budget ledger entries exist for e2e-project
        from decimal import Decimal
        job = session.execute(select(JobModel).where(JobModel.id == "e2e-job")).scalar_one_or_none()
        if job is None:
            job = JobModel(
                id="e2e-job",
                project_id="e2e-project",
                change_name="e2e-change",
                status="COMPLETED",
                implementer_role="codex",
                created_at=now,
                updated_at=now,
            )
            session.add(job)

        snapshot = session.execute(
            select(OpenRouterPricingSnapshotModel).where(OpenRouterPricingSnapshotModel.id == "snapshot-e2e-project")
        ).scalar_one_or_none()
        if snapshot is None:
            snapshot = OpenRouterPricingSnapshotModel(
                id="snapshot-e2e-project",
                canonical_model_identity="dashboard-cost-fixture",
                routed_model_identity="dashboard-cost-fixture",
                prompt_price_per_token=Decimal("0.000001"),
                output_price_per_token=Decimal("0.000001"),
                source="operator_verified",
                provider="deepseek",
                billing_origin="deepseek_direct",
                observed_at=now,
                created_at=now,
            )
            session.add(snapshot)
        session.flush()

        res1 = session.execute(
            select(BudgetReservationModel).where(BudgetReservationModel.id == "res-e2e-1")
        ).scalar_one_or_none()
        if res1 is None:
            res1 = BudgetReservationModel(
                id="res-e2e-1",
                project_id="e2e-project",
                job_id="e2e-job",
                change_id="e2e-change",
                role="execution",
                canonical_model_identity="dashboard-cost-fixture",
                reserved_amount_usd=Decimal("2.000000"),
                status="SETTLED",
                pricing_snapshot_id="snapshot-e2e-project",
                provider="deepseek",
                billing_origin="deepseek_direct",
                created_at=now,
                updated_at=now,
            )
            session.add(res1)

        res2 = session.execute(
            select(BudgetReservationModel).where(BudgetReservationModel.id == "res-e2e-2")
        ).scalar_one_or_none()
        if res2 is None:
            res2 = BudgetReservationModel(
                id="res-e2e-2",
                project_id="e2e-project",
                job_id="e2e-job",
                change_id="e2e-change",
                role="execution",
                canonical_model_identity="dashboard-cost-fixture",
                reserved_amount_usd=Decimal("2.000000"),
                status="SETTLED",
                pricing_snapshot_id="snapshot-e2e-project",
                provider="openrouter",
                billing_origin="openrouter",
                created_at=now,
                updated_at=now,
            )
            session.add(res2)

        session.flush()

        ledger1 = session.execute(
            select(BudgetLedgerModel).where(BudgetLedgerModel.id == "ledger-e2e-1")
        ).scalar_one_or_none()
        if ledger1 is None:
            ledger1 = BudgetLedgerModel(
                id="ledger-e2e-1",
                project_id="e2e-project",
                job_id="e2e-job",
                change_id="e2e-change",
                provider="deepseek",
                billing_origin="deepseek_direct",
                role="execution",
                canonical_model_identity="deepseek/deepseek-flash",
                amount_usd=Decimal("0.123456"),
                entry_type="SETTLEMENT",
                reservation_id="res-e2e-1",
                created_at=now,
            )
            session.add(ledger1)

        ledger2 = session.execute(
            select(BudgetLedgerModel).where(BudgetLedgerModel.id == "ledger-e2e-2")
        ).scalar_one_or_none()
        if ledger2 is None:
            ledger2 = BudgetLedgerModel(
                id="ledger-e2e-2",
                project_id="e2e-project",
                job_id="e2e-job",
                change_id="e2e-change",
                provider="openrouter",
                billing_origin="openrouter",
                role="execution",
                canonical_model_identity="openrouter/deepseek/deepseek-r1-0528",
                amount_usd=Decimal("1.220000"),
                entry_type="SETTLEMENT",
                reservation_id="res-e2e-2",
                created_at=now,
            )
            session.add(ledger2)

        session.commit()
        logger.info("E2E database seeding completed successfully.")


if __name__ == "__main__":
    seed_e2e_state()
