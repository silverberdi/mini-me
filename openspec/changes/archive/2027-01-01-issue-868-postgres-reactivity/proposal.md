# Proposal

## Why

Con un solo proyecto y un solo run, la aplicación ha observado agotamiento aparente del pool PostgreSQL y la PWA puede tardar 30–60 segundos en reflejar proyectos, backlog y transiciones. El cambio debe separar evidencia de checkout SQL, transacciones retenidas, esperas externas y transporte de estado, y corregir únicamente las causas demostradas sin aumentar capacidad ni sustituir el contrato PostgreSQL → LISTEN/NOTIFY → SSE → Angular.

## What Changes

- Auditar y hacer explícitos los límites de sesión, unidad de trabajo y transacción en API, worker/coordinador, scheduler, watchdog, cuotas, autenticación, SSE y listener; ningún trabajo lento externo SHALL retener una conexión SQL después de terminar su persistencia necesaria.
- Separar esos límites sin debilitar la identidad durable por solicitud/ronda/partición, la reserva, el resultado, el claim/fence y la reconciliación ya establecidos para revisiones independientes; una recuperación nunca SHALL redespachar una llamada ambigua.
- Preservar la autoridad de PostgreSQL y el wake-up post-commit existente, con reconexión y reconciliación durable ante pérdida, duplicación o agrupación de notificaciones; no crear una cola, polling global ni fuente de verdad alternativa.
- Separar lecturas de estado y proyecciones de cualquier descubrimiento remoto de GitHub, telemetría o cuota, manteniendo estados de carga/error honestos y sin bloquear el estado actual por servicios ajenos.
- Mantener las guardas de concurrencia, claims, fencing, FIFO y transacciones de comandos; liberar sesiones en éxito, fallo, timeout y cancelación y evitar bloqueos de event loop o middleware síncrono en rutas async donde la evidencia lo confirme.
- Corregir la actualización reactiva de la PWA para que proyectos, runs, barras, backlog y «Trabajo actual» converjan desde snapshots autoritativos, sin respuestas obsoletas ni comparación insuficiente por índices/IDs.
- Mantener GitHub como autoridad de solicitudes/backlog y ordenar la convergencia por identidad de proyecto/run y versión durable monotónica, diferenciando dato real de `loading`, `error` y `stale` sin usar un snapshot remoto permanente como verdad.
- Validar con instrumentación focalizada y entorno aislado: PostgreSQL real de prueba, navegador privado y worker/coordinador real con esperas controladas no facturables; medir 0, 1 y 2 proyectos independientes, reconexión y retorno legítimo Verify→Apply.
- No aumentar `pool_size`, `max_overflow`, timeout ni `max_connections`; no reiniciar producción como solución, no gastar cuota de modelos y no intervenir el run #837 activo.

## Capabilities

### New Capabilities

<!-- No new capability: this Change modifies existing durable contracts. -->

### Modified Capabilities

- `transaction-and-concurrency-contract`: delimitar transacciones, sesiones, claims y liberación segura durante trabajo externo, manteniendo serialización, retries acotados y prohibición de duplicar efectos.
- `postgres-durable-state`: hacer observable y compatible el ciclo de vida de conexiones/transactions y preservar el wake-up PostgreSQL post-commit, listener dedicado y reconciliación sin cola paralela.
- `projection-purity-and-cqs`: impedir que consultas/proyecciones retengan conexiones o dependan de GitHub/proveedores/backlog remoto para mostrar el estado durable; conservar pureza, seguridad y evidencia honesta.
- `pwa-capacity-cards-and-reactive-state`: garantizar convergencia reactiva de proyectos, runs, progreso y trabajo actual mediante SSE y snapshots autoritativos, con reconexión, anti-stale y medición de commit→NOTIFY→SSE→DOM.

## Impact

- Afecta el ciclo de vida SQLAlchemy en `src/minime/db/session.py`, `src/minime/api/app.py`, unidades de trabajo/repositorios y los boundaries del coordinador, scheduler, watchdog, listener y SSE que el diagnóstico confirme.
- Afecta `frontend/src/app/core/refresh.service.ts` y `frontend/src/app/features/dashboard/dashboard.component.ts`, además de sus modelos/proyecciones y pruebas E2E.
- Añade métricas sanitizadas de checkout/checkin, duración de transacciones, espera externa, actividad PostgreSQL, latencia API y commit→NOTIFY→SSE→DOM únicamente donde no expongan secretos ni contenido privado.
- Requiere pruebas focalizadas en PostgreSQL real de prueba, navegador privado y procesos reales; las pruebas deterministas aisladas no se presentarán como evidencia E2E.
- No cambia el tamaño/capacidad del pool, el esquema de autoridad GitHub, los perfiles/modelos, el run activo #837 ni el despliegue productivo. Las migraciones, si fueran imprescindibles, deberán ser aditivas, compatibles y validadas en entorno aislado.
- La compatibilidad con #880 es obligatoria: los cambios de boundary no pueden eliminar ni relajar reservas, intents, resultados, claims/fences, identidad de solicitud o reconciliación por ronda/partición.
