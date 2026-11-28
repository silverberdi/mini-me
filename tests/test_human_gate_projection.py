from minime.services.human_gate_projection import project_human_gate


def test_projection_preserves_native_values_and_resolves_task_text_and_source():
    payload = {
        "gate": "proposal_feasibility",
        "question": "¿Actualizar?",
        "options": ["update", "preserve"],
        "pending_tasks": ["2.1"],
        "tasks": [{"task_id": "2.1", "text": "Validar el camino ejecutable", "source": "tasks.md#2.1"}],
    }

    projected = project_human_gate(payload, stage="PROPOSING", run_id="run-1", candidate_sha="abc", change_name="req-1")

    assert projected["question"] == payload["question"]
    assert projected["options"] == payload["options"]
    assert projected["pending_items"][0]["text"] == "Validar el camino ejecutable"
    assert projected["pending_items"][0]["source"] == "tasks.md#2.1"
    assert projected["stage_context_es"] == "Etapa afectada: PROPOSING."
    assert projected["candidate_context_es"] == "Candidato afectado: abc."
    assert len(projected["option_explanations"]) == 2


def test_projection_reports_unresolved_reference_without_approval_or_transition():
    projected = project_human_gate(
        {"gate": "verify", "question": "Falta evidencia", "options": ["retry"], "pending_tasks": ["9.9"]},
        stage="VERIFYING",
        run_id="run-2",
    )

    item = projected["pending_items"][0]
    assert item["id"] == "9.9"
    assert "No hay texto descriptivo" in item["text"]
    assert item["context_status"] == "UNRESOLVED"
    assert "No se pudo resolver" in item["diagnostic_es"]
    assert projected["options"] == ["retry"]
    assert "approved" not in projected


def test_projection_does_not_turn_review_findings_into_pending_details():
    payload = {
        "gate": "proposal_review",
        "question": "Pedir corrección",
        "options": ["changes_required"],
        "review_findings": [{"location": "design.md", "violated_requirement": "Mantener trazabilidad"}],
    }

    projected = project_human_gate(payload, stage="PROPOSAL_REVIEW")

    assert "pending_items_detail" not in projected
    assert projected["review_findings"] == payload["review_findings"]
