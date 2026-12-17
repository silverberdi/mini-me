## Context

`CapacityLifecycleService` lee `project.implementer` / `project.reviewer`, mientras `ProjectService.update_project` solo muta `project.agent_profiles`. Al mismo tiempo, `OrchestrationCoordinator` invocaba `list_by_run` con `callable(getattr(..., "list_by_run", None))` sobre `PostgresOrchestrationWorktreeOwnershipRepository`, método que no existía en la interfaz ni en la implementación PostgreSQL.

## Decisions

1. **Autoridad única en `Project` (`domain/models.py`):**
   - `effective_execution_provider()` lee `agent_profiles["execution"]` (`provider_id` o `agent_id`) con fallback a `self.implementer`.
   - `effective_review_provider()` lee `agent_profiles["independent_review"]` (`provider_id` o `agent_id`) con fallback a `self.reviewer`.
   - `ProjectService` sincroniza `implementer` y `reviewer` al escribir `agent_profiles`.
   - `CapacityLifecycleService` consume `effective_execution_provider()` y `effective_review_provider()`.

2. **Contrato completo en `OrchestrationWorktreeOwnershipRepository`:**
   - Agregar `list_by_run(run_id: str)` en `OrchestrationWorktreeOwnershipRepositoryInterface` y `PostgresOrchestrationWorktreeOwnershipRepository`.
   - En `OrchestrationCoordinator`, invocar `ownership_repo.list_by_run(run.run_id)` directamente cuando `ownership_repo is not None`.
