## Context

La cabecera actual (`frontend/src/app/app.component.ts`) enlaza el icono `🔔` a `showPushModal`, mezclando la supervisión operativa con la suscripción Web Push y la edición de categorías. Por otro lado, `WebPushService` filtra categorías por dispositivo (`PushSubscriptionModel`) pero no existe una preferencia global persistida por operador ni una bandeja persistente de avisos operativos en PostgreSQL.

## Goals / Non-Goals

**Goals:**
- Persistir avisos operativos en PostgreSQL (`operational_notices`) con unicidad idempotente (`dedupe_key`) y estado de lectura (`read_at`).
- Persistir preferencias de entrega externa por usuario (`operator_notification_preferences`: `external_delivery_enabled`, `human_required`, `terminal_outcomes`, `stage_transitions`) independientes de si el dispositivo tiene suscripción Web Push activa.
- Evaluar de forma pura e idempotente resultados de promoción a producción (incluyendo paso de despliegue de Pages) sin pausar colas, reabrir issues ni alterar mecanismos de despliegue o reintentos.
- Reemplazar el modal de la campana por la bandeja de avisos y reubicar el panel de preferencias y Web Push en **Administración → Notificaciones**.

**Non-Goals:**
- Implementar nuevos canales externos (Slack, email, webhooks salientes) o nuevos reintentos de GitHub Pages.
- Modificar el flujo de despliegue de proyectos o ejecutar despliegues públicos durante pruebas.

## Decisions

1. **Modelo de datos mínimo (PostgreSQL + Alembic):**
   - `operator_notification_preferences`: PK `operator_id` (`String`), `external_delivery_enabled` (`Boolean`, default `True`), `human_required` (`Boolean`, default `True`), `terminal_outcomes` (`Boolean`, default `True`), `stage_transitions` (`Boolean`, default `True`), `updated_at`.
   - `operational_notices`: `id` (`String`), `dedupe_key` (`String`, `unique=True`), `notice_type` (`String`), `project_id` (`String`), `issue_number` (`Integer`, nullable), `run_id` (`String`, nullable), `title` (`String`), `message` (`Text`), `status` (`String`), `failure_url` (`String`, nullable), `candidate_version` (`String`, nullable), `published_version` (`String`, nullable), `read_at` (`DateTime`, nullable), `created_at` (`DateTime`).
   - Se usa migración Alembic encadenada desde `req583_watchdog_default`.

2. **Servicio cohesivo `OperationalNoticeService` (SRP):**
   - `evaluate_promotion_outcome(...)`: verifica si es un salto previsto (`planned_skip` o paso de despliegue `skipped`/`neutral` donde no correspondía publicar) -> no registra nada; si aún quedan reintentos (`retries_exhausted is False`) -> no registra nada; si falló de forma definitiva sin publicar -> inserta/retorna de forma idempotente por `dedupe_key`, conservando `candidate_version` y `published_version` solo si fueron provistos (si no, `None`).
   - Para entrega externa: consulta `operator_notification_preferences` antes de invocar `WebPushService`; si `external_delivery_enabled` es `False` para un operador, omite ese operador sin borrar suscripciones ni reenviar histórico al reactivar.

3. **API REST en `src/minime/api/app.py`:**
   - `GET /api/v1/notices`: lista avisos ordenados `created_at DESC`, con `unread_count`.
   - `POST /api/v1/notices/{notice_id}/read` y `POST /api/v1/notices/read-all`: marcan como leídos.
   - `POST /api/v1/notices/promotion-outcomes`: endpoint autenticado para registrar/evaluar un resultado de promoción a producción / paso de despliegue Pages.
   - `GET /api/v1/notifications/preferences` y `PUT /api/v1/notifications/preferences`: leen y actualizan la preferencia guardada del operador autenticado (sincronizando también categorías de sus `PushSubscriptionModel` activas).

4. **Frontend Angular:**
   - Nuevo `NoticesService` para consultar bandeja, contador de no leídos y marcar como leídos (sin tocar `Notification.requestPermission()`).
   - `app.component.ts`: la campana abre un panel/bandeja desplegable con badge de no leídos, lista ordenada más reciente primero, botón «Marcar como leído», versiones candidata/publicada condicionales, enlace externo al fallo y estado vacío claro. Se retira `showPushModal` de `app.component.ts`.
   - `AdminModelsComponent` (`/administracion/modelos-proveedores`): añade la sección **Administración → Notificaciones** con toggle de envío externo, categorías y controles de dispositivo Web Push reutilizando `PushNotificationService`.
