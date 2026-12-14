# Tasks

## 1. Regla de alcance en skills y configuración OpenSpec

- [x] 1.1 Actualizar `.agent/skills/openspec-propose/SKILL.md` y `.agents/skills/openspec-propose/SKILL.md` para prohibir incluir etapas post-Apply del orquestador (`CODE_REVIEW`, `PR1`, `POST_PR1_E2E_PENDING`, `DOC_CLOSING`) en `tasks.md`, aclarando que preparar y conectar `test:e2e:staging` sí corresponde a `tasks.md`.
- [x] 1.2 Actualizar `openspec/config.yaml` (`rules.tasks`) reflejando la misma frontera de alcance en `tasks.md`.

## 2. Instrucción en `PROPOSING` y prueba enfocada

- [x] 2.1 Actualizar el prompt de `PROPOSING` en `src/minime/services/orchestration_coordinator.py` para indicar explícitamente que `tasks.md` solo debe contener tareas ejecutables y verificables antes de PR1 (sin `CODE_REVIEW`, `PR1`, `POST_PR1_E2E_PENDING` ni `DOC_CLOSING`).
- [x] 2.2 Añadir prueba unitaria enfocada en `tests/test_propose_task_scope.py` que valide el contenido del prompt de `PROPOSING` y ejecutar `.venv/bin/pytest tests/test_propose_task_scope.py`.
