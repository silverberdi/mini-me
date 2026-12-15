"""Operational notice evaluation and inbox management service."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from minime.domain.interfaces import PersistenceUnitOfWork


@dataclass(frozen=True)
class PromotionOutcomeInput:
    """Outcome payload for evaluating a production promotion or Pages deploy step."""

    project_id: str
    target_kind: str = "production"  # "production" | "pages"
    issue_number: int | None = None
    run_id: str | None = None
    workflow_status: str | None = None
    deploy_step_conclusion: str | None = None
    retries_exhausted: bool = True
    planned_skip: bool = False
    published: bool = False
    failure_url: str | None = None
    candidate_version: str | None = None
    published_version: str | None = None
    source_ref: str | None = None


class OperationalNoticeService:
    """Records in-app operational notices without mutating queues, issues, or deploys."""

    _SKIP_CONCLUSIONS = frozenset({"skipped", "neutral", "not_applicable"})
    _FAILURE_CONCLUSIONS = frozenset(
        {"failure", "failed", "timed_out", "cancelled", "action_required", "startup_failure"}
    )

    def __init__(self, uow: PersistenceUnitOfWork, push_service: Any | None = None) -> None:
        self.uow = uow
        self.push_service = push_service

    def evaluate_promotion_outcome(
        self, payload: PromotionOutcomeInput
    ) -> tuple[Any | None, bool]:
        """Evaluate a production/Pages promotion result and record a notice if definitively failed.

        Never pauses the project queue, never reopens issues, and never triggers retries.
        For GitHub Pages, inspects `deploy_step_conclusion` rather than issue closure or overall
        workflow status. Planned skips and non-exhausted retries produce no notice.
        """
        if payload.planned_skip or payload.published:
            return None, False

        target_kind = (payload.target_kind or "production").strip().lower()
        effective_conclusion = (
            (payload.deploy_step_conclusion or "").strip().lower()
            if target_kind == "pages"
            else (payload.deploy_step_conclusion or payload.workflow_status or "").strip().lower()
        )
        if effective_conclusion in self._SKIP_CONCLUSIONS:
            return None, False
        if not payload.retries_exhausted:
            return None, False
        if effective_conclusion not in self._FAILURE_CONCLUSIONS:
            return None, False

        dedupe_raw = "|".join(
            [
                "promotion_publish_failed",
                payload.project_id.strip(),
                target_kind,
                str(payload.issue_number or ""),
                str(payload.run_id or ""),
                str(payload.source_ref or payload.failure_url or payload.candidate_version or ""),
            ]
        )
        dedupe_key = f"promo:{hashlib.sha256(dedupe_raw.encode('utf-8')).hexdigest()[:40]}"

        ref_label = (
            f"Issue #{payload.issue_number}"
            if payload.issue_number is not None
            else (f"Run {payload.run_id}" if payload.run_id else payload.project_id)
        )
        target_label = "GitHub Pages" if target_kind == "pages" else "producción"
        title = f"Publicación fallida en {target_label} — {payload.project_id}"
        message = (
            f"La promoción de {ref_label} en {payload.project_id} terminó sin publicar en {target_label} "
            f"(estado: {effective_conclusion}) tras agotar los reintentos configurados."
        )
        candidate_version = (payload.candidate_version or "").strip() or None
        published_version = (payload.published_version or "").strip() or None
        failure_url = (payload.failure_url or "").strip() or None

        notice, created = self.uow.operational_notices.create_idempotent(
            dedupe_key=dedupe_key,
            notice_type="promotion_publish_failed",
            project_id=payload.project_id,
            issue_number=payload.issue_number,
            run_id=payload.run_id,
            title=title,
            message=message,
            status=effective_conclusion,
            failure_url=failure_url,
            candidate_version=candidate_version,
            published_version=published_version,
        )
        if created and self.push_service is not None:
            try:
                self.push_service.broadcast_to_active_operators(
                    uow=self.uow,
                    title=title,
                    body=message,
                    data={"url": failure_url or "/trabajo-actual"},
                    category="terminal_outcomes",
                )
            except Exception:
                # External delivery failure must never block in-app notice persistence.
                pass
        return notice, created
