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


def test_projection_is_idempotent_for_affected_item_source_metadata():
    payload = {
        "gate": "proposal_review",
        "question": "Pedir corrección",
        "options": ["changes_required"],
        "affected_items": [
            {
                "id": "Design Decision #2",
                "text": "Conservar trazabilidad",
                "description": "Conservar trazabilidad",
            }
        ],
        "affected_items_detail": [
            {
                "id": "Design Decision #2",
                "text": "Conservar trazabilidad",
                "description": "Conservar trazabilidad",
                "source": "Design Decision #2",
            }
        ],
    }

    projected = project_human_gate(project_human_gate(payload))

    assert projected["affected_items_detail"] == payload["affected_items_detail"]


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


def test_projection_preserves_recommendations_and_marks_option_origin():
    options = [
        {"id": "continue", "label": "Continue", "response_text": "CONTINUE"},
        {"id": "continue_with_corrections", "label_es": "Continuar con correcciones", "response_text": "CONTINUE_WITH_CORRECTIONS", "source": "system_generated"},
    ]
    payload = {
        "gate": "explore_clarification",
        "question": "Keep exploring?",
        "options": options,
        "recommended_answer": "Review the evidence first.",
        "recommended_answer_es": "Revisar primero la evidencia.",
    }

    projected = project_human_gate(payload, stage="EXPLORING")

    assert projected["options"] == options
    assert projected["recommended_answer"] == payload["recommended_answer"]
    assert projected["recommended_answer_es"] == payload["recommended_answer_es"]
    assert projected["summary_es"].startswith("El Run está detenido en la etapa Explore")
    assert projected["options_es"] == ["Continuar el workflow", "Continuar con correcciones"]
    assert projected["option_sources"] == ["native", "system_generated"]
    assert projected["option_explanations"][0]["consequence"]
    assert projected["option_explanations"][1]["source"] == "system_generated"


def test_projection_uses_stage_specific_option_effects_for_all_active_gate_families():
    gates = [
        "explore_clarification",
        "propose_clarification",
        "proposal_review_escalation",
        "proposal_correction_failed",
        "proposal_correction_no_change",
        "apply_escalation",
        "apply_gate_update",
        "apply_checkpoint_recovery",
        "physical_validation",
        "code_review_escalation",
        "pr1_merge_acknowledgement",
        "watchdog_escalation",
        "doc_closing_sync",
        "doc_closing_archive",
    ]
    projections = [
        project_human_gate(
            {"gate": gate, "options": [{"id": "continue", "label": "Continue"}]},
            stage="IMPLEMENTING",
        )
        for gate in gates
    ]

    assert all(projected["summary_es"].startswith("El Run está detenido") for projected in projections)
    assert all(projected["options_es"] == ["Continuar el workflow"] for projected in projections)
    assert all(projected["option_explanations"][0]["consequence"] for projected in projections)
    assert len({projected["option_explanations"][0]["consequence"] for projected in projections}) >= len(gates) - 1
