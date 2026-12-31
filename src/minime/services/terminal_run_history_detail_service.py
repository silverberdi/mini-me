"""Read-only, run-scoped projection for terminal execution history."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any


TERMINAL_OUTCOMES = {"COMPLETED", "SUCCEEDED", "FAILED", "CANCELLED"}
WAIT_INTERVALS = {"human_gate_wait", "approval_wait", "diagnostic_wait", "watchdog_wait"}
INTERVENTION_TYPES = {
    "HUMAN_GATE_WAIT_STARTED": "human_wait",
    "HUMAN_GATE_WAIT_RESOLVED": "human_wait",
    "APPROVAL_GRANTED": "normal_approval",
    "SRE_UNBLOCKER_ATTEMPTED": "watchdog_recovery",
    "SRE_UNBLOCKER_RESOLVED": "watchdog_recovery",
    "SRE_UNBLOCKER_ESCALATED": "watchdog_recovery",
    "WATCHDOG_RECOVERY": "watchdog_recovery",
    "EXTERNAL_RESCUE_CONFIRMED": "external_rescue",
}


def _text(value: Any) -> str:
    return str(getattr(value, "value", value) or "").strip()


def _dt(value: Any) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _ms(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _iso(value: Any) -> str | None:
    timestamp = _dt(value)
    return timestamp.isoformat() if timestamp else None


class TerminalRunHistoryDetailService:
    """Compose a terminal Run detail from existing durable read repositories."""

    def __init__(self, uow: Any) -> None:
        self.uow = uow

    def project(self, project_id: str, run_id: str) -> dict[str, Any] | None:
        run = self.uow.orchestration_runs.get_by_id(run_id)
        if run is None or str(getattr(run, "project_id", "")) != project_id:
            return None
        outcome = _text(getattr(run, "stop_outcome", None))
        stage = _text(getattr(run, "current_stage", None))
        if getattr(run, "is_active", True) or (outcome not in TERMINAL_OUTCOMES and stage != "COMPLETED"):
            return None

        events = list(self.uow.orchestration_stage_events.list_by_run(run_id))
        events.sort(key=lambda item: _dt(getattr(item, "created_at", None)) or datetime.min.replace(tzinfo=UTC))
        actions_repo = getattr(self.uow, "operator_actions", None)
        actions = list(actions_repo.list_by_run(run_id)) if actions_repo and hasattr(actions_repo, "list_by_run") else []
        details = getattr(run, "stop_details", None) or {}
        interventions = self._interventions(events, actions, details)
        stages, interval_rows = self._stages(events)
        summary, time_bar = self._time_summary(run, interval_rows)
        usage = self._usage(run, details)
        return {
            "project_id": project_id,
            "run_id": run_id,
            "change_name": getattr(run, "change_name", None),
            "status": outcome or "COMPLETED",
            "terminal_at": _iso(getattr(run, "updated_at", None)),
            "data_quality": {
                "time": summary["quality"],
                "stages": "complete" if stages else "sin dato",
                "interventions": "complete" if interventions else "parcial",
                "usage": usage["quality"],
            },
            "summary": summary,
            "stages": stages,
            "interventions": interventions,
            "usage": usage,
            "time_bar": time_bar,
        }

    def _stages(self, events: list[Any]) -> tuple[list[dict[str, Any]], list[tuple[str, int, bool]]]:
        rows: dict[str, dict[str, Any]] = {}
        intervals: list[tuple[str, int, bool]] = []
        for event in events:
            refs = getattr(event, "evidence_references", None) or {}
            event_type = _text(getattr(event, "event_type", None))
            stage = _text(refs.get("stage") or getattr(event, "from_stage", None) or getattr(event, "to_stage", None))
            if not stage or stage == "COMPLETED":
                continue
            row = rows.setdefault(stage, {"stage": stage, "result": "observed", "effective_duration_ms": None,
                                          "wait_duration_ms": None, "retries": 0, "event": None, "evidence": []})
            if event_type.startswith("STAGE_INVOCATION_"):
                row["event"] = event_type
            if event_type.endswith("FAILED"):
                row["result"] = "failed"
            elif event_type.endswith("COMPLETED"):
                row["result"] = "completed"
            attempt = refs.get("attempt_id")
            if attempt and attempt not in row["evidence"]:
                row["evidence"].append(attempt)
            duration = _ms(refs.get("stage_duration_ms") or refs.get("active_machine_duration_ms"))
            wait = _ms(refs.get("wait_duration_ms") or refs.get("human_gate_wait_ms"))
            interval_type = _text(refs.get("interval_type")).lower()
            if duration is not None:
                if interval_type in WAIT_INTERVALS:
                    wait = duration
                else:
                    row["effective_duration_ms"] = (row["effective_duration_ms"] or 0) + duration
                intervals.append(("wait" if interval_type in WAIT_INTERVALS or wait == duration else "work", duration, True))
            if wait is not None:
                row["wait_duration_ms"] = (row["wait_duration_ms"] or 0) + wait
            retries = refs.get("retry_count")
            if isinstance(retries, int) and retries >= 0:
                row["retries"] = max(row["retries"], retries)
        result = []
        for row in rows.values():
            row["evidence"] = [{"reference": ref} for ref in row["evidence"]]
            result.append(row)
        return result, intervals

    def _interventions(self, events: list[Any], actions: list[Any], details: dict[str, Any]) -> list[dict[str, Any]]:
        found: dict[str, dict[str, Any]] = {}
        for event in events:
            kind = _text(getattr(event, "event_type", None))
            refs = getattr(event, "evidence_references", None) or {}
            category = INTERVENTION_TYPES.get(kind)
            if kind == "EXTERNAL_RESCUE_CONFIRMED" and not refs.get("source"):
                continue
            if category:
                identity = str(refs.get("intervention_id") or refs.get("event_identity") or getattr(event, "event_id", ""))
                found[identity] = {"category": category, "source": refs.get("source") or "orchestration_stage_events",
                                   "stage": refs.get("stage") or _text(getattr(event, "from_stage", None)),
                                   "created_at": _iso(getattr(event, "created_at", None)), "evidence": refs}
        for action in actions:
            action_type = _text(getattr(action, "action_type", None)).lower()
            if "diagnos" in action_type or "recover" in action_type:
                identity = str(getattr(action, "id", ""))
                found[identity] = {"category": "diagnostic", "source": "operator_actions",
                                   "stage": getattr(action, "resulting_stage", None),
                                   "created_at": _iso(getattr(action, "created_at", None)), "evidence": {}}
        for rescue in details.get("external_rescues", []) if isinstance(details.get("external_rescues"), list) else []:
            if isinstance(rescue, dict) and rescue.get("confirmed") and rescue.get("source"):
                identity = str(rescue.get("rescue_id") or rescue.get("source"))
                found[identity] = {"category": "external_rescue", "source": rescue["source"],
                                   "stage": rescue.get("stage"), "created_at": rescue.get("created_at"), "evidence": rescue}
        return sorted(found.values(), key=lambda item: item.get("created_at") or "")

    def _time_summary(self, run: Any, intervals: list[tuple[str, int, bool]]) -> tuple[dict[str, Any], dict[str, Any] | None]:
        start, end = _dt(getattr(run, "created_at", None)), _dt(getattr(run, "updated_at", None))
        total = int((end - start).total_seconds() * 1000) if start and end and end >= start else None
        work = sum(value for kind, value, _ in intervals if kind == "work")
        wait = sum(value for kind, value, _ in intervals if kind == "wait")
        reliable = total is not None and bool(intervals) and work + wait <= total
        residual = total - work - wait if reliable else None
        quality = "complete" if reliable else ("parcial" if total is not None or intervals else "sin dato")
        summary = {"total_duration_ms": total, "effective_duration_ms": work if intervals else None,
                   "wait_duration_ms": wait if intervals else None, "unclassified_duration_ms": residual,
                   "quality": quality}
        bar = ({"work_ms": work, "wait_ms": wait, "unclassified_ms": residual} if reliable else None)
        return summary, bar

    def _usage(self, run: Any, details: dict[str, Any]) -> dict[str, Any]:
        repo = getattr(self.uow, "budget_ledger", None)
        if repo is None or not hasattr(repo, "list_by_project"):
            return {"quality": "sin dato", "total_tokens": None, "total_cost_usd": None, "by_provider_model": []}
        linked_jobs = {str(value) for value in (details.get("job_ids") or []) if value}
        if getattr(run, "active_job_id", None):
            linked_jobs.add(str(run.active_job_id))
        # A change name is not a durable Run/usage identity.  Without an
        # explicit job link, exposing ledger rows would allow another Run of
        # the same Change to be attributed to this detail.
        if not linked_jobs:
            return {"quality": "sin dato", "total_tokens": None, "total_cost_usd": None, "by_provider_model": []}
        candidates = []
        for entry in repo.list_by_project(run.project_id):
            if str(getattr(entry, "job_id", "")) not in linked_jobs:
                continue
            candidates.append(entry)
        unique: dict[str, Any] = {}
        invalid = False
        for entry in candidates:
            identity = getattr(entry, "usage_identity", None) or getattr(entry, "entry_id", None)
            if not identity:
                invalid = True
                continue
            unique[str(identity)] = entry
        grouped: dict[tuple[str, str], dict[str, Any]] = defaultdict(lambda: {"tokens": 0, "cost_usd": Decimal("0")})
        for entry in unique.values():
            if _text(getattr(entry, "entry_type", "")).upper() not in {"SETTLEMENT", "BREACH_SETTLEMENT"}:
                invalid = True
                continue
            try:
                amount = Decimal(str(getattr(entry, "amount_usd")))
                if not amount.is_finite() or amount < 0:
                    raise ValueError
            except (ValueError, ArithmeticError):
                invalid = True
                continue
            provider, model = str(getattr(entry, "provider", "") or ""), str(getattr(entry, "canonical_model_identity", "") or "")
            if not provider or not model:
                invalid = True
                continue
            item = grouped[(provider, model)]
            item["tokens"] += int(getattr(entry, "total_tokens", 0) or 0)
            item["cost_usd"] += amount
        rows = [{"provider": key[0], "model": key[1], "tokens": value["tokens"], "cost_usd": format(value["cost_usd"], "f")}
                for key, value in sorted(grouped.items())]
        quality = "parcial" if invalid else ("complete" if rows else "sin dato")
        return {"quality": quality, "total_tokens": sum(row["tokens"] for row in rows) if rows else None,
                "total_cost_usd": format(sum((Decimal(row["cost_usd"]) for row in rows), Decimal("0")), "f") if rows else None,
                "by_provider_model": rows}
