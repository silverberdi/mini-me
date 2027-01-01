"""Deterministic, ledger-backed temporal telemetry for the operations dashboard."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Iterable

from pydantic import BaseModel, ConfigDict, Field, model_validator

from minime.services.request_scoped_read_uow import RequestScopedReadUow


def _value(item: Any, name: str, default: Any = None) -> Any:
    return getattr(item, name, default)


def _timestamp(value: Any) -> datetime | None:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class TemporalTelemetryPointDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timestamp: str
    value: float
    source_timestamps: list[str] = Field(min_length=1)
    quality: str = "verified"
    source_coverage: str = "complete"
    measure_id: str | None = None
    category_values: dict[str, float] = Field(default_factory=dict)
    autonomy_outcomes: dict[str, int] = Field(default_factory=dict)
    actor_breakdown: dict[str, int] = Field(default_factory=dict)
    external_rescue_count: int = 0
    eligible_run_count: int = 0
    eligible_stage_count: int = 0
    autonomous_stage_count: int = 0

    @model_validator(mode="after")
    def require_verifiable_observation(self) -> "TemporalTelemetryPointDTO":
        if not self.timestamp.strip() or not self.source_timestamps:
            raise ValueError("temporal telemetry points require timestamp and source")
        return self


class TemporalTelemetrySeriesDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    series_id: str
    label: str
    measure_id: str | None = None
    units: str | None = None
    project_id: str | None = None
    color: str
    points: list[TemporalTelemetryPointDTO] = Field(default_factory=list)
    no_data: bool = False


class TemporalTelemetryProjectionDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dimension: str
    window_days: int
    granularity: str
    axis: list[str] = Field(default_factory=list)
    series: list[TemporalTelemetrySeriesDTO] = Field(default_factory=list)
    no_data: bool = True
    units: str
    excluded: dict[str, int] = Field(default_factory=dict)
    coverage_limitations: list[str] = Field(default_factory=list)
    comparable_since: str | None = None


class TemporalMultiseriesTelemetryService:
    """Projects durable run, interval and settlement facts into one read model."""

    DIMENSIONS = {"autonomy", "time", "cost"}
    COLORS = ("#f8fafc", "#38bdf8", "#a78bfa", "#34d399", "#fbbf24", "#fb7185")

    def __init__(self, uow: Any) -> None:
        self.uow = uow

    def project(
        self,
        dimension: str = "autonomy",
        window_days: int = 30,
        granularity: str | None = None,
    ) -> TemporalTelemetryProjectionDTO:
        if dimension not in self.DIMENSIONS:
            raise ValueError(f"unsupported temporal telemetry dimension: {dimension}")
        if not isinstance(self.uow, RequestScopedReadUow):
            return TemporalMultiseriesTelemetryService(RequestScopedReadUow(self.uow)).project(
                dimension=dimension, window_days=window_days, granularity=granularity
            )
        window_days = max(1, min(int(window_days), 90))
        granularity = granularity or ("daily" if window_days <= 30 else "weekly")
        if granularity not in {"daily", "weekly"}:
            raise ValueError("granularity must be daily or weekly")

        now = datetime.now(UTC)
        start = (now - timedelta(days=window_days - 1)).date()
        projects = list(getattr(self.uow.projects, "list_all", lambda: [])())
        project_ids = [str(_value(p, "project_id")) for p in projects if _value(p, "project_id")]
        runs = list(getattr(self.uow.orchestration_runs, "list_runs", lambda: [])())
        self.uow.preload_run_telemetry(
            [str(_value(run, "run_id")) for run in runs if _value(run, "run_id")]
        )
        known_project_ids = set(project_ids)
        for run in runs:
            project_id = _value(run, "project_id")
            if project_id and str(project_id) not in known_project_ids:
                project_ids.append(str(project_id))
                known_project_ids.add(str(project_id))
        if dimension == "time":
            return self._project_time(projects, project_ids, runs, window_days, granularity, now, start)
        observations: dict[str, dict[str, list[tuple[datetime, float, list[str], int, int, int]]]] = defaultdict(lambda: defaultdict(list))
        outcome_observations: dict[str, dict[str, dict[str, int]]] = defaultdict(
            lambda: defaultdict(lambda: defaultdict(int))
        )
        excluded: dict[str, int] = defaultdict(int)
        for run in runs:
            observation_time = (
                _timestamp(_value(run, "completed_at"))
                or _timestamp(_value(run, "updated_at"))
                or _timestamp(_value(run, "created_at"))
            )
            if observation_time is None or observation_time.date() < start:
                continue
            observed = self._observation(run, dimension)
            if observed is None:
                excluded["unverified_or_incomplete"] += 1
                continue
            timestamp, value, sources, excluded_waits, outcome, evidence = observed
            if excluded_waits:
                excluded["human_gate_wait_intervals"] += excluded_waits
            bucket = self._bucket(timestamp, granularity)
            observations[str(_value(run, "project_id"))][bucket].append(
                        (timestamp, value, sources, evidence["eligible_stages"], evidence["autonomous_stages"], 1)
            )
            if outcome:
                for outcome_name, count in outcome.items():
                    outcome_observations[str(_value(run, "project_id"))][bucket][outcome_name] += count

        axis = self._axis(start, now.date(), granularity)
        series: list[TemporalTelemetrySeriesDTO] = []
        for index, project_id in enumerate(project_ids):
            points = self._points(
                observations.get(project_id, {}),
                axis,
                percentage=dimension == "autonomy",
                aggregate="sum" if dimension == "cost" else "average",
                outcomes=outcome_observations.get(project_id, {}),
            )
            if dimension == "autonomy":
                points = [point.model_copy(update={"quality": "partial", "source_coverage": "internal_run_linked_only"}) for point in points]
            series.append(TemporalTelemetrySeriesDTO(
                series_id=f"project:{project_id}",
                label=self._project_label(projects, project_id),
                project_id=project_id,
                color=self.COLORS[(index + 1) % len(self.COLORS)],
                points=points,
                no_data=not bool(points),
            ))

        global_points: list[TemporalTelemetryPointDTO] = []
        for bucket in axis:
            values = [
                item for project in observations.values() for item in project.get(bucket, [])
            ]
            if values:
                outcomes: dict[str, int] = defaultdict(int)
                for project in outcome_observations.values():
                    for outcome, count in project.get(bucket, {}).items():
                        outcomes[outcome] += count
                global_points.append(
                    self._point(
                        bucket, values, percentage=dimension == "autonomy",
                        aggregate="sum" if dimension == "cost" else "average",
                        outcomes=outcomes,
                    )
                )
        series.insert(0, TemporalTelemetrySeriesDTO(
            series_id="global",
            label="Global (Todos los proyectos)",
            color=self.COLORS[0],
            points=([point.model_copy(update={"quality": "partial", "source_coverage": "internal_run_linked_only"}) for point in global_points] if dimension == "autonomy" else global_points),
            no_data=not bool(global_points),
        ))
        return TemporalTelemetryProjectionDTO(
            dimension=dimension,
            window_days=window_days,
            granularity=granularity,
            axis=axis,
            series=series,
            no_data=not bool(global_points),
            units={"autonomy": "%", "time": "min", "cost": "USD"}[dimension],
            excluded=dict(excluded),
            coverage_limitations=(
                ["Solo se contabilizan intervenciones registradas en fuentes internas vinculadas al Run; la ayuda externa no registrada no puede descartarse."]
                if dimension == "autonomy" else []
            ),
            comparable_since=min(
                (_iso(item[0]) for scoped in observations.values() for bucket_values in scoped.values() for item in bucket_values),
                default=None,
            ),
        )

    def _observation(
        self, run: Any, dimension: str
    ) -> tuple[datetime, float, list[str], int, dict[str, int] | None, dict[str, int]] | None:
        timestamp = _timestamp(_value(run, "completed_at")) or _timestamp(_value(run, "updated_at")) or _timestamp(_value(run, "created_at"))
        if timestamp is None:
            return None
        if dimension == "autonomy":
            if _value(run, "is_active", True):
                return None
            stage = _value(_value(run, "current_stage"), "value", _value(run, "current_stage"))
            outcome = _value(_value(run, "stop_outcome"), "value", _value(run, "stop_outcome"))
            if str(stage).upper() != "COMPLETED" and str(outcome).upper() != "COMPLETED":
                return None
            events_repo = getattr(self.uow, "orchestration_stage_events", None)
            events = (
                list(events_repo.list_by_run(_value(run, "run_id")))
                if events_repo and hasattr(events_repo, "list_by_run") else []
            )
            details = _value(run, "stop_details", {}) or {}
            resolved_gates = details.get("resolved_human_gates")
            if not events:
                return None
            if resolved_gates is None:
                has_run_evidence = bool(
                    details.get("pr1_url")
                    or details.get("pr2_url")
                    or details.get("test_evidence")
                    or details.get("complexity")
                    or details.get("apply_limits")
                )
                if not has_run_evidence:
                    return None
                resolved_gates = []
            elif not isinstance(resolved_gates, list):
                return None
            actions_repo = getattr(self.uow, "operator_actions", None)
            actions = (
                list(actions_repo.list_by_run(_value(run, "run_id")))
                if actions_repo and hasattr(actions_repo, "list_by_run") else []
            )
            classification = self._classify_stages(events, resolved_gates, actions)
            if classification is None:
                return None
            autonomous, total, outcomes = classification
            source_times = [
                _iso(_timestamp(_value(event, "created_at")) or timestamp) for event in events
            ]
            return (
                timestamp,
                max(0.0, min(1.0, autonomous / total)),
                source_times,
                0,
                outcomes,
                {"eligible_stages": total, "autonomous_stages": autonomous},
            )
        amount = self._liquidated_cost(run)
        if amount is None:
            return None
        return timestamp, float(amount), [_iso(timestamp)], 0, None, {"eligible_stages": 0, "autonomous_stages": 0}

    @staticmethod
    def _classify_stages(events: list[Any], resolved_gates: Any, actions: list[Any]) -> tuple[int, int, dict[str, int]] | None:
        if not isinstance(resolved_gates, list):
            return None
        stage_events: dict[str, list[Any]] = defaultdict(list)
        external_rescues: dict[str, set[str]] = defaultdict(set)
        external_attempts: dict[str, int] = defaultdict(int)
        external_actors: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for event in events:
            event_type = str(_value(event, "event_type", ""))
            refs = _value(event, "evidence_references", {}) or {}
            if event_type == "EXTERNAL_INTERVENTION_RECORDED":
                stage = str(refs.get("stage") or _value(_value(event, "to_stage"), "value", _value(event, "to_stage", ""))).upper()
                if refs.get("classification") == "confirmed" and refs.get("origin") == "external":
                    external_rescues[stage].add(str(refs.get("idempotency_id")))
                    external_actors[stage][str(_value(event, "actor", "unknown"))] += 1
                else:
                    external_attempts[stage] += 1
                continue
            if event_type in {"SRE_UNBLOCKER_ATTEMPTED", "SRE_UNBLOCKER_RESOLVED", "SRE_UNBLOCKER_ESCALATED", "RUN_COMPLETED", "HUMAN_GATE_WAIT_STARTED", "HUMAN_GATE_WAIT_RESOLVED"}:
                continue
            stage = str(_value(_value(event, "from_stage"), "value", _value(event, "from_stage")) or _value(_value(event, "to_stage"), "value", _value(event, "to_stage", ""))).upper()
            if stage == "COMPLETED":
                continue
            if stage:
                stage_events[stage].append(event)
        if not stage_events:
            return None
        if any(str(_value(event, "event_type", "")) in {"SRE_UNBLOCKER_ESCALATED", "INTERVENTION_AMBIGUOUS"} for event in events):
            return None
        sre_attempts: dict[str, set[str]] = defaultdict(set)
        sre_resolved: dict[str, set[str]] = defaultdict(set)
        for event in events:
            kind = str(_value(event, "event_type", ""))
            refs = _value(event, "evidence_references", {}) or {}
            stage = str(refs.get("stage") or _value(_value(event, "from_stage"), "value", _value(event, "from_stage", ""))).upper()
            key_parts = str(_value(event, "transition_key", "") or "").split(":")
            identity = str(refs.get("intervention_id") or refs.get("event_identity") or (key_parts[-2] if len(key_parts) > 2 and key_parts[-1] in {"attempted", "resolved", "escalated"} else key_parts[-1] if len(key_parts) > 1 else ""))
            if stage and identity and kind == "SRE_UNBLOCKER_ATTEMPTED":
                sre_attempts[stage].add(identity)
            elif stage and identity and kind == "SRE_UNBLOCKER_RESOLVED" and str(refs.get("status", "RESOLVED")).upper() in {"RESOLVED", "SUCCESS", "COMPLETED"}:
                sre_resolved[stage].add(identity)
        recovered_stages = {stage for stage, ids in sre_resolved.items() if ids and ids.issubset(sre_attempts.get(stage, set()))}
        if any(ids != sre_resolved.get(stage, set()) for stage, ids in sre_attempts.items()) or any(ids != sre_attempts.get(stage, set()) for stage, ids in sre_resolved.items()):
            return None
        governance_stages = {
            str(item.get("stage") or item.get("gate_stage") or "").upper()
            for item in resolved_gates
            if isinstance(item, dict) and TemporalMultiseriesTelemetryService._is_governance_gate(item)
        }
        if any(TemporalMultiseriesTelemetryService._is_governance_gate(item) and not (item.get("stage") or item.get("gate_stage")) for item in resolved_gates if isinstance(item, dict)):
            if len(stage_events) != 1:
                return None
            governance_stages.add(next(iter(stage_events)))
        if any(not isinstance(item, dict) or not TemporalMultiseriesTelemetryService._gate_is_conclusive(item) for item in resolved_gates):
            return None
        technical_actions = [
            action for action in actions
            if not TemporalMultiseriesTelemetryService._is_governance_action(action)
            and not str(_value(action, "actor_identity", "")).startswith("system:")
        ]
        action_stages = {
            str(_value(action, "precondition_stage", "") or _value(action, "resulting_stage", "")).upper()
            for action in technical_actions
        }
        action_stages.discard("")
        action_stages.update(
            str(item.get("stage") or item.get("gate_stage") or "").upper()
            for item in resolved_gates
            if isinstance(item, dict) and not TemporalMultiseriesTelemetryService._is_governance_gate(item)
        )
        action_stages.discard("")
        if resolved_gates and any(
            isinstance(item, dict)
            and not TemporalMultiseriesTelemetryService._is_governance_gate(item)
            and not (item.get("stage") or item.get("gate_stage"))
            for item in resolved_gates
        ):
            human_stages = {
                stage for stage, stage_items in stage_events.items()
                if str(_value(stage_items[-1], "event_type", "")) == "STAGE_INVOCATION_HUMAN_REQUIRED"
            }
            if len(human_stages) == 1:
                action_stages.update(human_stages)
            elif len(stage_events) != 1:
                return None
            else:
                action_stages.add(next(iter(stage_events)))
        autonomous = 0
        eligible = 0
        outcomes: dict[str, int] = defaultdict(int)
        for stage, stage_items in stage_events.items():
            latest = max(stage_items, key=lambda item: _timestamp(_value(item, "created_at")) or datetime.min.replace(tzinfo=UTC))
            latest_type = str(_value(latest, "event_type", ""))
            latest_status = str((_value(latest, "evidence_references", {}) or {}).get("status", "")).upper()
            if latest_status == "AMBIGUOUS" or latest_type == "INTERVENTION_AMBIGUOUS":
                return None
            if stage in governance_stages:
                outcomes["governance_authorization"] += 1
                continue
            eligible += 1
            if external_rescues.get(stage):
                outcomes["external_rescue"] += len(external_rescues[stage])
                for actor, count in external_actors[stage].items():
                    outcomes[f"external_rescue_actor:{actor}"] += count
                continue
            if external_attempts.get(stage):
                outcomes["external_rescue_attempt"] += external_attempts[stage]
            if stage in action_stages or latest_type == "STAGE_INVOCATION_HUMAN_REQUIRED":
                outcomes["operator_needed"] += 1
                continue
            if latest_type in {"STAGE_INVOCATION_FAILED", "STAGE_INVOCATION_ABANDONED"} or latest_status == "FAILED":
                outcomes["technical_block"] += 1
                continue
            if latest_type != "STAGE_INVOCATION_COMPLETED" or latest_status not in {"COMPLETE", "COMPLETED", "SUCCESS"}:
                return None
            autonomous += 1
            if stage in recovered_stages:
                # Preserve the Dashboard's established public contract.  The
                # source of the recovery remains represented by the event
                # ledger, but the autonomy outcome key is intentionally stable.
                outcomes["autonomous_recovery"] += 1
            else:
                outcomes["no_intervention"] += 1
        return (autonomous, eligible, outcomes) if eligible else None

    @staticmethod
    def _gate_is_conclusive(gate: dict[str, Any]) -> bool:
        return bool(gate.get("gate_id") or gate.get("id")) and bool(
            gate.get("response") or gate.get("decision") or gate.get("status") in {"RESOLVED", "COMPLETED"}
        )

    @staticmethod
    def _is_governance_gate(gate: dict[str, Any]) -> bool:
        value = " ".join(str(gate.get(key, "")) for key in ("gate", "kind", "category", "type", "reason", "stage")).lower()
        return any(term in value for term in ("governance", "scope", "authorization", "authorisation", "proposal"))

    @staticmethod
    def _is_governance_action(action: Any) -> bool:
        value = " ".join(str(_value(action, key, "")) for key in ("precondition_gate", "resulting_gate", "summary")) .lower()
        return any(term in value for term in ("governance", "scope", "authorization", "authorisation", "proposal"))

    def run_time_measurements(
        self, run: Any, *, window_start: datetime | None = None, window_end: datetime | None = None
    ) -> dict[str, Any]:
        """Return canonical Run time measures only when their persisted evidence is complete."""
        events_repo = getattr(self.uow, "orchestration_stage_events", None)
        events = list(events_repo.list_by_run(_value(run, "run_id"))) if events_repo and hasattr(events_repo, "list_by_run") else []
        completed = [event for event in events if _value(event, "event_type") == "RUN_COMPLETED"]
        start_time = _timestamp(_value(run, "created_at"))
        terminal_time = _timestamp(_value(completed[0], "created_at")) if len(completed) == 1 else None
        if _value(run, "is_active", True) or not start_time or not terminal_time or terminal_time < start_time:
            return {}
        result: dict[str, Any] = {
            "total_elapsed_ms": int((terminal_time-start_time).total_seconds()*1000),
            "completed_at": terminal_time,
            "start_at": start_time,
            "effective_work_ms": None,
            "observed_wait_ms": None,
            "human_gate_wait_ms": 0,
            "effective_work_sources": [],
            "observed_wait_sources": [],
            "external_rescue_wait_ms": None,
            "external_rescue_sources": [],
            "external_rescue_count": 0,
            "external_rescue_coverage": "no_data",
            "coverage_quality": "partial_internal_sources",
        }
        invocations: dict[str, Any] = {}
        terminals: dict[str, Any] = {}
        for event in events:
            refs = _value(event, "evidence_references", {}) or {}
            attempt = str(refs.get("attempt_id") or "")
            if not attempt:
                continue
            if _value(event, "event_type") == "STAGE_INVOCATION_STARTED":
                invocations[attempt] = event
            elif _value(event, "event_type") in {"STAGE_INVOCATION_COMPLETED", "STAGE_INVOCATION_FAILED", "STAGE_INVOCATION_HUMAN_REQUIRED", "STAGE_INVOCATION_ABANDONED"}:
                terminals[attempt] = event
        work_ms = 0
        work_complete = bool(invocations)
        work_sources: list[str] = []
        for attempt in invocations:
            invocation = invocations[attempt]
            terminal = terminals.get(attempt)
            refs = _value(terminal, "evidence_references", {}) or {} if terminal else {}
            if not terminal or _value(terminal, "event_type") != "STAGE_INVOCATION_COMPLETED" or refs.get("status") != "COMPLETE" or not isinstance(refs.get("duration_ms"), (int, float)):
                work_complete = False
                break
            work_ms += max(0, int(refs["duration_ms"]))
            invocation_time = _timestamp(_value(invocation, "created_at"))
            terminal_time_for_attempt = _timestamp(_value(terminal, "created_at"))
            work_sources.extend(_iso(item) for item in (invocation_time, terminal_time_for_attempt) if item)
        if work_complete:
            result["effective_work_ms"] = work_ms
            result["effective_work_sources"] = work_sources
        gate_starts: dict[str, Any] = {}
        gate_ends: dict[str, Any] = {}
        for event in events:
            refs = _value(event, "evidence_references", {}) or {}
            gate_id = str(refs.get("gate_id") or "")
            if not gate_id:
                continue
            if _value(event, "event_type") == "HUMAN_GATE_WAIT_STARTED":
                gate_starts[gate_id] = event
            elif _value(event, "event_type") == "HUMAN_GATE_WAIT_RESOLVED":
                gate_ends[gate_id] = event
        wait_ms = 0
        wait_complete = True
        for gate_id, event in gate_starts.items():
            end = gate_ends.get(gate_id)
            start_at = _timestamp(_value(event, "created_at"))
            end_at = _timestamp(_value(end, "created_at")) if end else None
            if not start_at or not end_at or end_at < start_at:
                wait_complete = False
                break
            wait_ms += int((end_at-start_at).total_seconds()*1000)
            result["observed_wait_sources"].extend([_iso(start_at), _iso(end_at)])
        if wait_complete:
            result["observed_wait_ms"] = wait_ms
            result["human_gate_wait_ms"] = wait_ms
        rescue_intervals, rescue_count, rescue_coverage = self._external_rescue_intervals(
            events, lower_bound=window_start, upper_bound=window_end
        )
        result["external_rescue_count"] = rescue_count
        result["external_rescue_coverage"] = rescue_coverage
        if rescue_intervals:
            result["external_rescue_wait_ms"] = int(sum((end - start).total_seconds() * 1000 for start, end in rescue_intervals))
            result["external_rescue_sources"] = [_iso(item) for interval in rescue_intervals for item in interval]
        return result

    @staticmethod
    def _external_rescue_intervals(
        events: list[Any], *, lower_bound: datetime | None = None, upper_bound: datetime | None = None
    ) -> tuple[list[tuple[datetime, datetime]], int, str]:
        """Read explicit interval evidence from confirmed external ledger events only."""
        intervals: list[tuple[datetime, datetime]] = []
        confirmed_count = 0
        incomplete = False
        for event in events:
            refs = _value(event, "evidence_references", {}) or {}
            if (_value(event, "event_type") != "EXTERNAL_INTERVENTION_RECORDED"
                    or refs.get("classification") != "confirmed"
                    or refs.get("origin") != "external"):
                continue
            confirmed_count += 1
            evidence = refs.get("evidence", {})
            if not isinstance(evidence, dict):
                incomplete = True
                continue
            start = next((_timestamp(evidence.get(key)) for key in ("rescue_started_at", "start_at", "started_at") if evidence.get(key)), None)
            end = next((_timestamp(evidence.get(key)) for key in ("rescue_ended_at", "end_at", "ended_at") if evidence.get(key)), None)
            if start is None or end is None or end < start:
                incomplete = True
                continue
            if lower_bound is not None:
                start = max(start, lower_bound)
            if upper_bound is not None:
                end = min(end, upper_bound)
            if end <= start:
                continue
            intervals.append((start, end))
        if not intervals:
            return [], confirmed_count, "incomplete" if incomplete else "no_data"
        intervals.sort()
        merged: list[tuple[datetime, datetime]] = [intervals[0]]
        for start, end in intervals[1:]:
            previous_start, previous_end = merged[-1]
            if start <= previous_end:
                merged[-1] = (previous_start, max(previous_end, end))
            else:
                merged.append((start, end))
        return merged, confirmed_count, "incomplete" if incomplete else "complete"

    def _project_time(self, projects: list[Any], project_ids: list[str], runs: list[Any], window_days: int, granularity: str, now: datetime, start: Any) -> TemporalTelemetryProjectionDTO:
        measures = (
            ("effective_work", "Trabajo efectivo", "min"),
            ("total_elapsed", "Tiempo total transcurrido", "min"),
            ("observed_wait", "Espera observada", "min"),
            ("external_rescue_wait", "Espera por rescate externo", "min"),
        )
        values: dict[tuple[str, str, str], list[tuple[datetime, float, list[str], int, int, int]]] = defaultdict(list)
        excluded: dict[str, int] = defaultdict(int)
        for run in runs:
            project_id = str(_value(run, "project_id") or "")
            measurement = self.run_time_measurements(
                run,
                window_start=datetime(start.year, start.month, start.day, tzinfo=UTC),
                window_end=now,
            )
            if not measurement:
                excluded["duracion_total_sin_cierre_verificado"] += 1
                continue
            terminal_time = measurement["completed_at"]
            if terminal_time.date() < start:
                excluded["duracion_total_incompleta"] += 1
                continue
            bucket = self._bucket(terminal_time, granularity)
            source = [_iso(measurement["start_at"]), _iso(terminal_time)]
            values[(project_id, "total_elapsed", bucket)].append((terminal_time, measurement["total_elapsed_ms"]/60000, source, 0, 0, 1))
            if measurement["effective_work_ms"] is not None:
                values[(project_id, "effective_work", bucket)].append((terminal_time, measurement["effective_work_ms"]/60000, measurement["effective_work_sources"], 0, 0, 1))
            else:
                excluded["trabajo_efectivo_sin_cobertura_completa"] += 1
            if measurement["observed_wait_ms"] is not None:
                values[(project_id, "observed_wait", bucket)].append((terminal_time, measurement["observed_wait_ms"]/60000, measurement["observed_wait_sources"] or [_iso(terminal_time)], 0, 0, 1))
            else:
                excluded["espera_observada_sin_intervalos_completos"] += 1
            if measurement["external_rescue_wait_ms"] is not None:
                values[(project_id, "external_rescue_wait", bucket)].append((terminal_time, measurement["external_rescue_wait_ms"]/60000, measurement["external_rescue_sources"], 0, 0, 1))
            elif measurement["external_rescue_coverage"] == "incomplete":
                excluded["rescate_externo_sin_intervalo_completo"] += 1

        axis = self._axis(start, now.date(), granularity)
        series: list[TemporalTelemetrySeriesDTO] = []
        for measure_index, (measure_id, label, unit) in enumerate(measures):
            measure_scopes: list[TemporalTelemetrySeriesDTO] = []
            for index, project_id in enumerate(project_ids):
                data = {bucket: points for (pid, mid, bucket), points in values.items() if pid == project_id and mid == measure_id}
                points = [point.model_copy(update={"quality": "partial", "source_coverage": "internal_run_linked_only", "measure_id": measure_id, "category_values": ({"human_gate_wait": point.value} if measure_id == "observed_wait" else {"external_rescue_wait": point.value} if measure_id == "external_rescue_wait" else {})}) for point in self._points(data, axis)]
                measure_scopes.append(TemporalTelemetrySeriesDTO(series_id=f"project:{project_id}:{measure_id}", label=f"{self._project_label(projects, project_id)} · {label}", project_id=project_id, color=self.COLORS[(index*len(measures)+measure_index+1)%len(self.COLORS)], measure_id=measure_id, units=unit, points=points, no_data=not bool(points)))
            global_values = {bucket: [item for (pid, mid, b), items in values.items() if mid == measure_id and b == bucket for item in items] for bucket in axis}
            global_values = {bucket: items for bucket, items in global_values.items() if items}
            global_points = [point.model_copy(update={"quality": "partial", "source_coverage": "internal_run_linked_only", "measure_id": measure_id, "category_values": ({"human_gate_wait": point.value} if measure_id == "observed_wait" else {"external_rescue_wait": point.value} if measure_id == "external_rescue_wait" else {})}) for point in self._points(global_values, axis)]
            measure_scopes.insert(0, TemporalTelemetrySeriesDTO(series_id=f"global:{measure_id}", label=f"Global · {label}", color=self.COLORS[measure_index%len(self.COLORS)], measure_id=measure_id, units=unit, points=global_points, no_data=not bool(global_points)))
            series.extend(measure_scopes)
        return TemporalTelemetryProjectionDTO(dimension="time", window_days=window_days, granularity=granularity, axis=axis, series=series, no_data=not any(item.points for item in series), units="min", excluded=dict(excluded), coverage_limitations=["Solo se contabilizan intervalos observados en fuentes internas vinculadas al Run; las esperas o ayudas externas no registradas no pueden descartarse."], comparable_since=min((_iso(item[0]) for items in values.values() for item in items), default=None))


    def _liquidated_cost(self, run: Any) -> Decimal | None:
        repo = getattr(self.uow, "budget_ledger", None)
        entries = list(repo.list_by_project(_value(run, "project_id"))) if repo and hasattr(repo, "list_by_project") else []
        total = Decimal("0")
        found = False
        seen_keys: set[str] = set()
        for entry in entries:
            if _value(entry, "change_id") != _value(run, "change_name") and _value(entry, "job_id") != _value(run, "active_job_id"):
                continue
            entry_type = str(_value(entry, "entry_type", "")).upper()
            if entry_type not in {"SETTLEMENT", "BREACH_SETTLEMENT"}:
                continue
            if not (_value(entry, "reservation_id") or _value(entry, "usage_identity")):
                continue
            dedupe_key = str(_value(entry, "usage_identity") or _value(entry, "entry_id") or _value(entry, "id") or "")
            if dedupe_key and dedupe_key in seen_keys:
                continue
            try:
                amount = Decimal(str(_value(entry, "amount_usd")))
            except Exception:
                continue
            if amount.is_finite() and amount >= 0:
                if dedupe_key:
                    seen_keys.add(dedupe_key)
                total += amount
                found = True
        return total if found else None

    @staticmethod
    def _bucket(timestamp: datetime, granularity: str) -> str:
        day = timestamp.date()
        if granularity == "daily":
            return day.isoformat()
        return (day - timedelta(days=day.weekday())).isoformat()

    def _axis(self, start: Any, end: Any, granularity: str) -> list[str]:
        current = start
        if granularity == "weekly":
            current -= timedelta(days=current.weekday())
        result: list[str] = []
        while current <= end:
            result.append(current.isoformat())
            current += timedelta(days=1 if granularity == "daily" else 7)
        return result

    @staticmethod
    def _points(
        values: dict[str, list[tuple[datetime, float, list[str], int, int, int]]],
        axis: list[str],
        *,
        percentage: bool = False,
        aggregate: str = "average",
        outcomes: dict[str, dict[str, int]] | None = None,
    ) -> list[TemporalTelemetryPointDTO]:
        return [
                TemporalMultiseriesTelemetryService._point(
                    bucket, values[bucket], percentage=percentage,
                    aggregate=aggregate,
                    outcomes=(outcomes or {}).get(bucket, {}),
            )
            for bucket in axis
            if bucket in values
        ]

    @staticmethod
    def _point(
        bucket: str,
        values: list[tuple[datetime, float, list[str], int, int, int]],
        *,
        percentage: bool = False,
        aggregate: str = "average",
        outcomes: dict[str, int] | None = None,
    ) -> TemporalTelemetryPointDTO:
        if aggregate == "sum":
            metric_value = round(float(sum(Decimal(str(value)) for _, value, _, _, _, _ in values)), 6)
        else:
            average = sum(value for _, value, _, _, _, _ in values) / len(values)
            if percentage:
                average *= 100
            metric_value = round(average, 3)
        actor_breakdown = {
            key.removeprefix("external_rescue_actor:"): count
            for key, count in (outcomes or {}).items()
            if key.startswith("external_rescue_actor:")
        }
        autonomy_outcomes = {
            key: count
            for key, count in (outcomes or {}).items()
            if not key.startswith("external_rescue_actor:")
        }
        return TemporalTelemetryPointDTO(
            timestamp=bucket,
            value=metric_value,
            source_timestamps=sorted(
                {source for _, _, sources, _, _, _ in values for source in sources}
            ),
            autonomy_outcomes=autonomy_outcomes,
            actor_breakdown=actor_breakdown,
            external_rescue_count=autonomy_outcomes.get("external_rescue", 0),
            eligible_run_count=sum(item[5] for item in values),
            eligible_stage_count=sum(item[3] for item in values),
            autonomous_stage_count=sum(item[4] for item in values),
        )

    @staticmethod
    def _project_label(projects: Iterable[Any], project_id: str) -> str:
        for project in projects:
            if str(_value(project, "project_id")) == project_id:
                return str(_value(project, "display_name") or _value(project, "name") or project_id)
        return project_id


# Keep the long class name typo-free at the call site while preserving a small
# compatibility alias for early consumers of the service.
TemporalTelemetryService = TemporalMultiseriesTelemetryService


def _iso(timestamp: datetime) -> str:
    return timestamp.astimezone(UTC).isoformat()
