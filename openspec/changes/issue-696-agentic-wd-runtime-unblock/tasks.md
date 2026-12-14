# Tasks

## 1. Skill canónica y contexto agéntico del Watchdog

- [x] 1.1 Actualizar `.agent/skills/minime-sre-unblocker/SKILL.md` y `.agents/skills/minime-sre-unblocker/SKILL.md` añadiendo criterios anti-bucle y los Playbooks D (`reanchor_post_pr1_worktree`), E (`clear_orphaned_recovery_claim`) y F (`resync_doc_close_branch`).
- [x] 1.2 Actualizar `src/minime/services/watchdog_service.py` para incluir el contexto diagnóstico acotado del Run, aceptar `playbook` `A|B|C|D|E|F|none` en `_parse_semantic_diagnosis` y propagar `playbook` en `OperatorActionRecord.parameters_json`.

## 2. Ejecución acotada al Run/worktree en el coordinador

- [x] 2.1 Implementar en `src/minime/services/orchestration_coordinator.py` (reutilizando `WorktreeManager` y ownership DB) la ejecución de Playbooks `D`, `E` y `F`, el re-anclaje limpio al devolver `POST_PR1_E2E_PENDING -> IMPLEMENTING` y la búsqueda prioritaria `state=open` en `PR1_PENDING`.
- [x] 2.2 Añadir pruebas enfocadas en `tests/test_agentic_watchdog_unblock.py` cubriendo Playbooks D, E, F y preservación de `NEEDS_HUMAN` ante `structural_improvement_required`, y ejecutar `.venv/bin/pytest tests/test_agentic_watchdog_unblock.py`.
