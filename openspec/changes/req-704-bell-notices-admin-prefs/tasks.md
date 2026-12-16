## 1. Persistencia y Servicio de Avisos Operativos (Backend)

- [x] 1.1 Agregar modelos ORM `OperationalNoticeModel` y `OperatorNotificationPreferenceModel` en `src/minime/db/models.py` y crear migración Alembic encadenada desde `req583_watchdog_default`.
- [x] 1.2 Implementar repositorios mínimos en `src/minime/db/repository.py` (y `PersistenceUnitOfWork` / `domain/interfaces.py`) para listar avisos (`created_at DESC`), contar no leídos, marcar leído (uno o todos), insertar idempotentemente por `dedupe_key` y leer/guardar preferencias por `operator_id`.
- [x] 1.3 Implementar `OperationalNoticeService` en `src/minime/services/operational_notice_service.py` para evaluar fallos definitivos de promoción a producción y paso de despliegue de Pages (ignorando saltos previstos y reintentos pendientes, preservando versiones solo si se conocen, sin pausar colas ni reabrir issues) y respetar `external_delivery_enabled` al despachar Web Push.
- [x] 1.4 Exponer en `src/minime/api/app.py` los endpoints `/api/v1/notices`, `/api/v1/notices/{notice_id}/read`, `/api/v1/notices/read-all`, `/api/v1/notices/promotion-outcomes` y `/api/v1/notifications/preferences`, y respetar `external_delivery_enabled` en `WebPushService` / dispatchers existentes.

## 2. Bandeja en Campana y Administración → Notificaciones (Frontend)

- [x] 2.1 Crear `frontend/src/app/core/notices.service.ts` y actualizar `PushNotificationService` para leer/guardar preferencias persistidas en `/api/v1/notifications/preferences` sin pedir permisos del navegador al cargar o abrir la campana.
- [x] 2.2 Reemplazar el modal Web Push de `frontend/src/app/app.component.ts` por la bandeja de avisos operativos en la campana (badge de no leídos, orden más reciente primero, marcar como leído, enlace al fallo, versiones candidata/publicada solo si existen, estado vacío claro).
- [x] 2.3 Agregar la sección **Administración → Notificaciones** en `frontend/src/app/features/admin-models/admin-models.component.ts` reutilizando `PushNotificationService` para activar/desactivar entrega externa, categorías y suscripción Web Push del dispositivo.

## 3. Verificación enfocada (Backend + UI E2E)

- [x] 3.1 Ejecutar pruebas unitarias/integración enfocadas en backend (`pytest tests/test_operational_notices.py -v`) cubriendo: preferencia por usuario sin perder historial ni reenviar al reactivar, evaluación de paso de despliegue Pages vs salto previsto, idempotencia ante reproceso y no mutación de cola/issues.
- [x] 3.2 Compilar `frontend` (`npm --prefix frontend run build`) y ejecutar prueba E2E Playwright enfocada (`npx --prefix frontend playwright test frontend/tests/e2e/notices-and-admin-notifications.spec.ts`) validando con datos sintéticos desde la UI: campana sin pedir permisos del navegador, persistencia de preferencias en Administración → Notificaciones, lectura/marcado de avisos, caso de cola vacía con fallo definitivo, reproceso idempotente y salto previsto.
