## Why

El Dashboard y el Backlog esperan consultas remotas de GitHub junto con datos locales, y algunos recorridos vuelven a solicitar Runs o Requests; esto retrasa gráficas, cuotas y trabajo visible incluso para un solo operador. Además, crear `GitHubAdapter` por petición descarta la caché en memoria de autenticación, una respuesta aceptada a un gate puede dejar visible una pregunta ya resuelta mientras el Run reanuda su trabajo, y un gate con una sola opción determinista obliga al operador a hacer clic sin aportar una decisión real.

## What Changes

- Actualizar las señales de datos locales del Dashboard conforme responden, sin esperar la consulta remota de Requests; evitar solicitudes redundantes de Runs y Requests durante refrescos y cambios de vista, conservando la autoridad remota del Backlog.
- Resolver las operaciones GitHub de cada proyecto con la conexión configurada para su responsabilidad y reutilizar por proceso su sesión `GitHubAdapter`/autenticación. Indexar conexiones `project_app` por `(project_id, credential_fingerprint, repository_identity)` y `environment_app` por `(project_id, repository_identity)` para que Requests repetidas reutilicen tokens sin compartir sesiones entre conexiones con repositorios distintos; retirar sesiones rotadas para nuevas solicitudes y cerrar sus clientes HTTP cuando terminen las operaciones en curso.
- Alinear la aceptación y reanudación de respuestas de gates en todas las etapas: cuando el Run reanude, exponer el estado vigente sin el gate ya resuelto y retirar el panel compartido, manteniendo las preguntas que sigan pendientes.
- Auto-aplicar solo los tipos de gate permitidos por una política explícita y con una única opción determinista, registrando la resolución en la auditoría del Run y respetando los límites vigentes de intentos/escalamiento para no ciclar indefinidamente.

## Capabilities

### New Capabilities

Ninguna.

### Modified Capabilities

- `pwa-capacity-cards-and-reactive-state`: cargar por separado los datos locales y las Requests remotas, evitar fetches repetidos y reflejar inmediatamente la reanudación confirmada de un gate en las superficies compartidas.
- `github-app-runtime-identity`: conservar cachés de sesión por proceso para conexiones `project_app` y `environment_app`, resolviendo la conexión configurada y aislando credenciales por proyecto y huella.
- `openspec-orchestration-continuity`: al reanudar un Run tras aceptar una respuesta, retirar durablemente el gate resuelto o proyectar el estado de ejecución antes de que termine el trabajo en background, con continuidad idempotente; y auto-aplicar gates de una sola opción que no requieran autorización humana explícita ni entrada libre.

## Impact

Cambios acotados a `frontend/src/app/core/refresh.service.ts`, las vistas que consumen su estado, `src/minime/api/app.py`, `ProjectConnectionService`, la construcción/autenticación de `GitHubAdapter` y la transición compartida de respuesta de gate. Reutiliza las APIs, SSE, señales, almacenamiento seguro de credenciales y caché volátil existentes; no requiere un nuevo endpoint ni estado persistido. La verificación cubrirá actualizaciones independientes de cada fuente, ausencia de solicitudes duplicadas, reutilización segura de sesiones `project_app`/`environment_app` y respuesta/reanudación para gates de distintas etapas, incluida la presentación observada en navegador.
