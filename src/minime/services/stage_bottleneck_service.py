"""Read-only stage bottleneck and wait breakdown projection in min-run."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from minime.services.request_scoped_read_uow import RequestScopedReadUow

CATEGORY_LABELS = {
    "effective_work": "Trabajo efectivo",
    "capacity_wait": "Espera por capacidad",
    "human_approval_wait": "Espera por aprobación humana",
    "external_rescue_wait": "Espera por rescate externo",
    "other_observed_wait": "Otras esperas observadas",
    "uncovered_span": "Lapso sin cobertura",
}

STAGE_ORDER = (
    "DISPATCH",
    "PROPOSING",
    "IMPLEMENTING",
    "VERIFYING",
    "REVIEWING",
    "AUDITING",
    "PR_PREPARATION",
    "DOC_CLOSING",
)

STAGE_LABELS = {
    "DISPATCH": "Espera de despacho",
    "PROPOSING": "Propose",
    "IMPLEMENTING": "Apply",
    "VERIFYING": "Verify",
    "REVIEWING": "Code Review",
    "AUDITING": "Audit",
    "PR_PREPARATION": "PR",
    "DOC_CLOSING": "Sync / Archive",
}


def _value(item: Any, name: str, default: Any = None) -> Any:
    return getattr(item, name, default)


def _enum_text(value: Any) -> str:
    if value is None:
        return ""
    return str(getattr(value, "value", value) or "").strip()


def _utc_dt(value: Any) -> datetime | None:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _normalize_stage(raw: Any) -> str:
    text = _enum_text(raw).upper()
    mapping = {
        "DISPATCH": "DISPATCH",
        "PROPOSE": "PROPOSING",
        "PROPOSING": "PROPOSING",
        "APPLY": "IMPLEMENTING",
        "IMPLEMENTING": "IMPLEMENTING",
        "VERIFY": "VERIFYING",
        "VERIFYING": "VERIFYING",
        "REVIEW": "REVIEWING",
        "REVIEWING": "REVIEWING",
        "PROPOSAL_REVIEW": "REVIEWING",
        "AUDIT": "AUDITING",
        "AUDITING": "AUDITING",
        "PR_PREPARATION": "PR_PREPARATION",
        "PR1": "PR_PREPARATION",
        "PR2": "DOC_CLOSING",
        "DOC_CLOSING": "DOC_CLOSING",
        "SYNC": "DOC_CLOSING",
        "ARCHIVE": "DOC_CLOSING",
    }
    return mapping.get(text, text)


def _merge_intervals(intervals: list[tuple[datetime, datetime, str]]) -> list[tuple[datetime, datetime, str]]:
    if not intervals:
        return []
    ordered = sorted(intervals, key=lambda item: (item[0], item[1]))
    merged: list[tuple[datetime, datetime, str]] = [ordered[0]]
    for start, end, source in ordered[1:]:
        prev_start, prev_end, prev_source = merged[-1]
        if start <= prev_end:
            new_end = max(prev_end, end)
            combined_source = prev_source if source in prev_source else f"{prev_source} + {source}"
            merged[-1] = (prev_start, new_end, combined_source)
        else:
            merged.append((start, end, source))
    return merged


def _subtract_intervals(
    bound_start: datetime,
    bound_end: datetime,
    covered: list[tuple[datetime, datetime]],
) -> list[tuple[datetime, datetime]]:
    if bound_end <= bound_start:
        return []
    clipped = sorted(
        (max(bound_start, s), min(bound_end, e))
        for s, e in covered
        if min(bound_end, e) > max(bound_start, s)
    )
    if not clipped:
        return [(bound_start, bound_end)]
    gaps: list[tuple[datetime, datetime]] = []
    cursor = bound_start
    for s, e in clipped:
        if s > cursor:
            gaps.append((cursor, s))
        cursor = max(cursor, e)
    if cursor < bound_end:
        gaps.append((cursor, bound_end))
    return gaps


class StageIntervalDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str
    category_label: str
    start_at: str
    end_at: str
    duration_minutes: float
    source: str


class StageRunContributionDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    project_id: str
    project_label: str
    change_name: str
    total_minutes: float
    intervals: list[StageIntervalDTO] = Field(default_factory=list)


class StageBottleneckStageDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage_key: str
    stage_label: str
    effective_work_min: float = 0.0
    capacity_wait_min: float = 0.0
    human_approval_wait_min: float = 0.0
    external_rescue_wait_min: float = 0.0
    other_observed_wait_min: float = 0.0
    uncovered_span_min: float = 0.0
    total_min: float = 0.0
    measured_run_count: int = 0
    unmeasured_run_count: int = 0
    coverage_pct: float = 0.0
    contributions: list[StageRunContributionDTO] = Field(default_factory=list)


class FilterOptionDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    label: str


class StageBottleneckProjectionDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_days: int
    project_id: str | None = None
    unit: str = "min-run"
    total_runs_in_scope: int = 0
    measured_runs: int = 0
    unmeasured_runs: int = 0
    contradictory_intervals_excluded: int = 0
    stages: list[StageBottleneckStageDTO] = Field(default_factory=list)
    project_options: list[FilterOptionDTO] = Field(default_factory=list)
    coverage_limitations: list[str] = Field(default_factory=list)


class StageBottleneckService:
    """Projects per-stage observed min-run across work and wait categories."""

    def __init__(self, uow: Any) -> None:
        self.uow = uow

    def project(
        self,
        *,
        window_days: int = 30,
        project_id: str | None = None,
    ) -> StageBottleneckProjectionDTO:
        if not isinstance(self.uow, RequestScopedReadUow):
            return StageBottleneckService(RequestScopedReadUow(self.uow)).project(
                window_days=window_days,
                project_id=project_id,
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

        events_repo = getattr(self.uow, "orchestration_stage_events", None)
        available_projects: dict[str, str] = {}

        # stage_key -> category -> float minutes
        stage_totals: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
        stage_measured_runs: dict[str, set[str]] = defaultdict(set)
        stage_unmeasured_runs: dict[str, set[str]] = defaultdict(set)
        stage_contributions: dict[str, list[StageRunContributionDTO]] = defaultdict(list)

        total_runs_in_scope = 0
        measured_run_ids: set[str] = set()
        unmeasured_run_ids: set[str] = set()
        contradictory_excluded = 0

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

            total_runs_in_scope += 1
            extracted = self._extract_run_stages(run, events)
            contradictory_excluded += extracted["contradictory_count"]

            run_has_measurement = False
            for stage_key, cat_map in extracted["intervals"].items():
                intervals_dto: list[StageIntervalDTO] = []
                run_stage_total = 0.0
                for category, raw_list in cat_map.items():
                    merged = _merge_intervals(raw_list)
                    for s_dt, e_dt, src in merged:
                        mins = round((e_dt - s_dt).total_seconds() / 60.0, 3)
                        if mins < 0:
                            continue
                        stage_totals[stage_key][category] += mins
                        run_stage_total += mins
                        intervals_dto.append(
                            StageIntervalDTO(
                                category=category,
                                category_label=CATEGORY_LABELS[category],
                                start_at=s_dt.isoformat(),
                                end_at=e_dt.isoformat(),
                                duration_minutes=mins,
                                source=src,
                            )
                        )
                if intervals_dto:
                    run_has_measurement = True
                    stage_measured_runs[stage_key].add(run_id)
                    intervals_dto.sort(key=lambda item: item.start_at)
                    stage_contributions[stage_key].append(
                        StageRunContributionDTO(
                            run_id=run_id,
                            project_id=pid,
                            project_label=p_label,
                            change_name=str(_value(run, "change_name") or ""),
                            total_minutes=round(run_stage_total, 3),
                            intervals=intervals_dto,
                        )
                    )

            for stage_key in extracted["unmeasured_stages"]:
                stage_unmeasured_runs[stage_key].add(run_id)

            if run_has_measurement:
                measured_run_ids.add(run_id)
            else:
                unmeasured_run_ids.add(run_id)

        all_stage_keys = sorted(
            set(stage_totals.keys()) | set(stage_unmeasured_runs.keys()),
            key=lambda k: (STAGE_ORDER.index(k) if k in STAGE_ORDER else 999, k),
        )

        stages_dto: list[StageBottleneckStageDTO] = []
        for skey in all_stage_keys:
            eff = round(stage_totals[skey].get("effective_work", 0.0), 3)
            cap = round(stage_totals[skey].get("capacity_wait", 0.0), 3)
            hum = round(stage_totals[skey].get("human_approval_wait", 0.0), 3)
            rescue = round(stage_totals[skey].get("external_rescue_wait", 0.0), 3)
            oth = round(stage_totals[skey].get("other_observed_wait", 0.0), 3)
            unc = round(stage_totals[skey].get("uncovered_span", 0.0), 3)
            tot = round(eff + cap + hum + rescue + oth + unc, 3)
            m_count = len(stage_measured_runs.get(skey, set()))
            u_count = len(stage_unmeasured_runs.get(skey, set()) - stage_measured_runs.get(skey, set()))
            denom = m_count + u_count
            cov = round((m_count / denom) * 100.0, 1) if denom > 0 else 0.0
            stages_dto.append(
                StageBottleneckStageDTO(
                    stage_key=skey,
                    stage_label=STAGE_LABELS.get(skey, skey),
                    effective_work_min=eff,
                    capacity_wait_min=cap,
                    human_approval_wait_min=hum,
                    external_rescue_wait_min=rescue,
                    other_observed_wait_min=oth,
                    uncovered_span_min=unc,
                    total_min=tot,
                    measured_run_count=m_count,
                    unmeasured_run_count=u_count,
                    coverage_pct=cov,
                    contributions=sorted(
                        stage_contributions.get(skey, []),
                        key=lambda c: c.total_minutes,
                        reverse=True,
                    ),
                )
            )

        return StageBottleneckProjectionDTO(
            window_days=window_days,
            project_id=project_id,
            unit="min-run",
            total_runs_in_scope=total_runs_in_scope,
            measured_runs=len(measured_run_ids),
            unmeasured_runs=len(unmeasured_run_ids),
            contradictory_intervals_excluded=contradictory_excluded,
            stages=stages_dto,
            project_options=[
                FilterOptionDTO(key=k, label=v)
                for k, v in sorted(available_projects.items(), key=lambda pair: pair[1])
            ],
            coverage_limitations=[
                "Agregados expresados en minutos-run (min-run): no equivalen a tiempo de reloj en ejecuciones paralelas.",
                "Solo se contabilizan intervalos con marca de tiempo de inicio y fin verificables; los tramos sin límites conocidos se marcan como sin medición fuera del total.",
            ],
        )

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
    def _extract_run_stages(run: Any, events: list[Any]) -> dict[str, Any]:
        ordered = sorted(
            events,
            key=lambda e: _utc_dt(_value(e, "created_at")) or datetime.min.replace(tzinfo=UTC),
        )
        # stage_key -> category -> list[(start, end, source)]
        intervals: dict[str, dict[str, list[tuple[datetime, datetime, str]]]] = defaultdict(
            lambda: defaultdict(list)
        )
        contradictory = 0
        traversed_stages: set[str] = set()
        stage_bounds: dict[str, tuple[datetime | None, datetime | None]] = {}

        # Active pairings
        inv_starts: dict[str, tuple[datetime, str]] = {}
        gate_starts: dict[str, tuple[datetime, str]] = {}
        cap_starts: dict[str, tuple[datetime, str]] = {}
        other_starts: dict[str, tuple[datetime, str]] = {}
        rescue_intervals: list[tuple[datetime, datetime, str, str]] = []
        dispatch_starts: dict[str, datetime] = {}
        orphan_resolved: dict[tuple[str, str], datetime] = {}

        current_stage_hint = _normalize_stage(_value(run, "current_stage"))
        run_created = _utc_dt(_value(run, "created_at"))
        first_transition_from_admitted: tuple[datetime, dict[str, Any]] | None = None

        for event in ordered:
            ev_type = str(_value(event, "event_type") or "")
            ts = _utc_dt(_value(event, "created_at"))
            refs = _value(event, "evidence_references", {}) or {}
            if not isinstance(refs, dict):
                refs = {}

            if ev_type == "EXTERNAL_INTERVENTION_RECORDED":
                if refs.get("classification") != "confirmed" or refs.get("origin") != "external":
                    continue
                evidence = refs.get("evidence", {})
                start = next((_utc_dt(evidence.get(key)) for key in ("rescue_started_at", "start_at", "started_at") if isinstance(evidence, dict) and evidence.get(key)), None)
                end = next((_utc_dt(evidence.get(key)) for key in ("rescue_ended_at", "end_at", "ended_at") if isinstance(evidence, dict) and evidence.get(key)), None)
                stage = _normalize_stage(refs.get("stage") or _value(event, "to_stage")) or current_stage_hint
                if start is None or end is None or end < start or not stage:
                    contradictory += 1
                else:
                    traversed_stages.add(stage)
                    rescue_intervals.append((start, end, stage, "EXTERNAL_INTERVENTION_RECORDED"))
                continue

            if ev_type == "STAGE_TRANSITION":
                from_s = _normalize_stage(_value(event, "from_stage"))
                to_s = _normalize_stage(_value(event, "to_stage"))
                if from_s == "ADMITTED" and to_s and to_s != "ADMITTED" and ts is not None:
                    if first_transition_from_admitted is None:
                        first_transition_from_admitted = (ts, refs)
                if to_s and to_s not in {"ADMITTED", "COMPLETED", "FAILED", "CANCELLED", "WAITING_CAPACITY"}:
                    traversed_stages.add(to_s)
                    current_stage_hint = to_s
                    if ts is not None:
                        b_start, b_end = stage_bounds.get(to_s, (None, None))
                        if b_start is None:
                            stage_bounds[to_s] = (ts, b_end)
                if from_s and from_s not in {"ADMITTED", "COMPLETED", "FAILED", "CANCELLED", "WAITING_CAPACITY"}:
                    traversed_stages.add(from_s)
                    if ts is not None:
                        b_start, _b_end = stage_bounds.get(from_s, (None, None))
                        stage_bounds[from_s] = (b_start, ts)

                if to_s == "WAITING_CAPACITY" and ts is not None:
                    wid = str(refs.get("wait_id") or f"cap:{from_s or current_stage_hint}")
                    cap_starts[wid] = (ts, from_s or current_stage_hint or "DISPATCH")
                elif from_s == "WAITING_CAPACITY" and ts is not None:
                    wid = str(refs.get("wait_id") or f"cap:{to_s or current_stage_hint}")
                    if wid in cap_starts:
                        s_dt, s_stage = cap_starts.pop(wid)
                        if ts < s_dt:
                            contradictory += 1
                        else:
                            intervals[s_stage]["capacity_wait"].append((s_dt, ts, "STAGE_TRANSITION(WAITING_CAPACITY)"))
                continue

            if ev_type == "STAGE_INVOCATION_STARTED":
                attempt_id = str(refs.get("attempt_id") or "")
                claim_key = str(refs.get("claim_key") or "")
                raw_stage = refs.get("stage") or (claim_key.split(":")[2] if len(claim_key.split(":")) >= 3 else "")
                skey = _normalize_stage(raw_stage) or current_stage_hint or "IMPLEMENTING"
                traversed_stages.add(skey)
                if attempt_id and ts is not None:
                    if ("inv", attempt_id) in orphan_resolved and orphan_resolved.pop(("inv", attempt_id)) < ts:
                        contradictory += 1
                    else:
                        inv_starts[attempt_id] = (ts, skey)
                continue

            if ev_type in {
                "STAGE_INVOCATION_COMPLETED",
                "STAGE_INVOCATION_FAILED",
                "STAGE_INVOCATION_HUMAN_REQUIRED",
                "STAGE_INVOCATION_ABANDONED",
            }:
                attempt_id = str(refs.get("attempt_id") or "")
                if attempt_id in inv_starts and ts is not None:
                    s_dt, skey = inv_starts.pop(attempt_id)
                    if ts < s_dt:
                        contradictory += 1
                    else:
                        intervals[skey]["effective_work"].append((s_dt, ts, ev_type))
                elif attempt_id and ts is not None:
                    orphan_resolved[("inv", attempt_id)] = ts
                continue

            if ev_type == "HUMAN_GATE_WAIT_STARTED":
                gate_id = str(refs.get("gate_id") or "")
                skey = _normalize_stage(refs.get("stage") or _value(event, "from_stage") or _value(event, "to_stage")) or current_stage_hint or "PROPOSING"
                traversed_stages.add(skey)
                if gate_id and ts is not None:
                    gate_starts[gate_id] = (ts, skey)
                continue

            if ev_type == "HUMAN_GATE_WAIT_RESOLVED":
                gate_id = str(refs.get("gate_id") or "")
                if gate_id in gate_starts and ts is not None:
                    s_dt, skey = gate_starts.pop(gate_id)
                    if ts < s_dt:
                        contradictory += 1
                    else:
                        intervals[skey]["human_approval_wait"].append((s_dt, ts, "HUMAN_GATE_WAIT"))
                # Point-in-time grant without a prior HUMAN_GATE_WAIT_STARTED is intentionally ignored.
                continue

            if ev_type == "CAPACITY_WAIT_STARTED":
                wid = str(refs.get("wait_id") or "default")
                skey = _normalize_stage(refs.get("stage")) or current_stage_hint or "DISPATCH"
                if ts is not None:
                    if ("cap", wid) in orphan_resolved and orphan_resolved.pop(("cap", wid)) < ts:
                        contradictory += 1
                    else:
                        cap_starts[wid] = (ts, skey)
                continue

            if ev_type == "CAPACITY_WAIT_RESOLVED":
                wid = str(refs.get("wait_id") or "default")
                if wid in cap_starts and ts is not None:
                    s_dt, skey = cap_starts.pop(wid)
                    if ts < s_dt:
                        contradictory += 1
                    else:
                        intervals[skey]["capacity_wait"].append((s_dt, ts, "CAPACITY_WAIT"))
                elif ts is not None:
                    orphan_resolved[("cap", wid)] = ts
                continue

            if ev_type == "OBSERVED_WAIT_STARTED":
                wid = str(refs.get("wait_id") or "default")
                skey = _normalize_stage(refs.get("stage")) or current_stage_hint or "DISPATCH"
                if ts is not None:
                    if ("other", wid) in orphan_resolved and orphan_resolved.pop(("other", wid)) < ts:
                        contradictory += 1
                    else:
                        other_starts[wid] = (ts, skey)
                continue

            if ev_type == "OBSERVED_WAIT_RESOLVED":
                wid = str(refs.get("wait_id") or "default")
                if wid in other_starts and ts is not None:
                    s_dt, skey = other_starts.pop(wid)
                    if ts < s_dt:
                        contradictory += 1
                    else:
                        intervals[skey]["other_observed_wait"].append((s_dt, ts, "OBSERVED_WAIT"))
                elif ts is not None:
                    orphan_resolved[("other", wid)] = ts
                continue

            if ev_type == "DISPATCH_WAIT_STARTED":
                wid = str(refs.get("wait_id") or "dispatch")
                if ts is not None:
                    dispatch_starts[wid] = ts
                continue

            if ev_type == "DISPATCH_WAIT_RESOLVED":
                wid = str(refs.get("wait_id") or "dispatch")
                if wid in dispatch_starts and ts is not None:
                    s_dt = dispatch_starts.pop(wid)
                    if ts < s_dt:
                        contradictory += 1
                    else:
                        cat = "capacity_wait" if refs.get("wait_category") == "capacity_wait" else "other_observed_wait"
                        intervals["DISPATCH"][cat].append((s_dt, ts, "DISPATCH_WAIT"))
                continue

        # Pre-stage dispatch wait from ADMITTED transition when no explicit DISPATCH_WAIT event was recorded
        if not intervals.get("DISPATCH") and run_created is not None and first_transition_from_admitted is not None:
            t_dt, t_refs = first_transition_from_admitted
            if t_dt < run_created:
                contradictory += 1
            elif t_dt > run_created:
                cat = "capacity_wait" if t_refs.get("wait_category") == "capacity_wait" else "other_observed_wait"
                intervals["DISPATCH"][cat].append((run_created, t_dt, "ADMITTED_TO_FIRST_STAGE"))

        for start, end, stage, source in rescue_intervals:
            intervals[stage]["external_rescue_wait"].append((start, end, source))

        # Compute uncovered_span only for stages with known valid bounds [b_start, b_end]
        unmeasured_stages: set[str] = set()
        for skey in traversed_stages:
            b_start, b_end = stage_bounds.get(skey, (None, None))
            if b_start is not None and b_end is not None:
                if b_end < b_start:
                    contradictory += 1
                    intervals.pop(skey, None)
                    unmeasured_stages.add(skey)
                    continue
                covered: list[tuple[datetime, datetime]] = []
                for cat in ("effective_work", "capacity_wait", "human_approval_wait", "external_rescue_wait", "other_observed_wait"):
                    for s_dt, e_dt, _src in intervals[skey].get(cat, []):
                        covered.append((s_dt, e_dt))
                for gap_s, gap_e in _subtract_intervals(b_start, b_end, covered):
                    intervals[skey]["uncovered_span"].append((gap_s, gap_e, "STAGE_BOUNDS_GAP"))
            elif not any(intervals[skey].values()):
                unmeasured_stages.add(skey)

        return {
            "intervals": intervals,
            "unmeasured_stages": unmeasured_stages,
            "contradictory_count": contradictory,
        }
