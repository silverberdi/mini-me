# Proposal

## Why

Un Run detenido por un fallo mecánico puede permanecer en `recovery_hold` o `PAUSED` hasta que venza la observación pasiva, aunque el operador ya haya solicitado destrabarlo. El operador necesita un diagnóstico inmediato, una remediación mecánica acotada cuando la evidencia la autorice y una explicación precisa cuando el bloqueo requiere decisión humana.

## What Changes

- Añadir el diagnóstico bajo demanda en `POST /api/v1/projects/{project_id}/runs/{run_id}/watchdog/diagnose`, con evaluación forzada (`force=True`/`threshold_minutes=0`) que no espera el umbral pasivo.
- Extender la observación de Watchdog para inspeccionar en tiempo real procesos huérfanos o muertos y Runs en `recovery_hold`/`PAUSED`, manteniendo el diagnóstico ligado al Run, etapa, candidato y evidencia actuales.
- En `mechanical_remediation`, autorizar únicamente la recuperación mecánica comprobada mediante el `OperatorActionRecord` transaccional `RETRY`/`ACCEPTED`, el actor `system:watchdog_ondemand`, la autoridad canónica de recovery y `notify_scheduler_wakeup`.
- Devolver una decisión explícita y segura para bloqueos no recuperables, incluidos rechazos sustantivos de revisión o conflictos irresolubles, sin emitir reintentos sintéticos y conservando la intervención humana requerida.
- Actualizar `Trabajo Actual` para mostrar si el Run fue reanudado automáticamente o la razón específica por la que no puede reanudarse, sin afirmar éxito antes de contar con el resultado persistido.
- Cambiar el valor predeterminado canónico de `inactivity_threshold_minutes` a 3 minutos mediante modelo, repositorio y migración PostgreSQL/Alembic; conservar la semántica configurable de observación pasiva y el bypass explícito bajo demanda.
- Añadir pruebas unitarias, de API y de navegador acotadas que observen invocación, resultado, persistencia de autorización y efecto de reanudación, sin usar mocks como sustituto de la integración real.
- Retirar únicamente cualquier ruta duplicada de diagnóstico/reintento que el flujo bajo demanda sustituya, preservando el historial, los registros de intervención y la autoridad canónica de recovery.

## Capabilities

### New Capabilities

### Modified Capabilities

- `run-stall-watchdog`: añadir diagnóstico forzado, clasificación en tiempo real, remediación mecánica autorizada y umbral predeterminado de 3 minutos.
- `scheduler-and-recovery-convergence`: hacer que la autorización de retry bajo demanda y la notificación al scheduler entren por la autoridad transaccional y canónica existente.
- `operator-actions-control-plane`: registrar el retry aceptado por Watchdog como acción de operador/sistema idempotente y auditable.
- `execution-operations-dashboard`: reflejar en `Trabajo Actual` el resultado preciso del diagnóstico y la causa de una decisión humana inevitable.

## Impact

El cambio afecta el servicio y repositorio de Watchdog, el modelo y migraciones PostgreSQL/Alembic de configuración, el endpoint administrativo de diagnósticos, la persistencia de `OperatorActionRecord`, la notificación de wake-up del scheduler y el componente Angular `trabajo-actual.component.ts`. Las verificaciones se limitarán a `tests/test_watchdog_service.py`, `tests/test_admin_diagnoses_api.py`, pruebas de integración pertinentes y un escenario Playwright del flujo visible. No incluye despliegue productivo, un scheduler paralelo, nuevos proveedores ni creación autónoma de Issues.
