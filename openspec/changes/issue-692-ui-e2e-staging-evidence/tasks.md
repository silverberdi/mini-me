## 1. Actualizar skill canónica de evidencia E2E

- [x] 1.1 Actualizar `.agent/skills/minime-real-e2e-proof/SKILL.md` y `.agents/skills/minime-real-e2e-proof/SKILL.md` con las reglas obligatorias para Changes de UI (recorrido normal desde UI sin sustituir acciones del usuario por llamadas internas, alcance proporcional, ejecución local pre-PR1 sin simular staging, conexión a `npm run test:e2e:staging` cuando `deployment_preview` esté activo, y registro de SHA + resultado).

## 2. Trazabilidad de `post_pr1_e2e_evidence` en cierre de Issue

- [x] 2.1 Añadir el helper `_build_issue_closure_comment` en `src/minime/services/orchestration_coordinator.py` para eliminar la duplicación de la llamada `close_issue` e incluir `check_name`, `conclusion`, `sha` y `url` de `stop_details["post_pr1_e2e_evidence"]` cuando exista.

## 3. Verificación acotada

- [x] 3.1 Añadir/actualizar pruebas en `tests/test_post_pr1_e2e_gate.py` verificando que el comentario de cierre incluye `post_pr1_e2e_evidence` (SHA, check y URL) cuando está presente y conserva el formato base cuando no hay `deployment_preview`.
- [x] 3.2 Ejecutar `pytest tests/test_post_pr1_e2e_gate.py` y `openspec validate --change "issue-692-ui-e2e-staging-evidence" --strict`.
