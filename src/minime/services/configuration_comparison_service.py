"""Read-only configuration comparison scatter projection over durable Run, StageEvent, and BudgetLedger facts."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from minime.services.request_scoped_read_uow import RequestScopedReadUow

_LIQUIDATED_ENTRY_TYPES = {"SETTLEMENT", "BREACH_SETTLEMENT"}
_IGNORED_IDENTITIES = {"", "unknown", "none", "unattributed", "null"}

VERDICT_LABELS = {
    "approved_first_pass": "Aprobó a la primera",
    "approved_after_rework": "Aprobó tras retrabajo",
    "rejected": "No aprobó",
    "no_verdict": "Sin veredicto",
}


def _value(item: Any, name: str, default: Any = None) -> Any:
    return getattr(item, name, default)


def _enum_text(value: Any) -> str:
    if value is None:
        return ""
    return str(getattr(value, "value", value) or "").strip()


def _utc_dt(value: Any) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _decimal_text(value: Decimal) -> str:
    text = format(value.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


class ConfigurationPointDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    project_id: str
    project_label: str
    change_name: str
    run_status: str
    duration_minutes: float
    cost_usd: float
    cost_usd_text: str
    verdict: str
    verdict_label: str
    config_key: str
    config_label: str
    executor: str | None = None
    provider: str | None = None
    model: str | None = None
    is_mixed: bool = False
    constituent_configs: list[str] = Field(default_factory=list)
    cohort_id: str | None = None
    cohort_label: str = "Sin cohorte explícita"
    cohort_source: str | None = None
    observed_at: str
    evidence_url: str


class UnplottedRunDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    project_id: str
    project_label: str
    change_name: str
    run_status: str
    config_key: str
    config_label: str
    is_mixed: bool = False
    verdict: str
    verdict_label: str
    cohort_id: str | None = None
    cohort_label: str = "Sin cohorte explícita"
    reason_code: str
    reason_label: str
    evidence_url: str


class ConfigurationGroupSummaryDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    config_key: str
    config_label: str
    executor: str | None = None
    provider: str | None = None
    model: str | None = None
    is_mixed: bool = False
    total_runs: int
    plotted_count: int
    unplotted_count: int
    coverage_pct: float
    verdict_counts: dict[str, int] = Field(default_factory=dict)


class FilterOptionDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    label: str


class ConfigurationComparisonProjectionDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_days: int
    project_id: str | None = None
    config_key: str | None = None
    cohort_id: str | None = None
    ranking_allowed: bool = False
    ranking_disabled_reason: str | None = None
    points: list[ConfigurationPointDTO] = Field(default_factory=list)
    unplotted: list[UnplottedRunDTO] = Field(default_factory=list)
    groups: list[ConfigurationGroupSummaryDTO] = Field(default_factory=list)
    project_options: list[FilterOptionDTO] = Field(default_factory=list)
    config_options: list[FilterOptionDTO] = Field(default_factory=list)
    cohort_options: list[FilterOptionDTO] = Field(default_factory=list)
    coverage_limitations: list[str] = Field(default_factory=list)


class ConfigurationComparisonService:
    """Projects per-run duration, settled USD cost, and Verify verdict for configuration comparison."""

    def __init__(self, uow: Any) -> None:
        self.uow = uow

    def project(
        self,
        *,
        window_days: int = 30,
        project_id: str | None = None,
        config_key: str | None = None,
        cohort_id: str | None = None,
    ) -> ConfigurationComparisonProjectionDTO:
        if not isinstance(self.uow, RequestScopedReadUow):
            return ConfigurationComparisonService(RequestScopedReadUow(self.uow)).project(
                window_days=window_days,
                project_id=project_id,
                config_key=config_key,
                cohort_id=cohort_id,
            )

        window_days = max(1, min(int(window_days), 365))
        now = datetime.now(UTC)
        start_date = (now - timedelta(days=window_days - 1)).date()

        projects = list(getattr(self.uow.projects, "list_all", lambda: [])())
        project_labels = {
            str(_value(p, "project_id")): str(_value(p, "display_name") or _value(p, "name") or _value(p, "project_id"))
            for p in projects
            if _value(p, "project_id")
        }

        runs = list(getattr(self.uow.orchestration_runs, "list_runs", lambda: [])())
        self.uow.preload_run_telemetry(
            [str(_value(r, "run_id")) for r in runs if _value(r, "run_id")]
        )

        target_projects = sorted(
            {
                *project_labels.keys(),
                *(str(_value(r, "project_id")) for r in runs if _value(r, "project_id")),
            }
        )

        jobs_by_id: dict[str, Any] = {}
        jobs_repo = getattr(self.uow, "jobs", None)
        if jobs_repo is not None and hasattr(jobs_repo, "list_by_project"):
            for pid in target_projects:
                for job in jobs_repo.list_by_project(pid):
                    jid = str(_value(job, "job_id") or "")
                    if jid:
                        jobs_by_id[jid] = job

        reservations_by_id: dict[str, Any] = {}
        res_repo = getattr(self.uow, "budget_reservations", None)
        if res_repo is not None and hasattr(res_repo, "list_by_project"):
            for pid in target_projects:
                for res in res_repo.list_by_project(pid):
                    rid = str(_value(res, "reservation_id") or _value(res, "id") or "")
                    if rid:
                        reservations_by_id[rid] = res

        runs_by_change: dict[tuple[str, str], list[Any]] = defaultdict(list)
        for run in runs:
            pid = str(_value(run, "project_id") or "")
            cname = str(_value(run, "change_name") or "")
            if pid and cname:
                runs_by_change[(pid, cname)].append(run)

        ledger_by_run = self._index_ledger_by_run(
            target_projects=target_projects,
            runs=runs,
            reservations_by_id=reservations_by_id,
            runs_by_change=runs_by_change,
        )

        events_repo = getattr(self.uow, "orchestration_stage_events", None)

        evaluated_runs: list[dict[str, Any]] = []
        available_projects: dict[str, str] = {}
        available_configs: dict[str, str] = {}
        available_cohorts: dict[str, str] = {}

        for run in runs:
            run_id = str(_value(run, "run_id") or "")
            pid = str(_value(run, "project_id") or "")
            if not run_id or not pid:
                continue
            p_label = project_labels.get(pid, pid)
            events = (
                list(events_repo.list_by_run(run_id))
                if events_repo is not None and hasattr(events_repo, "list_by_run")
                else []
            )
            obs_dt = self._observation_timestamp(run, events)
            if obs_dt is None or obs_dt.date() < start_date:
                continue

            available_projects[pid] = p_label
            if project_id and pid != project_id:
                continue

            ledger_entries = ledger_by_run.get(run_id, [])
            active_job = jobs_by_id.get(str(_value(run, "active_job_id") or ""))
            cfg = self._effective_configuration(events, ledger_entries, active_job)
            available_configs[cfg["config_key"]] = cfg["config_label"]

            cohort = self._explicit_cohort(run)
            if cohort["cohort_id"]:
                available_cohorts[cohort["cohort_id"]] = cohort["cohort_label"]

            if config_key and cfg["config_key"] != config_key:
                continue
            if cohort_id and cohort["cohort_id"] != cohort_id:
                continue

            verdict = self._verify_verdict(events)
            duration_ms, duration_reason = self._total_duration_ms(run, events)
            cost_usd, cost_reason = self._settled_cost_usd(ledger_entries)
            run_status = self._run_status(run)
            evidence_url = self._evidence_url(run, pid, run_id)

            evaluated_runs.append(
                {
                    "run_id": run_id,
                    "project_id": pid,
                    "project_label": p_label,
                    "change_name": str(_value(run, "change_name") or ""),
                    "run_status": run_status,
                    "duration_ms": duration_ms,
                    "duration_reason": duration_reason,
                    "cost_usd": cost_usd,
                    "cost_reason": cost_reason,
                    "verdict": verdict,
                    "verdict_label": VERDICT_LABELS[verdict],
                    "cfg": cfg,
                    "cohort": cohort,
                    "observed_at": obs_dt.isoformat(),
                    "evidence_url": evidence_url,
                }
            )

        points: list[ConfigurationPointDTO] = []
        unplotted: list[UnplottedRunDTO] = []
        group_buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)

        for item in evaluated_runs:
            cfg = item["cfg"]
            cohort = item["cohort"]
            group_buckets[cfg["config_key"]].append(item)

            if item["duration_ms"] is not None and item["cost_usd"] is not None:
                cost_dec = item["cost_usd"]
                points.append(
                    ConfigurationPointDTO(
                        run_id=item["run_id"],
                        project_id=item["project_id"],
                        project_label=item["project_label"],
                        change_name=item["change_name"],
                        run_status=item["run_status"],
                        duration_minutes=round(item["duration_ms"] / 60000.0, 3),
                        cost_usd=float(cost_dec),
                        cost_usd_text=_decimal_text(cost_dec),
                        verdict=item["verdict"],
                        verdict_label=item["verdict_label"],
                        config_key=cfg["config_key"],
                        config_label=cfg["config_label"],
                        executor=cfg["executor"],
                        provider=cfg["provider"],
                        model=cfg["model"],
                        is_mixed=cfg["is_mixed"],
                        constituent_configs=cfg["constituent_configs"],
                        cohort_id=cohort["cohort_id"],
                        cohort_label=cohort["cohort_label"],
                        cohort_source=cohort["cohort_source"],
                        observed_at=item["observed_at"],
                        evidence_url=item["evidence_url"],
                    )
                )
            else:
                reason_code, reason_label = self._unplotted_reason(
                    item["duration_reason"], item["cost_reason"]
                )
                unplotted.append(
                    UnplottedRunDTO(
                        run_id=item["run_id"],
                        project_id=item["project_id"],
                        project_label=item["project_label"],
                        change_name=item["change_name"],
                        run_status=item["run_status"],
                        config_key=cfg["config_key"],
                        config_label=cfg["config_label"],
                        is_mixed=cfg["is_mixed"],
                        verdict=item["verdict"],
                        verdict_label=item["verdict_label"],
                        cohort_id=cohort["cohort_id"],
                        cohort_label=cohort["cohort_label"],
                        reason_code=reason_code,
                        reason_label=reason_label,
                        evidence_url=item["evidence_url"],
                    )
                )

        groups: list[ConfigurationGroupSummaryDTO] = []
        for ckey, items in sorted(group_buckets.items(), key=lambda pair: pair[1][0]["cfg"]["config_label"]):
            sample_cfg = items[0]["cfg"]
            plotted_items = [
                x for x in items if x["duration_ms"] is not None and x["cost_usd"] is not None
            ]
            verdict_counts = {k: 0 for k in VERDICT_LABELS}
            for x in plotted_items:
                verdict_counts[x["verdict"]] += 1
            total = len(items)
            plotted_count = len(plotted_items)
            groups.append(
                ConfigurationGroupSummaryDTO(
                    config_key=ckey,
                    config_label=sample_cfg["config_label"],
                    executor=sample_cfg["executor"],
                    provider=sample_cfg["provider"],
                    model=sample_cfg["model"],
                    is_mixed=sample_cfg["is_mixed"],
                    total_runs=total,
                    plotted_count=plotted_count,
                    unplotted_count=total - plotted_count,
                    coverage_pct=round((plotted_count / total) * 100.0, 1) if total else 0.0,
                    verdict_counts=verdict_counts,
                )
            )

        comparable_groups = [
            g
            for g in groups
            if g.plotted_count > 0 and not g.is_mixed and g.config_key != "unattributed"
        ]
        ranking_allowed = bool(cohort_id and len(comparable_groups) >= 2)
        ranking_disabled_reason = (
            None
            if ranking_allowed
            else (
                "Exploración sin cohorte común comparable: no se afirma superioridad ni ranking entre configuraciones."
                if not cohort_id
                else "Se requieren al menos dos configuraciones comparables con puntos graficados en la cohorte."
            )
        )

        return ConfigurationComparisonProjectionDTO(
            window_days=window_days,
            project_id=project_id,
            config_key=config_key,
            cohort_id=cohort_id,
            ranking_allowed=ranking_allowed,
            ranking_disabled_reason=ranking_disabled_reason,
            points=points,
            unplotted=unplotted,
            groups=groups,
            project_options=[
                FilterOptionDTO(key=k, label=v)
                for k, v in sorted(available_projects.items(), key=lambda pair: pair[1])
            ],
            config_options=[
                FilterOptionDTO(key=k, label=v)
                for k, v in sorted(available_configs.items(), key=lambda pair: pair[1])
            ],
            cohort_options=[
                FilterOptionDTO(key=k, label=v)
                for k, v in sorted(available_cohorts.items(), key=lambda pair: pair[1])
            ],
            coverage_limitations=[
                "Solo se grafican ejecuciones con duración total observada y costo liquidado único en budget_ledger; las demás permanecen en el resumen de no graficados."
            ],
        )

    def _index_ledger_by_run(
        self,
        *,
        target_projects: list[str],
        runs: list[Any],
        reservations_by_id: dict[str, Any],
        runs_by_change: dict[tuple[str, str], list[Any]],
    ) -> dict[str, list[Any]]:
        ledger_repo = getattr(self.uow, "budget_ledger", None)
        if ledger_repo is None or not hasattr(ledger_repo, "list_by_project"):
            return {}
        run_by_job_id = {
            str(_value(r, "active_job_id")): r for r in runs if _value(r, "active_job_id")
        }
        seen_keys: set[str] = set()
        by_run: dict[str, list[Any]] = defaultdict(list)

        for pid in target_projects:
            for entry in ledger_repo.list_by_project(pid):
                entry_type = str(_value(entry, "entry_type", "")).upper()
                if entry_type not in _LIQUIDATED_ENTRY_TYPES:
                    continue
                if not (_value(entry, "reservation_id") or _value(entry, "usage_identity")):
                    continue
                dedupe_key = str(
                    _value(entry, "usage_identity")
                    or _value(entry, "entry_id")
                    or _value(entry, "id")
                    or ""
                )
                if not dedupe_key or dedupe_key in seen_keys:
                    continue
                seen_keys.add(dedupe_key)

                linked_run_id: str | None = None
                res_id = _value(entry, "reservation_id")
                res = reservations_by_id.get(str(res_id)) if res_id else None
                if res is not None and _value(res, "run_id"):
                    linked_run_id = str(_value(res, "run_id"))
                if linked_run_id is None and _value(entry, "job_id"):
                    job_run = run_by_job_id.get(str(_value(entry, "job_id")))
                    if job_run is not None:
                        linked_run_id = str(_value(job_run, "run_id"))
                if linked_run_id is None and _value(entry, "change_id"):
                    candidates = runs_by_change.get(
                        (str(_value(entry, "project_id") or pid), str(_value(entry, "change_id"))),
                        [],
                    )
                    if len(candidates) == 1:
                        linked_run_id = str(_value(candidates[0], "run_id"))
                if linked_run_id:
                    by_run[linked_run_id].append(entry)
        return by_run

    @staticmethod
    def _settled_cost_usd(entries: list[Any]) -> tuple[Decimal | None, str | None]:
        total = Decimal("0")
        found = False
        for entry in entries:
            try:
                amount = Decimal(str(_value(entry, "amount_usd")))
            except Exception:
                continue
            if amount.is_finite() and amount >= 0:
                total += amount
                found = True
        if not found:
            return None, "missing_cost"
        return total, None

    @staticmethod
    def _observation_timestamp(run: Any, events: list[Any]) -> datetime | None:
        completed = [
            _utc_dt(_value(e, "created_at"))
            for e in events
            if _value(e, "event_type") == "RUN_COMPLETED"
        ]
        completed = [dt for dt in completed if dt is not None]
        if len(completed) == 1:
            return completed[0]
        return (
            _utc_dt(_value(run, "completed_at"))
            or _utc_dt(_value(run, "updated_at"))
            or _utc_dt(_value(run, "created_at"))
        )

    @staticmethod
    def _total_duration_ms(run: Any, events: list[Any]) -> tuple[int | None, str | None]:
        if _value(run, "is_active", True):
            return None, "run_active"
        start_time = _utc_dt(_value(run, "created_at"))
        if start_time is None:
            return None, "missing_duration"

        completed = [
            _utc_dt(_value(e, "created_at"))
            for e in events
            if _value(e, "event_type") == "RUN_COMPLETED"
        ]
        completed = [dt for dt in completed if dt is not None]
        terminal_time: datetime | None = completed[0] if len(completed) == 1 else None

        if terminal_time is None:
            stop_outcome = _enum_text(_value(run, "stop_outcome")).upper()
            cur_stage = _enum_text(_value(run, "current_stage")).upper()
            if stop_outcome in {"FAILED", "CANCELLED", "COMPLETED"} or cur_stage in {
                "FAILED",
                "CANCELLED",
                "COMPLETED",
            }:
                event_times = [
                    dt
                    for e in events
                    if (dt := _utc_dt(_value(e, "created_at"))) is not None
                ]
                terminal_time = _utc_dt(_value(run, "updated_at")) or (
                    max(event_times) if event_times else None
                )

        if terminal_time is None or terminal_time < start_time:
            return None, "missing_duration"
        return int((terminal_time - start_time).total_seconds() * 1000), None

    @staticmethod
    def _unplotted_reason(duration_reason: str | None, cost_reason: str | None) -> tuple[str, str]:
        if duration_reason == "run_active":
            return "run_active", "Ejecución aún activa"
        if duration_reason and cost_reason:
            return "missing_duration_and_cost", "Sin duración confiable ni costo liquidado"
        if cost_reason:
            return "missing_cost", "Sin costo liquidado verificable"
        return "missing_duration", "Sin duración total confiable"

    @staticmethod
    def _verify_verdict(events: list[Any]) -> str:
        ordered = sorted(
            events,
            key=lambda e: _utc_dt(_value(e, "created_at")) or datetime.min.replace(tzinfo=UTC),
        )
        saw_rejection = False
        latest_verdict: str | None = None

        for event in ordered:
            ev_type = str(_value(event, "event_type") or "")
            from_stage = _enum_text(_value(event, "from_stage")).upper()
            to_stage = _enum_text(_value(event, "to_stage")).upper()
            refs = _value(event, "evidence_references", {}) or {}
            claim_key = str(refs.get("claim_key") or "")
            is_verify_invocation = ":VERIFY:" in claim_key or str(refs.get("stage") or "").upper() == "VERIFY"

            if ev_type == "STAGE_TRANSITION" and from_stage == "VERIFYING" and to_stage == "IMPLEMENTING":
                saw_rejection = True
                latest_verdict = "rejected"
                continue

            if not is_verify_invocation:
                continue

            if ev_type == "STAGE_INVOCATION_COMPLETED":
                result = refs.get("result") if isinstance(refs.get("result"), dict) else {}
                findings = result.get("findings")
                status = str(refs.get("status") or "").upper()
                if status == "COMPLETE" and not findings:
                    latest_verdict = "approved_after_rework" if saw_rejection else "approved_first_pass"
                elif findings:
                    saw_rejection = True
                    latest_verdict = "rejected"
            elif ev_type == "STAGE_INVOCATION_FAILED":
                result = refs.get("result") if isinstance(refs.get("result"), dict) else {}
                findings = result.get("findings")
                summary = str(result.get("summary") or "").lower()
                if findings or "discrepan" in summary or "verify" in summary or "fail" in summary:
                    saw_rejection = True
                    latest_verdict = "rejected"

        return latest_verdict or "no_verdict"

    @staticmethod
    def _effective_configuration(
        events: list[Any], ledger_entries: list[Any], active_job: Any
    ) -> dict[str, Any]:
        executors: set[str] = set()
        provider_models: set[tuple[str, str]] = set()

        for event in events:
            if _value(event, "event_type") != "STAGE_INVOCATION_STARTED":
                continue
            refs = _value(event, "evidence_references", {}) or {}
            ex = str(refs.get("executor") or "").strip()
            if ex.lower() not in _IGNORED_IDENTITIES:
                executors.add(ex)
            prov = str(refs.get("provider_id") or refs.get("provider") or "").strip()
            mod = str(refs.get("model_id") or refs.get("model") or "").strip()
            if prov.lower() not in _IGNORED_IDENTITIES and mod.lower() not in _IGNORED_IDENTITIES:
                provider_models.add((prov, mod))

        for entry in ledger_entries:
            prov = str(_value(entry, "provider") or "").strip()
            mod = str(_value(entry, "canonical_model_identity") or "").strip()
            if prov.lower() not in _IGNORED_IDENTITIES and mod.lower() not in _IGNORED_IDENTITIES:
                provider_models.add((prov, mod))

        if not executors and active_job is not None:
            ex = str(
                _value(active_job, "current_executor")
                or _value(active_job, "implementer_role")
                or ""
            ).strip()
            if ex.lower() not in _IGNORED_IDENTITIES:
                executors.add(ex)

        distinct_models = {mod for _prov, mod in provider_models}
        constituent = [f"{prov} / {mod}" for prov, mod in sorted(provider_models)]

        if len(distinct_models) > 1 or len(provider_models) > 1:
            return {
                "config_key": "mixed",
                "config_label": "Configuración mixta",
                "executor": ", ".join(sorted(executors)) if executors else None,
                "provider": None,
                "model": None,
                "is_mixed": True,
                "constituent_configs": constituent,
            }

        if len(provider_models) == 1:
            prov, mod = next(iter(provider_models))
            ex_text = ", ".join(sorted(executors)) if executors else None
            label = f"{ex_text} · {prov} / {mod}" if ex_text else f"{prov} / {mod}"
            key = f"{ex_text or '—'}|{prov}|{mod}"
            return {
                "config_key": key,
                "config_label": label,
                "executor": ex_text,
                "provider": prov,
                "model": mod,
                "is_mixed": False,
                "constituent_configs": constituent,
            }

        return {
            "config_key": "unattributed",
            "config_label": "Configuración no identificada",
            "executor": ", ".join(sorted(executors)) if executors else None,
            "provider": None,
            "model": None,
            "is_mixed": False,
            "constituent_configs": [],
        }

    @staticmethod
    def _explicit_cohort(run: Any) -> dict[str, str | None]:
        details = _value(run, "stop_details", {}) or {}
        if not isinstance(details, dict):
            details = {}
        scenario = str(details.get("benchmark_scenario") or "").strip()
        if scenario:
            return {
                "cohort_id": f"benchmark:{scenario}",
                "cohort_label": str(details.get("cohort_label") or f"Benchmark: {scenario}"),
                "cohort_source": "benchmark_scenario",
            }
        explicit = str(details.get("work_cohort") or details.get("cohort_id") or "").strip()
        if explicit:
            return {
                "cohort_id": explicit,
                "cohort_label": str(details.get("cohort_label") or explicit),
                "cohort_source": "explicit_cohort",
            }
        return {
            "cohort_id": None,
            "cohort_label": "Sin cohorte explícita",
            "cohort_source": None,
        }

    @staticmethod
    def _run_status(run: Any) -> str:
        stop_outcome = _enum_text(_value(run, "stop_outcome")).upper()
        cur_stage = _enum_text(_value(run, "current_stage")).upper()
        if stop_outcome in {"FAILED", "CANCELLED", "COMPLETED"}:
            return stop_outcome
        if cur_stage in {"FAILED", "CANCELLED", "COMPLETED"}:
            return cur_stage
        if _value(run, "is_active", False):
            return "ACTIVE"
        return stop_outcome or cur_stage or "UNKNOWN"

    @staticmethod
    def _evidence_url(run: Any, project_id: str, run_id: str) -> str:
        details = _value(run, "stop_details", {}) or {}
        if isinstance(details, dict):
            for key in ("pr2_url", "pr1_url"):
                val = str(details.get(key) or "").strip()
                if val.startswith("http://") or val.startswith("https://"):
                    return val
        return f"/trabajo-actual?run={run_id}&project={project_id}"
