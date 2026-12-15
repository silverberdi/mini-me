## Why

Actualmente la campana de la cabecera abre el modal de configuración de Web Push (pidiendo permisos del navegador y mezclando preferencias de envío con la supervisión), mientras que la aplicación carece de una bandeja persistente de avisos operativos y de una sección en **Administración → Notificaciones** para gobernar la entrega externa sin perder historial. Como primer aviso operativo real, cuando una promoción a producción (incluido el paso de despliegue de GitHub Pages) falla de forma definitiva tras los reintentos existentes, el operador necesita enterarse en la campana sin que se pause la cola ni se reabran issues.

## What Changes

- Convertir el botón de la campana (`🔔`) en la cabecera global en una **bandeja de avisos operativos** (ordenados del más reciente al más antiguo, indicador de no leídos, acción de marcar como leído, enlace al fallo, versiones candidata/publicada solo si se conocen y estado vacío claro), sin solicitar permisos de notificaciones del navegador al abrirla.
- Mover las preferencias de envío externo (activación/desactivación de entrega externa, categorías y suscripción/prueba Web Push del dispositivo) a **Administración → Notificaciones**, conservando la preferencia guardada por usuario sin ocultar la bandeja, borrar historial ni impedir el registro de avisos internos, y aplicando cambios solo a avisos futuros.
- Incorporar el registro idempotente del primer aviso operativo por promoción a producción fallida de forma definitiva (en Pages evaluando el resultado del paso de despliegue y no el cierre del issue ni el estado general del workflow), ignorando saltos previstos y sin pausar colas, reabrir issues ni alterar mecanismos de despliegue o reintentos.

## Capabilities

### New Capabilities
- `operational-notices-inbox`: Bandeja persistente de avisos operativos en la campana global, preferencias de entrega externa por usuario en Administración → Notificaciones y evaluación idempotente de fallos definitivos de promoción a producción (incluyendo paso de despliegue de Pages).

### Modified Capabilities
- `pwa-app-shell-and-queue`: Desacoplar el botón de la campana en la cabecera para que abra la bandeja de avisos en lugar del modal de configuración Web Push.

## Impact

- **Backend & DB**: Nueva migración Alembic para `operational_notices` y `operator_notification_preferences`; nuevo servicio `OperationalNoticeService` y endpoints `/api/v1/notices*` y `/api/v1/notifications/preferences` en `src/minime/api/app.py`; respeto de preferencia de entrega externa en `WebPushService`.
- **Frontend**: Bandeja de avisos en la cabecera (`app.component.ts` + servicio de avisos) y sección **Administración → Notificaciones** (`admin-models.component.ts` / componente dedicado) conservando `PushNotificationService` para Web Push.
- **Pruebas**: Pruebas pytest de backend (preferencias, idempotencia de avisos, paso de despliegue Pages y saltos previstos) y pruebas E2E Playwright con datos sintéticos desde la interfaz.
