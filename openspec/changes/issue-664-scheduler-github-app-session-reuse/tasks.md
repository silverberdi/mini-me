## 1. Reutilización de sesiones en el scheduler

- [x] 1.1 Mantener una instancia del `GitHubAdapterRegistry` durante el proceso scheduler y cerrar su ciclo de vida junto con `SchedulerWakeupBridge` en las rutas de salida normal, `SIGTERM`/`SIGINT` y error; hacer que la señal despierte de inmediato la espera inactiva de `poll_interval`.
- [x] 1.2 Adquirir leases de las conexiones configuradas `tickets` y `git_pr` para cada operación scheduler, inyectar cada adaptador en su responsabilidad (incluidos coordinador y `WorktreeManager`) y liberar siempre los leases al completar la llamada.
- [x] 1.3 Conservar el fallo cerrado cuando falte una conexión válida; retirar sesiones de credenciales/repositorios no referenciados y permitir que las operaciones en curso concluyan antes de cerrar su cliente HTTP.

## 2. Verificación enfocada

- [x] 2.1 Añadir pruebas del ciclo scheduler que observen que ciclos consecutivos reutilizan el token vigente sin repetir la consulta de instalación ni el intercambio de token, y que un token expirado se renueva.
- [x] 2.2 Añadir pruebas enfocadas de aislamiento por proyecto, huella de credencial, repositorio y modo `environment_app`, incluyendo rotación con lease en curso y cierre del cliente al liberarlo.
- [x] 2.3 Verificar que SIGTERM/SIGINT interrumpen inmediatamente la espera inactiva y cierran ordenadamente el scheduler, además de las rutas de salida controlada; ejecutar `pytest tests/test_scheduler_github_adapter_reuse.py tests/test_project_connection_adapter_cache.py`.
- [x] 2.4 Validar los artefactos con `openspec validate issue-664-scheduler-github-app-session-reuse --strict` y resolver cualquier diagnóstico del Change.
