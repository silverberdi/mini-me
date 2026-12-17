## ADDED Requirements

### Requirement: Consulta durable de worktree ownerships por Run
`OrchestrationWorktreeOwnershipRepositoryInterface` y `PostgresOrchestrationWorktreeOwnershipRepository` SHALL implementar `list_by_run(run_id: str)` devolviendo todos los registros `OrchestrationWorktreeOwnership` asociados al `run_id`, para que `OrchestrationCoordinator` retire limpiamente worktrees previos al regresar de `POST_PR1_E2E_PENDING` a `IMPLEMENTING`.

#### Scenario: Repositorio SQLAlchemy lista ownerships del Run
- **WHEN** existen registros en `orchestration_worktree_ownerships` para un `run_id`
- **THEN** `PostgresOrchestrationWorktreeOwnershipRepository.list_by_run(run_id)` retorna exactamente los registros de ese Run y el coordinador los usa para retirar el worktree previo
