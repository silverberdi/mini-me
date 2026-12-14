## Why

En proyectos con interfaz web y ambiente de pruebas (`deployment_preview`), una prueba E2E genérica (smoke) en staging puede pasar aunque la funcionalidad nueva de UI no se haya ejercitado en navegador ni conectado al workflow `e2e-staging`. Además, el cierre remoto del Issue actualmente no expone el SHA y enlace observable de `post_pr1_e2e_evidence`.

## What Changes

- Actualizar la skill canónica `minime-real-e2e-proof` (`.agent/skills/` y `.agents/skills/`) para exigir explícitamente en todo Change que modifique UI:
  1. Recorrido real desde la entrada normal de la app interactuando por la interfaz (clics/teclado), permitiendo estado determinista previo pero prohibiendo sustituir acciones de usuario por llamadas internas.
  2. Cobertura combinatoria extensa en unitarias/integración y recorridos representativos en navegador para E2E.
  3. Ejecución local pre-PR1 sobre el candidato del worktree con SHA, comando y resultado; sin simular staging cuando ese entorno aún no sirve el candidato.
  4. Conexión obligatoria del E2E al entrypoint estándar `npm run test:e2e:staging` (soportando URL de staging por variable de entorno) cuando el proyecto tenga `deployment_preview.enabled = true`, rechazando en `Verify` un smoke genérico que no cubra el cambio.
- En `NativeOrchestrationCoordinator` (`src/minime/services/orchestration_coordinator.py`), incluir en el comentario de cierre remoto del Issue (cuando exista `post_pr1_e2e_evidence`) el `check_name`, `conclusion`, `sha` verificado y `url` del check/run de staging.

## Capabilities

### New Capabilities
- `ui-e2e-staging-traceability`: Exigencia de E2E real de UI conectado a `npm run test:e2e:staging` y trazabilidad de `post_pr1_e2e_evidence` (SHA y enlace) en el cierre del Issue.

### Modified Capabilities
<!-- Ninguna spec existente cambia de contrato en este Change -->

## Impact

- `.agent/skills/minime-real-e2e-proof/SKILL.md` y `.agents/skills/minime-real-e2e-proof/SKILL.md`
- `src/minime/services/orchestration_coordinator.py`
- `tests/test_post_pr1_e2e_gate.py`
