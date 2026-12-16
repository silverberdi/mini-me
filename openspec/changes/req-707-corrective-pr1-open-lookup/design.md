## Context

`GitHubAdapter._get_pull_request_lookup` consulta `("open", "all")` para soportar la detección de PRs ya fusionados (p. ej. en `doc-close-*`). Sin embargo, `create_pull_request` reutiliza `existing.data.get("merged") or existing.data.get("state") == "closed"` incluso cuando `head_sha` cambió tras un ciclo correctivo de `POST_PR1_E2E_PENDING`.

## Decisions

1. **Parámetro explícito `include_closed: bool = True` en `GitHubAdapter`:**
   - `_get_pull_request_lookup(repository, branch, base, include_closed=True)` solo consulta `"open"` cuando `include_closed=False`.
   - `get_pull_request(..., include_closed=True)` y `create_pull_request(..., include_closed=True)` propagan ese parámetro, preservando intacto el comportamiento por defecto para `doc-close` y demás llamadores.
2. **Uso en `PR1_PENDING` (`orchestration_coordinator.py`):**
   - Al abrir PR1 en `PR1_PENDING`, el coordinador pasa siempre `include_closed=False` sin acoplarse a contadores de `stop_details`, garantizando que ningún PR previo cerrado/fusionado bloquee un PR1 nuevo.
