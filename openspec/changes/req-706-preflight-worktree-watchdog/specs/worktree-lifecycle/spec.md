## ADDED Requirements

### Requirement: Consistencia de worktree y candidato al retornar de POST_PR1_E2E_PENDING a IMPLEMENTING
Cuando un Run regrese de `POST_PR1_E2E_PENDING` a `IMPLEMENTING` tras reanclar `base_sha`, el sistema SHALL limpiar `current_candidate_sha` junto con `candidate_sha` y remover o reanclar limpiamente el worktree previo asociado al Run (incluyendo su registro de propiedad cuando exista), preservando las guardas `fail-closed` ante worktrees sucios o corruptos.

#### Scenario: Retorno limpio desde POST_PR1_E2E_PENDING a IMPLEMENTING
- **WHEN** falla el check post-PR1 y el coordinador reancla `base_sha` y devuelve el Run a `IMPLEMENTING`
- **THEN** `current_candidate_sha` queda en `None`, el worktree previo del Run se retira limpiamente si no tiene cambios sin confirmar, y el siguiente ciclo de `Apply` crea un worktree alineado con el `base_sha` reanclado sin error de `Existing request worktree HEAD does not match`
