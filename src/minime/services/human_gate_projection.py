"""Small, presentation-only projection for operator human gates.

The native question, options and response values are deliberately copied, never
translated or interpreted.  This module only adds bounded Spanish context so a
gate remains understandable when it crosses the API/UI boundary.
"""

from __future__ import annotations

from typing import Any


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _item_text(item: Any) -> str:
    if isinstance(item, str):
        return _text(item)
    if not isinstance(item, dict):
        return ""
    for key in ("text", "description", "title", "reason", "violated_requirement", "expected_correction"):
        value = _text(item.get(key))
        if value:
            return value
    return ""


def _source(item: dict[str, Any], payload: dict[str, Any]) -> str:
    for key in ("source", "source_ref", "artifact", "file", "location"):
        value = _text(item.get(key))
        if value:
            return value[:500]
    value = _text(payload.get("source") or payload.get("source_ref"))
    return value[:500]


def _resolve_items(payload: dict[str, Any], keys: tuple[str, ...]) -> list[dict[str, Any]]:
    values: list[Any] = []
    for key in keys:
        candidate = payload.get(key)
        if isinstance(candidate, list) and candidate:
            values = candidate
            break
        if isinstance(candidate, str) and candidate.strip():
            values = [part.strip() for part in candidate.split(";") if part.strip()]
            break

    # Feasibility reports often keep the complete task text in a sibling list.
    catalog: dict[str, dict[str, Any]] = {}
    for key in ("tasks", "task_feasibility", "preconditions", "review_findings", "findings"):
        for row in payload.get(key, []) if isinstance(payload.get(key), list) else []:
            if isinstance(row, dict):
                identifier = _text(row.get("task_id") or row.get("id") or row.get("scenario_id") or row.get("location"))
                if identifier:
                    catalog[identifier] = row

    result: list[dict[str, Any]] = []
    for index, raw in enumerate(values, start=1):
        row = catalog.get(_text(raw), {}) if isinstance(raw, str) else (raw if isinstance(raw, dict) else {})
        identifier = _text(row.get("task_id") or row.get("id") or row.get("scenario_id") or row.get("location")) or (_text(raw) if isinstance(raw, str) else "")
        resolved_text = _item_text(row)
        text = resolved_text or (_text(raw) if isinstance(raw, str) else "")
        if not resolved_text and isinstance(raw, str):
            text = "No hay texto descriptivo disponible para este elemento."
        if not text:
            text = "No hay texto descriptivo disponible para este elemento."
        unresolved = not bool(resolved_text) and isinstance(raw, str)
        entry: dict[str, Any] = {
            "id": identifier or f"elemento-{index}",
            "text": text[:2000],
            "description": text[:2000],
        }
        source = _source(row, payload)
        if source:
            entry["source"] = source
        if unresolved:
            entry["context_status"] = "UNRESOLVED"
            entry["diagnostic_es"] = f"No se pudo resolver el texto completo de «{identifier}» desde los artefactos del Change."
        result.append(entry)
    return result[:50]


def project_human_gate(
    payload: Any,
    *,
    gate: str | None = None,
    stage: str | None = None,
    run_id: str | None = None,
    candidate_sha: str | None = None,
    change_name: str | None = None,
) -> dict[str, Any]:
    """Return a compatible payload with safe, human-readable additions."""
    source = dict(payload) if isinstance(payload, dict) else {}
    projected = dict(source)
    gate_value = _text(gate or source.get("gate")) or "human_gate"
    stage_value = _text(stage or source.get("stage"))
    projected.setdefault("gate", gate_value)
    if stage_value:
        projected.setdefault("stage", stage_value)
    if run_id:
        projected.setdefault("run_id", run_id)
    if candidate_sha:
        projected.setdefault("candidate_sha", candidate_sha)
    if change_name:
        projected.setdefault("change_name", change_name)

    summary = _text(source.get("summary_es") or source.get("explanation_es") or source.get("description") or source.get("question_es") or source.get("question"))
    if not summary:
        summary = "El workflow está detenido y necesita una decisión humana antes de continuar."
    projected["summary_es"] = " ".join(summary.split())[:1000]
    projected["stage_context_es"] = (
        f"Etapa afectada: {stage_value}." if stage_value else "La etapa afectada no está disponible en el contexto durable."
    )
    projected["candidate_context_es"] = (
        f"Candidato afectado: {candidate_sha}." if candidate_sha else
        "La identidad del candidato no está disponible en el contexto durable; el Run permanece detenido."
    )

    affected = _resolve_items(source, ("affected_items", "blockers", "findings", "review_findings", "proposal_findings"))
    pending_keys = ("pending_items", "pending_tasks", "preconditions")
    pending = _resolve_items(source, pending_keys)
    # Keep the legacy projection byte-compatible for existing durable readers;
    # the detailed, navigable form is provided alongside it for new consumers.
    legacy_affected = source.get("affected_items")
    legacy_pending = source.get("pending_items")
    if isinstance(legacy_affected, list) and legacy_affected:
        projected["affected_items_detail"] = affected
        affected = legacy_affected
    if isinstance(legacy_pending, list) and legacy_pending:
        pending = legacy_pending
    if not affected and pending:
        affected = list(pending)
    if not pending and affected:
        pending = list(affected)
    if not affected and not pending:
        fallback = {"id": "contexto-del-gate", "text": projected["summary_es"], "description": projected["summary_es"], "context_status": "AVAILABLE"}
        affected = [fallback]
        pending = [fallback]
    projected["affected_items"] = affected
    projected["pending_items"] = pending
    projected.setdefault("affected_items_detail", _resolve_items(source, ("affected_items", "blockers", "findings", "review_findings", "proposal_findings")))
    # Do not manufacture pending-work detail from review findings.  The native
    # payload may intentionally have no pending items even when a finding is
    # present; preserve that payload exactly at the API boundary.
    if "pending_items_detail" in source:
        projected["pending_items_detail"] = source["pending_items_detail"]

    options = source.get("options") if isinstance(source.get("options"), list) else []
    explanations = source.get("option_explanations")
    if not isinstance(explanations, list) or len(explanations) != len(options):
        explanations = []
        for option in options:
            label = _item_text(option) if isinstance(option, dict) else _text(option)
            explanations.append({
                "action": label or "Respuesta nativa",
                "consequence": "La respuesta se entrega al workflow nativo; el Run conserva el estado detenido hasta que sus validaciones permitan avanzar.",
            })
    projected["option_explanations"] = explanations
    projected["human_projection_version"] = 1
    return projected
