"""Reconcilable settled-cost read projection over unique budget_ledger entries."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field

UNATTRIBUTED_LABEL = "Sin atribuir"
_LIQUIDATED_ENTRY_TYPES = {"SETTLEMENT", "BREACH_SETTLEMENT"}


class SettledCostSeriesDTO(BaseModel):
    key: str
    label: str
    total_usd: str
    buckets: dict[str, str] = Field(default_factory=dict)


class SettledCostDetailDTO(BaseModel):
    entry_id: str
    project_id: str
    project_label: str
    run_id: str | None = None
    change_name: str | None = None
    stage: str
    effective_model: str
    run_status: str
    is_retry: bool = False
    amount_usd: str
    observed_at: str
    bucket: str


class DashboardSettledCostDTO(BaseModel):
    status: str = "no_data"
    window_days: int = 30
    granularity: str = "daily"
    total_usd: str = "0"
    has_unattributed: bool = False
    axis: list[str] = Field(default_factory=list)
    by_project: list[SettledCostSeriesDTO] = Field(default_factory=list)
    by_model: list[SettledCostSeriesDTO] = Field(default_factory=list)
    details: list[SettledCostDetailDTO] = Field(default_factory=list)


def _decimal_text(value: Decimal) -> str:
    text = format(value.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _utc_dt(value: Any) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _bucket_for(dt: datetime, granularity: str) -> str:
    if granularity == "weekly":
        iso = dt.date().isocalendar()
        return f"{iso.year}-W{iso.week:02d}"
    return dt.date().isoformat()


def _axis_for(start_date: Any, end_date: Any, granularity: str) -> list[str]:
    buckets: list[str] = []
    seen: set[str] = set()
    cursor = start_date
    while cursor <= end_date:
        key = _bucket_for(datetime(cursor.year, cursor.month, cursor.day, tzinfo=UTC), granularity)
        if key not in seen:
            seen.add(key)
            buckets.append(key)
        cursor += timedelta(days=1)
    return buckets


def _enum_text(value: Any) -> str:
    if value is None:
        return ""
    return str(getattr(value, "value", value) or "").strip()


class SettledCostProjectionService:
    """Builds a single reconcilable settled-cost projection from budget_ledger."""

    def __init__(self, uow: Any) -> None:
        self.uow = uow

    def project(
        self,
        *,
        window_days: int = 30,
        project_id: str | None = None,
    ) -> DashboardSettledCostDTO:
        window_days = max(1, min(int(window_days), 365))
        granularity = "daily" if window_days <= 30 else "weekly"
        ledger_repo = getattr(self.uow, "budget_ledger", None)
        if ledger_repo is None or not hasattr(ledger_repo, "list_by_project"):
            return DashboardSettledCostDTO(window_days=window_days, granularity=granularity)

        now = datetime.now(UTC)
        start_date = (now - timedelta(days=window_days - 1)).date()
        end_date = now.date()
        axis = _axis_for(start_date, end_date, granularity)

        projects = list(getattr(self.uow, "projects", None).list_all()) if hasattr(self.uow, "projects") else []
        project_labels = {
            str(p.project_id): str(getattr(p, "display_name", None) or p.project_id)
            for p in projects
            if getattr(p, "project_id", None)
        }
        target_projects = [project_id] if project_id else list(project_labels.keys())

        runs = list(self.uow.orchestration_runs.list_runs()) if hasattr(self.uow, "orchestration_runs") else []
        run_by_id = {str(r.run_id): r for r in runs if getattr(r, "run_id", None)}
        run_by_job_id = {
            str(r.active_job_id): r
            for r in runs
            if getattr(r, "active_job_id", None)
        }
        runs_by_change: dict[tuple[str, str], list[Any]] = defaultdict(list)
        for run in runs:
            runs_by_change[(str(run.project_id), str(run.change_name))].append(run)

        jobs_by_id: dict[str, Any] = {}
        reservations_by_id: dict[str, Any] = {}
        if hasattr(self.uow, "jobs") and hasattr(self.uow.jobs, "list_by_project"):
            for pid in target_projects:
                for job in self.uow.jobs.list_by_project(pid):
                    jobs_by_id[str(job.job_id)] = job
        res_repo = getattr(self.uow, "budget_reservations", None)
        if res_repo is not None and hasattr(res_repo, "list_by_project"):
            for pid in target_projects:
                for res in res_repo.list_by_project(pid):
                    res_id = getattr(res, "reservation_id", None) or getattr(res, "id", None)
                    if res_id:
                        reservations_by_id[str(res_id)] = res

        seen_keys: set[str] = set()
        unique_entries: list[tuple[Any, Decimal, datetime]] = []
        for pid in target_projects:
            for entry in ledger_repo.list_by_project(pid):
                entry_type = str(getattr(entry, "entry_type", "")).upper()
                if entry_type not in _LIQUIDATED_ENTRY_TYPES:
                    continue
                if not (getattr(entry, "reservation_id", None) or getattr(entry, "usage_identity", None)):
                    continue
                try:
                    amount = Decimal(str(getattr(entry, "amount_usd", "")))
                except Exception:
                    continue
                if not amount.is_finite() or amount < 0:
                    continue
                ts = _utc_dt(getattr(entry, "observed_at", None)) or _utc_dt(getattr(entry, "created_at", None))
                if ts is None or ts.date() < start_date:
                    continue
                dedupe_key = str(getattr(entry, "usage_identity", None) or getattr(entry, "entry_id", None) or getattr(entry, "id", ""))
                if not dedupe_key or dedupe_key in seen_keys:
                    continue
                seen_keys.add(dedupe_key)
                unique_entries.append((entry, amount, ts))

        if not unique_entries:
            return DashboardSettledCostDTO(
                status="no_data",
                window_days=window_days,
                granularity=granularity,
                axis=axis,
            )

        total = Decimal("0")
        has_unattributed = False
        by_project_totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        by_project_buckets: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: Decimal("0")))
        by_model_totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        by_model_buckets: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: Decimal("0")))
        stage_counts: dict[tuple[str, str], int] = defaultdict(int)
        details: list[SettledCostDetailDTO] = []

        # Sort chronologically first so retry sequence detection is deterministic.
        unique_entries.sort(key=lambda item: item[2])
        for entry, amount, ts in unique_entries:
            pid = str(getattr(entry, "project_id", "") or "")
            p_label = project_labels.get(pid, pid or UNATTRIBUTED_LABEL)
            bucket = _bucket_for(ts, granularity)
            total += amount

            raw_provider = str(getattr(entry, "provider", "") or "").strip()
            raw_model = str(getattr(entry, "canonical_model_identity", "") or "").strip()
            if raw_provider and raw_model and raw_model.lower() not in {"unknown", "none", "unattributed"}:
                model_key = f"{raw_provider} / {raw_model}"
            else:
                model_key = UNATTRIBUTED_LABEL
                has_unattributed = True

            raw_stage = str(getattr(entry, "stage", "") or "").strip()
            if raw_stage and raw_stage.upper() not in {"LEGACY_OPENROUTER", "UNKNOWN", "NONE"}:
                stage_label = raw_stage
            else:
                stage_label = UNATTRIBUTED_LABEL
                has_unattributed = True

            res_id = getattr(entry, "reservation_id", None)
            res = reservations_by_id.get(str(res_id)) if res_id else None
            job_id = str(getattr(entry, "job_id", "") or "")
            job = jobs_by_id.get(job_id)
            run = None
            if res is not None and getattr(res, "run_id", None):
                run = run_by_id.get(str(res.run_id))
            if run is None and job_id:
                run = run_by_job_id.get(job_id)
            change_name = str(getattr(entry, "change_id", "") or "") or None
            if run is None and pid and change_name:
                candidates = runs_by_change.get((pid, change_name), [])
                if len(candidates) == 1:
                    run = candidates[0]

            run_id = str(run.run_id) if run is not None else None
            if run is not None:
                stop_outcome = _enum_text(getattr(run, "stop_outcome", None)).upper()
                cur_stage = _enum_text(getattr(run, "current_stage", None)).upper()
                if stop_outcome in {"FAILED", "CANCELLED", "COMPLETED"}:
                    run_status = stop_outcome
                elif cur_stage in {"FAILED", "CANCELLED", "COMPLETED"}:
                    run_status = cur_stage
                elif getattr(run, "is_active", False):
                    run_status = "ACTIVE"
                else:
                    run_status = stop_outcome or cur_stage or UNATTRIBUTED_LABEL
            else:
                run_status = UNATTRIBUTED_LABEL

            run_stage_key = (run_id or job_id or pid, stage_label)
            stage_counts[run_stage_key] += 1
            is_retry = stage_counts[run_stage_key] > 1 or (
                job is not None and int(getattr(job, "attempt_count", 1) or 1) > 1
            )

            by_project_totals[pid] += amount
            by_project_buckets[pid][bucket] += amount
            by_model_totals[model_key] += amount
            by_model_buckets[model_key][bucket] += amount

            details.append(
                SettledCostDetailDTO(
                    entry_id=str(getattr(entry, "entry_id", None) or getattr(entry, "id", "")),
                    project_id=pid,
                    project_label=p_label,
                    run_id=run_id,
                    change_name=change_name,
                    stage=stage_label,
                    effective_model=model_key,
                    run_status=run_status,
                    is_retry=is_retry,
                    amount_usd=_decimal_text(amount),
                    observed_at=ts.isoformat(),
                    bucket=bucket,
                )
            )

        details.reverse()
        by_project = [
            SettledCostSeriesDTO(
                key=pid,
                label=project_labels.get(pid, pid or UNATTRIBUTED_LABEL),
                total_usd=_decimal_text(p_total),
                buckets={b: _decimal_text(by_project_buckets[pid][b]) for b in axis if by_project_buckets[pid][b] > 0 or b in by_project_buckets[pid]},
            )
            for pid, p_total in sorted(by_project_totals.items())
        ]
        by_model = [
            SettledCostSeriesDTO(
                key=m_key,
                label=m_key,
                total_usd=_decimal_text(m_total),
                buckets={b: _decimal_text(by_model_buckets[m_key][b]) for b in axis if by_model_buckets[m_key][b] > 0 or b in by_model_buckets[m_key]},
            )
            for m_key, m_total in sorted(by_model_totals.items())
        ]

        return DashboardSettledCostDTO(
            status="available",
            window_days=window_days,
            granularity=granularity,
            total_usd=_decimal_text(total),
            has_unattributed=has_unattributed,
            axis=axis,
            by_project=by_project,
            by_model=by_model,
            details=details,
        )
