## Context
- `minime-real-e2e-proof` se mantiene sincronizada en `.agent/skills/minime-real-e2e-proof/SKILL.md` y `.agents/skills/minime-real-e2e-proof/SKILL.md`, y `CanonicalCapabilitiesService` la provisiona en los worktrees de todos los proyectos gestionados.
- `NativeOrchestrationCoordinator._evaluate_post_pr1_e2e_gate` ya persiste `details["post_pr1_e2e_evidence"]` con `environment`, `check_name`, `sha`, `status`, `conclusion`, `url` y `observed_at` al aprobar `POST_PR1_E2E_PENDING`.

## Goals / Non-Goals
- **Goals:**
  - Formalizar en `minime-real-e2e-proof` las 6 reglas de E2E de UI solicitadas en `#692`.
  - Extraer un helper pequeño `_format_issue_close_comment(...)` en `orchestration_coordinator.py` para evitar duplicar el comentario entre `hasattr(self.ticket_adapter, "_repo")` y la rama sin `_repo`, e incluir allí la línea de evidencia `post_pr1_e2e_evidence` cuando exista.
- **Non-Goals:**
  - No modificar workflows de proyectos externos ni añadir nuevos gates bloqueantes en la máquina de estados.

## Decisions
1. **Unificación DRY en `close_issue`:** extraer `_build_issue_closure_comment(issue_number, pr1_number, pr1_url, pr2_number, pr2_url, change_name, post_pr1_e2e_evidence)` en `NativeOrchestrationCoordinator`.
2. **Paridad de skills:** aplicar exactamente el mismo contenido en `.agent/skills/minime-real-e2e-proof/SKILL.md` y `.agents/skills/minime-real-e2e-proof/SKILL.md`.
