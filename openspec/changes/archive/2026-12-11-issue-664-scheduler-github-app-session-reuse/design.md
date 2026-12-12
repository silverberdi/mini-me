## Context

Véase `proposal.md` para la motivación y `specs/github-app-runtime-identity/spec.md` para el contrato observable. La API mantiene un `GitHubAdapterRegistry` por proceso y sus operaciones usan leases. En cambio, `scheduler_run_cmd` construye adaptadores por separado en cada iteración, y `WorktreeManager` puede crear otro adaptador cuando no recibe uno. El scheduler ya dispone del objeto `Project` con las conexiones `tickets` y `git_pr` y del `ProjectCredentialStore` usado por el registro.

## Goals / Non-Goals

**Goals:**

- Mantener una sola instancia del registro existente durante la vida del proceso scheduler.
- Enrutar las operaciones de tickets y Git/PR al adaptador de su conexión configurada y proteger su duración mediante leases.
- Reutilizar las sesiones en ciclos consecutivos, conservando la rotación y el cierre diferido que ya ofrece el registro.
- Cerrar leases, listener de wake-up y clientes del registro al finalizar ordenadamente el comando.

**Non-Goals:**

- Compartir objetos o tokens entre los procesos API y scheduler; cada proceso conserva su propia memoria.
- Añadir una segunda caché, persistencia de tokens, tablas, configuración o un proveedor GitHub nuevo.
- Cambiar la política de admisión, el ritmo de polling, el comportamiento de orquestación o los endpoints.

## Decisions

1. **Instanciar el registro existente una vez por comando scheduler.** Crear `GitHubAdapterRegistry` al entrar a `scheduler_run_cmd`, iniciar su ciclo de vida antes del loop y finalizarlo con `try/finally`. El registro permanece local a ese proceso; la API conserva su propia instancia del mismo tipo. Se descarta crear una caché/token manager paralelo porque duplicaría la política de claves, rotación y cierre.

2. **Adquirir la conexión correcta para cada responsabilidad.** En las operaciones de reconciliación de tickets, adquirir `tickets`; para el coordinador, adquirir `tickets` y `git_pr` en un `ExitStack`, pasar el adaptador `git_pr` al coordinador y a `WorktreeManager`, y pasar el adaptador `tickets` mediante `ticket_adapter`. Si ambas conexiones resuelven a la misma clave, el registro puede entregar el mismo adaptador con leases independientes; si difieren, permanecen separadas. No usar `GitHubAdapter()` como fallback cuando una conexión configurada falte o no pueda adquirirse: se conserva el fallo cerrado.

3. **Usar el ámbito del ciclo como ámbito del lease del coordinador.** Mantener ambos leases mientras la llamada del coordinador esté ejecutando operaciones GitHub y liberarlos al salir, incluso ante excepción. Las lecturas breves previas, como reconciliar un Issue cerrado, usan un lease temporal de tickets. Así, una rotación puede retirar la clave de nuevas adquisiciones, pero el cliente solo se cierra después de que termine cualquier llamada en curso.

4. **Cerrar recursos en el límite del proceso.** Capturar `SIGTERM` y `SIGINT` como solicitud de apagado ordenado para que systemd no termine el proceso antes de la limpieza. El handler establece el evento de apagado y despierta explícitamente `SchedulerWakeupBridge.wait`, que de otro modo podría dormir todo `poll_interval`; el loop revalida el evento antes de iniciar otro ciclo. Si la señal llega durante un ciclo, este termina y no se programa otra espera. El bloque `finally` detiene el bridge y llama `close_all()` al registro, que rechaza nuevas adquisiciones, espera leases pendientes y cierra los clientes restantes. La salida por señal, `--max-iterations` o excepción converge en la misma limpieza. Una terminación forzada que no permita ejecutar `finally` queda limitada a la liberación de recursos que realiza el sistema operativo.

## Risks / Trade-offs

- [Retener leases durante una operación larga retrasa el cierre de una credencial rotada] → El registro ya impide nuevas adquisiciones de entradas retiradas y cierra al liberar el último lease; acotar el lease exactamente a la llamada del coordinador y comprobar drenaje en pruebas.
- [Pasar solo un adaptador podría hacer que tickets herede credenciales/repositorio de Git/PR] → Mantener inyección explícita de `ticket_adapter` y verificar conexiones distintas en pruebas enfocadas del scheduler.
- [Un cierre excepcional podría omitir limpieza si recursos se crean antes de instalar el `try/finally`] → Crear el registro y el bridge dentro del ámbito protegido y probar la ruta de salida e interrupción.

## Migration Plan

No hay migración de datos ni despliegue definido por este Change. El proceso scheduler adopta el registro ya utilizado por API; un rollback restaura el ciclo anterior sin cambios en PostgreSQL o en las credenciales configuradas. No se añade ni persiste material de autenticación.
