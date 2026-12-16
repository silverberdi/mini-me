## 1. Adaptador GitHub y Coordinador

- [x] 1.1 Agregar `include_closed: bool = True` en `_get_pull_request_lookup`, `get_pull_request` y `create_pull_request` en `src/minime/adapters/github.py`.
- [x] 1.2 En `src/minime/services/orchestration_coordinator.py` (`PR1_PENDING`), pasar `include_closed=False` cuando `post_pr1_e2e_correction_attempts > 0` para crear un nuevo PR1 correctivo sin reutilizar PRs fusionados previos.

## 2. Verificación enfocada

- [x] 2.1 Crear `tests/test_corrective_pr1_open_lookup.py` y ejecutar `.venv/bin/pytest tests/test_corrective_pr1_open_lookup.py tests/test_doc_closing_idempotency.py tests/test_stage_b_fail_closed_contract.py -v`.
