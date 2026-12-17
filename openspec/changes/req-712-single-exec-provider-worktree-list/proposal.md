## Why

En producción se observaron dos desalineaciones de contrato que bloquean la continuidad de ejecución:
1. Al cambiar el proveedor/modelo de ejecución en `agent_profiles.execution` desde la UI/API, `projects.implementer` queda desactualizado y `CapacityLifecycleService.can_execute_inflight_apply` rechaza el nuevo proveedor con `WAITING_CAPACITY`.
2. `OrchestrationCoordinator` llama `list_by_run` sobre `orchestration_worktree_ownerships` al volver de `POST_PR1_E2E_PENDING` a `IMPLEMENTING`, pero `PostgresOrchestrationWorktreeOwnershipRepository` no implementa `list_by_run`, por lo que la limpieza del worktree previo se omite en PostgreSQL real.

## What Changes

- Definir una única autoridad de proveedor de ejecución y revisión en el modelo de dominio `Project` (`effective_execution_provider()` / `effective_review_provider()` leyendo `agent_profiles` con fallback a `implementer`/`reviewer`), sincronizar `implementer`/`reviewer` al actualizar `agent_profiles` en `ProjectService` y consumir esa autoridad única desde `CapacityLifecycleService`.
- Agregar `list_by_run(run_id: str)` en `OrchestrationWorktreeOwnershipRepositoryInterface` y `PostgresOrchestrationWorktreeOwnershipRepository` para que el retiro de worktrees post-PR1 funcione sobre el repositorio PostgreSQL real sin guardas silenciosas.

## Capabilities

### Modified Capabilities
- `provider-capacity-tracking`: Usar `agent_profiles` como autoridad única del proveedor de ejecución/revisión en `CapacityLifecycleService` y mantener coherente `implementer`/`reviewer` al actualizar perfiles del proyecto.
- `worktree-lifecycle`: Completar `list_by_run(run_id)` en `OrchestrationWorktreeOwnershipRepositoryInterface` y `PostgresOrchestrationWorktreeOwnershipRepository`.

## Impact

- **Backend**: `src/minime/domain/models.py`, `src/minime/services/project_service.py`, `src/minime/services/capacity_lifecycle_service.py`, `src/minime/domain/interfaces.py`, `src/minime/db/repository.py`, `src/minime/services/orchestration_coordinator.py`.
- **Pruebas**: `tests/test_provider_authority_and_worktree_list.py` sobre repositorio SQLAlchemy real y `CapacityLifecycleService`.
