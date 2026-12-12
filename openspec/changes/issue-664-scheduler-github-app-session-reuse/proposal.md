## Why

El proceso `minime-scheduler` crea adaptadores GitHub nuevos en cada ciclo y vuelve a resolver la instalación y solicitar tokens aunque la credencial siga vigente. Reutilizar el registro con leases ya incorporado para la API evita esos intercambios repetidos y conserva el aislamiento de identidad entre proyectos.

## What Changes

- Reutilizar en el proceso del scheduler la abstracción `GitHubAdapterRegistry` existente para operaciones GitHub ligadas a conexiones de proyecto, con leases durante cada operación/ciclo.
- Usar conexiones `tickets` y `git_pr` configuradas para el proyecto, manteniendo sesiones separadas cuando difieran repositorio o credenciales.
- Mantener reutilización solo dentro del proceso del scheduler, aislamiento por proyecto, huella de credencial y repositorio, y separación de `environment_app` frente a `project_app`.
- Retirar sesiones obsoletas tras rotación de conexión, diferir su cierre mientras haya leases en curso y drenar/cerrar las sesiones al terminar el proceso.
- Añadir pruebas enfocadas del ciclo del scheduler para reutilización de token, expiración, aislamiento y rotación segura.

## Capabilities

### New Capabilities

### Modified Capabilities

- `github-app-runtime-identity`: extender el contrato de sesión compartida y segura del proceso API al proceso scheduler, sin compartir memoria entre procesos ni duplicar la abstracción o persistir tokens.

## Impact

- `src/minime/cli/main.py` y `src/minime/services/github_adapter_registry.py` para el ciclo de vida del scheduler y la adquisición/retiro de leases.
- `src/minime/services/orchestration_coordinator.py` solo si es necesario para inyectar separadamente las conexiones `tickets` y `git_pr` sin cambiar el flujo de orquestación.
- Pruebas enfocadas del scheduler y del registro de adaptadores GitHub. Sin cambios de API pública, esquema de PostgreSQL, persistencia de tokens, despliegue ni configuración nueva.
