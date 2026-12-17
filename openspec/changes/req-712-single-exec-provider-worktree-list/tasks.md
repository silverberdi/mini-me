## 1. Autoridad única de proveedor de ejecución/revisión

- [x] 1.1 Agregar `effective_execution_provider()` y `effective_review_provider()` en `Project` (`src/minime/domain/models.py`).
- [x] 1.2 Sincronizar `project.implementer` y `project.reviewer` desde `agent_profiles` en `ProjectService` (`src/minime/services/project_service.py`).
- [x] 1.3 Actualizar `CapacityLifecycleService` (`src/minime/services/capacity_lifecycle_service.py`) para usar `effective_execution_provider()` y `effective_review_provider()`.

## 2. Contrato `list_by_run` en `OrchestrationWorktreeOwnershipRepository`

- [x] 2.1 Agregar `list_by_run(run_id: str)` en `OrchestrationWorktreeOwnershipRepositoryInterface` (`src/minime/domain/interfaces.py`) y `PostgresOrchestrationWorktreeOwnershipRepository` (`src/minime/db/repository.py`), y llamarlo directamente en `src/minime/services/orchestration_coordinator.py`.

## 3. Verificación enfocada

- [x] 3.1 Crear `tests/test_provider_authority_and_worktree_list.py` y ejecutar `.venv/bin/pytest tests/test_provider_authority_and_worktree_list.py tests/test_preflight_worktree_watchdog.py tests/test_post_pr1_e2e_gate.py -v`.
