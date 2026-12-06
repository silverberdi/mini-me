"""Small, presentation-only projection for operator human gates.

The native question, options and response values are deliberately copied, never
translated or interpreted.  This module only adds bounded Spanish context so a
gate remains understandable when it crosses the API/UI boundary.
"""

from __future__ import annotations

import re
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


_GATE_LABELS = {
    "explore_clarification": "aclaración de Explore",
    "propose_clarification": "aclaración de Propose",
    "proposal_review_escalation": "revisión de propuesta",
    "proposal_correction_failed": "corrección de propuesta",
    "proposal_correction_no_change": "corrección de propuesta",
    "apply_escalation": "Apply",
    "apply_gate_update": "actualización de Apply",
    "apply_checkpoint_recovery": "recuperación de Apply",
    "physical_validation": "validación física de Apply",
    "code_review_escalation": "revisión de código",
    "pr1_merge_acknowledgement": "acuse del PR de implementación",
    "watchdog_escalation": "intervención de Watchdog",
    "doc_closing_sync": "cierre documental Sync",
    "doc_closing_archive": "cierre documental Archive",
}

_STAGE_LABELS = {
    "EXPLORING": "Explore",
    "PROPOSING": "Propose",
    "PROPOSAL_REVIEW": "revisión de propuesta",
    "IMPLEMENTING": "Apply",
    "VERIFYING": "Verify",
    "CODE_REVIEW": "revisión de código",
    "DOC_CLOSING": "cierre documental",
}


def _option_parts(option: Any) -> tuple[str, str, str]:
    if isinstance(option, dict):
        action = next(
            (_text(option.get(key)) for key in ("label_es", "label", "id", "response_text") if _text(option.get(key))),
            "",
        )
        consequence = _text(option.get("consequence") or option.get("description"))
        origin = _text(option.get("source"))
        return action, consequence, origin
    return _text(option), "", ""


def _localized_option_action(option: Any, index: int) -> str:
    if isinstance(option, dict) and _text(option.get("label_es")):
        return _text(option.get("label_es"))
    action, _, _ = _option_parts(option)
    token = action.lower().replace("-", "_").replace(" ", "_")
    known_actions = {
        "update": "Actualizar la propuesta",
        "retry": "Reintentar la etapa actual",
        "continue": "Continuar el workflow",
        "cancel": "Cancelar el Run",
        "preserve": "Conservar el Run detenido",
        "acknowledge": "Confirmar que estoy enterado",
        "i_am_aware": "Confirmar que estoy enterado",
        "changes_required": "Solicitar correcciones",
    }
    if token in known_actions:
        return known_actions[token]
    if action:
        return f"Acción disponible: {action}"
    return f"Opción {index + 1}"


def _option_consequence(gate: str, option: Any, action: str, supplied: str) -> str:
    if supplied:
        return supplied
    _, option_consequence, _ = _option_parts(option)
    if option_consequence:
        return option_consequence

    raw_action, _, _ = _option_parts(option)
    token = raw_action.lower().replace("-", "_").replace(" ", "_")
    if gate == "pr1_merge_acknowledgement":
        return "Confirma que el operador conoce el PR de implementación; la fusión sigue sujeta a la política vigente y el Issue permanece abierto hasta el cierre documental."
    if gate == "apply_checkpoint_recovery":
        if token == "preserve":
            return "Mantiene detenido el mismo Run y candidato; no autoriza repetir Apply."
        return "Autoriza guardar el estado observado y reanudar Apply una vez sobre el mismo Run y candidato, sujeto a sus validaciones."
    if gate in {"apply_escalation", "physical_validation"}:
        if token == "retry":
            return "Solicita otro ciclo de Apply para el Run y candidato actuales; se mantienen las pruebas y los límites de intentos."
        if token == "cancel":
            return "Solicita cancelar el Run actual; no aprueba, fusiona ni despliega el candidato."
        if gate == "physical_validation":
            return "Registra la respuesta para las validaciones físicas pendientes; solo la evidencia observada satisface la tarea."
        return "Entrega la respuesta al gate de Apply del candidato actual; las validaciones y límites de Apply siguen vigentes."
    if gate == "apply_gate_update":
        if "conservar" in raw_action.lower() or "preserve" in token or "detenido" in raw_action.lower():
            return "Mantiene el Run y el candidato detenidos; no inicia Update ni Apply."
        return "Entrega la respuesta al workflow nativo OpenSpec Update; Apply solo se reanuda tras una validación estricta satisfactoria."
    if gate in {"explore_clarification", "propose_clarification"}:
        workflow = "Explore" if gate == "explore_clarification" else "Propose"
        return f"Añade la respuesta como contexto al workflow nativo {workflow}; su resultado aún requiere las validaciones propias de esa etapa."
    if gate == "proposal_review_escalation":
        return "Aplica la instrucción a los hallazgos y solicita una nueva revisión independiente; no aprueba la propuesta."
    if gate in {"proposal_correction_failed", "proposal_correction_no_change"}:
        return "Entrega la instrucción al workflow nativo OpenSpec Update; luego se valida el cambio y se repite la revisión independiente."
    if gate == "code_review_escalation":
        return "Solicita corregir el candidato y volver a revisión independiente del código; no aprueba el código ni el PR."
    if gate == "doc_closing_sync":
        return "Entrega la respuesta al workflow nativo OpenSpec Sync; el resultado se verifica antes de continuar con Archive."
    if gate == "doc_closing_archive":
        return "Entrega la respuesta al workflow nativo OpenSpec Archive; esto no fusiona el PR documental ni cierra el Issue."
    if gate == "watchdog_escalation":
        return "Entrega la decisión al gate vigente de Watchdog; solo la acción técnica autorizada y su evidencia pueden reanudar el Run."
    return f"No hay evidencia del efecto concreto de «{action}» en este gate; el Run permanece detenido hasta validar la respuesta en su workflow."


def _option_projection(payload: dict[str, Any], gate: str, options: list[Any]) -> tuple[list[dict[str, str]], list[str], list[str]]:
    supplied = payload.get("option_explanations")
    supplied_rows = supplied if isinstance(supplied, list) else []
    supplied_labels = payload.get("options_es")
    valid_labels = (
        supplied_labels
        if isinstance(supplied_labels, list)
        and len(supplied_labels) == len(options)
        and all(isinstance(label, str) and label.strip() for label in supplied_labels)
        else []
    )
    global_origin = _text(payload.get("options_source"))
    explanations: list[dict[str, str]] = []
    labels: list[str] = []
    origins: list[str] = []
    for index, option in enumerate(options):
        row = supplied_rows[index] if index < len(supplied_rows) and isinstance(supplied_rows[index], dict) else {}
        _, native_consequence, native_origin = _option_parts(option)
        action = _text(row.get("action")) or _localized_option_action(option, index)
        consequence = _option_consequence(
            gate,
            option,
            action,
            _text(row.get("consequence")) or native_consequence,
        )
        origin = native_origin or _text(row.get("source")) or global_origin or "native"
        if origin not in {"native", "system_generated"}:
            origin = "system_generated" if origin.lower() in {"system", "generated", "suggested"} else "native"
        explanations.append({"action": action, "consequence": consequence, "source": origin})
        labels.append(_text(valid_labels[index]) if valid_labels else _localized_option_action(option, index))
        origins.append(origin)
    return explanations, labels, origins


def _spanish_summary(source: dict[str, Any], gate: str, stage: str) -> str:
    existing = _text(source.get("summary_es") or source.get("explanation_es"))
    if existing:
        return " ".join(existing.split())[:1000]
    stage_label = _STAGE_LABELS.get(stage, stage or "actual")
    gate_label = _GATE_LABELS.get(gate, "atención humana")
    detail = _text(source.get("description") or source.get("question_es") or source.get("question"))
    prefix = f"El Run está detenido en la etapa {stage_label} por el gate de {gate_label}."
    if detail:
        return f"{prefix} Contexto recibido: {detail}"[:1000]
    return f"{prefix} Se requiere una decisión explícita del operador."[:1000]


def _affected_items(payload: dict[str, Any], gate: str, question: str) -> list[dict[str, str]]:
    supplied = payload.get("affected_items")
    if isinstance(supplied, list) and supplied and all(isinstance(item, dict) for item in supplied):
        return supplied
    for key in ("blockers", "pending_tasks", "review_findings", "proposal_findings", "findings"):
        values = payload.get(key)
        if not isinstance(values, list) or not values:
            continue
        items: list[dict[str, str]] = []
        for index, value in enumerate(values, start=1):
            if isinstance(value, dict):
                identifier = _text(value.get("task_id") or value.get("scenario_id") or value.get("location") or value.get("id")) or f"{key}:{index}"
                description = _item_text(value) or identifier
            else:
                identifier = _text(value) or f"{key}:{index}"
                description = identifier
            items.append({"id": identifier[:200], "description": description[:1000]})
        if items:
            return items
    return [{"id": gate, "description": question[:1000]}]


def _source(item: dict[str, Any], payload: dict[str, Any]) -> str:
    for key in ("source", "source_ref", "artifact", "file", "location"):
        value = _text(item.get(key))
        if value:
            return value[:500]
    value = _text(payload.get("source") or payload.get("source_ref"))
    return value[:500]


def _resolve_items(payload: dict[str, Any], keys: tuple[str, ...]) -> list[dict[str, Any]]:
    values: list[Any] = []
    selected_key = ""
    for key in keys:
        candidate = payload.get(key)
        if isinstance(candidate, list) and candidate:
            values = candidate
            selected_key = key
            break
        if isinstance(candidate, str) and candidate.strip():
            values = [part.strip() for part in candidate.split(";") if part.strip()]
            selected_key = key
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
        if not text:
            text = "No hay texto descriptivo disponible para este elemento."
        unresolved = (
            not bool(resolved_text)
            and isinstance(raw, str)
            and selected_key in {"pending_tasks", "pending_items"}
            and bool(re.fullmatch(r"\d+(?:\.\d+)*", raw.strip()))
        )
        if unresolved:
            text = "No hay texto descriptivo disponible para este elemento."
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

    projected["summary_es"] = _spanish_summary(source, gate_value, stage_value)
    projected["stage_context_es"] = (
        f"Etapa afectada: {stage_value}." if stage_value else "La etapa afectada no está disponible en el contexto durable."
    )
    projected["candidate_context_es"] = (
        f"Candidato afectado: {candidate_sha}." if candidate_sha else
        "La identidad del candidato no está disponible en el contexto durable; el Run permanece detenido."
    )

    # Keep an earlier detailed projection when this payload crosses another
    # API boundary. The legacy affected_items field can intentionally omit
    # navigation metadata such as source, so rebuilding from it would lose
    # information on every projection pass.
    existing_affected_detail = source.get("affected_items_detail")
    affected = (
        existing_affected_detail
        if isinstance(existing_affected_detail, list) and existing_affected_detail
        else _resolve_items(source, ("affected_items", "blockers", "findings", "review_findings", "proposal_findings"))
    )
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
    projected.setdefault("affected_items_detail", affected)
    # Do not manufacture pending-work detail from review findings.  The native
    # payload may intentionally have no pending items even when a finding is
    # present; preserve that payload exactly at the API boundary.
    if "pending_items_detail" in source:
        projected["pending_items_detail"] = source["pending_items_detail"]

    options = source.get("options") if isinstance(source.get("options"), list) else []
    explanations, labels, origins = _option_projection(source, gate_value, options)
    projected["option_explanations"] = explanations
    projected["options_es"] = labels
    projected["option_sources"] = origins
    if not isinstance(source.get("affected_items"), list) or not source.get("affected_items"):
        projected["affected_items"] = _affected_items(source, gate_value, _text(source.get("question")))
    projected["human_projection_version"] = 1
    return projected
