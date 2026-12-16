## Why

Cuando un Run regresa de `POST_PR1_E2E_PENDING` a `IMPLEMENTING` y vuelve a `PR1_PENDING` con un nuevo `candidate_sha` sobre la misma rama, `create_pull_request` consulta por defecto `state="all"` y reutiliza el PR1 anterior ya fusionado (`MERGED`), provocando que `_confirm_pr_open` lo rechace en cada ciclo (`PR1 identity or remote head/base state was not confirmed.`).

## What Changes

- Parametrizar `include_closed: bool = True` en `_get_pull_request_lookup`, `get_pull_request` y `create_pull_request` de `GitHubAdapter` para permitir restringir la búsqueda a PRs abiertos (`state="open"`).
- En `NativeOrchestrationCoordinator` (`PR1_PENDING`), cuando el Run está abriendo un PR1 correctivo tras fallo post-PR1 (`post_pr1_e2e_correction_attempts > 0`), invocar `create_pull_request(..., include_closed=False)` para crear el nuevo PR abierto sin reutilizar el PR1 ya fusionado de una ronda anterior.

## Capabilities

### Modified Capabilities
- `two-phase-pr-and-closure`: Permitir abrir un nuevo PR1 correctivo tras fallo post-PR1 sin reutilizar un PR1 previo ya fusionado en la misma rama, conservando la idempotencia sobre PRs abiertos y en `doc-close`.

## Impact

- **Backend**: `src/minime/adapters/github.py`, `src/minime/services/orchestration_coordinator.py`.
- **Pruebas**: Nuevas pruebas enfocadas en `tests/test_corrective_pr1_open_lookup.py` y verificación de regresión sobre `tests/test_doc_closing_idempotency.py` y `tests/test_stage_b_fail_closed_contract.py`.
