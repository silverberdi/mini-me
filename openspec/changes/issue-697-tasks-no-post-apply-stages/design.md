# Design: Issue #697

## Enfoque mínimo suficiente (KISS / §1 Contrato Rector)
En lugar de construir un parser semántico de `tasks.md` en Python (que podría violar §1 del Contrato Rector y generar falsos positivos), la corrección actúa en la fuente autoritativa del flujo:

1. **Skills canónicas (`openspec-propose`):**
   - Actualizar `.agent/skills/openspec-propose/SKILL.md` y `.agents/skills/openspec-propose/SKILL.md` añadiendo la regla de alcance de `tasks.md`: solo tareas ejecutables en `Apply`/`Verify` pre-PR; sí incluir preparación/conexión de `test:e2e:staging` y ejecución local; nunca incluir `CODE_REVIEW`, `PR1`, `POST_PR1_E2E_PENDING` ni `DOC_CLOSING`.
2. **Configuración OpenSpec del repositorio (`openspec/config.yaml`):**
   - Reforzar `rules.tasks` con la misma frontera explícita.
3. **Prompt de `PROPOSING` en `src/minime/services/orchestration_coordinator.py`:**
   - Añadir la instrucción explícita junto a la guía de pruebas/tooling en `_run_propose_stage` (alrededor de la línea 8785) para que todo proyecto gestionado por `mini me` reciba esta frontera en tiempo de ejecución.
4. **Prueba unitaria enfocada:**
   - Verificar mediante prueba en `tests/test_propose_task_scope.py` (o en la suite existente de propose) que el prompt generado para `PROPOSING` contiene la prohibición de etapas post-Apply en `tasks.md` y mantiene la preparación local/CI de `test:e2e:staging`.
