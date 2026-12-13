## 1. Configuración de ambiente de pruebas en Proyecto (Backend y UI)

- [x] 1.1 Definir `ProjectDeploymentPreview` en `src/minime/domain/models.py` (`enabled: bool = False`, `e2e_check_name: str = "e2e-staging"`, `environment_name: str = "staging"`) y exponer `deployment_preview` opcional en `ProjectConfigurationInput` y `ProjectConfigurationPatch`.
- [x] 1.2 Actualizar `ProjectService` (`src/minime/services/project_service.py`) para persistir y devolver `deployment_preview` normalizado en creación, edición y payloads públicos de proyecto.
- [x] 1.3 Añadir el toggle de ambiente de pruebas (y campo opcional `e2e_check_name` con default `e2e-staging`) en los formularios de creación y edición de proyectos en `frontend/src/app/features/proyectos/proyectos.component.ts`.

## 2. Gate E2E post-PR1 en Orquestación

- [x] 2.1 Agregar `OrchestrationStage.POST_PR1_E2E_PENDING` en `src/minime/domain/enums.py` y asegurar su re-entrada limpia en `OrchestrationCoordinator` (y en el loop del scheduler en `src/minime/cli/main.py` si el Run espera check activo sin gate humano).
- [x] 2.2 Capturar `pr1_merge_commit_sha` al confirmar el merge de `PR1` en `OrchestrationCoordinator`; si `deployment_preview.enabled` es `False`, continuar directamente a `DOC_CLOSING`.
- [x] 2.3 Cuando `deployment_preview.enabled` es `True`, consultar `GitHubAdapter.get_check_run_status` para `pr1_merge_commit_sha` y `e2e_check_name`, registrando evidencia observable (`url`, `environment`, `sha`, `status`, `conclusion`) en `stop_details`:
  - Espera activa mientras el check esté en curso o `missing` dentro de la ventana inicial de despacho.
  - `PASS` (`success`) para el SHA exacto avanza a `DOC_CLOSING`.
  - `FAIL` verificable dentro de `max_correction_attempts` limpia los punteros de `PR1`/worktree previo, registra `pending_corrections` con la evidencia del fallo y devuelve el Run a `IMPLEMENTING` desde `main` actualizado.
  - Reintentos agotados, `missing` fuera de ventana, error de consulta o discrepancia de SHA bloquean `fail-closed` con evidencia visible, sin iniciar `PR2` ni cerrar el Issue.

## 3. Verificación acotada

- [x] 3.1 Añadir y ejecutar pruebas unitarias/integración acotadas para configuración de proyecto (`POST/PATCH /api/v1/projects`) y para los escenarios del gate E2E post-PR1 (`PASS`, `FAIL -> IMPLEMENTING`, `fail-closed`, `disabled`) en `pytest`.
- [x] 3.2 Verificar compilación y pruebas pertinentes de frontend (`npm --prefix frontend run build` o spec pertinente de Proyectos) tras los cambios en UI.
