## ADDED Requirements

### Requirement: Bandeja de avisos operativos en la campana de cabecera
El sistema SHALL presentar en el botón de la campana de la cabecera una bandeja de avisos operativos ordenada del aviso más reciente al más antiguo, mostrando indicador de no leídos, acción para marcar como leído (por aviso y en lote) y un estado vacío claro cuando no existan avisos. Abrir la campana SHALL NOT solicitar permisos de notificaciones del navegador (`Notification.requestPermission`).

#### Scenario: Consultar un despliegue fallido al terminar la cola
- **WHEN** un proyecto termina su último issue y una promoción a producción requerida falla de forma definitiva tras los reintentos existentes, y el operador abre la campana de mini me
- **THEN** la bandeja muestra un único aviso con proyecto, issue o run, estado, fecha, enlace al fallo y versión candidata/publicada solo si se conocen, y el operador puede marcarlo como leído sin editar preferencias ni cambiar el estado de la cola

#### Scenario: Estado vacío de la bandeja de avisos
- **WHEN** no existen avisos operativos registrados y el operador abre la campana
- **THEN** la bandeja muestra un estado vacío claro sin solicitar permisos de navegador ni abrir configuración Web Push

### Requirement: Preferencias de entrega externa en Administración → Notificaciones
El sistema SHALL ubicar en **Administración → Notificaciones** el control para activar o desactivar el envío externo por los canales existentes (Web Push y sus categorías), conservando la preferencia guardada por cada usuario. Desactivar la entrega externa SHALL NOT ocultar la bandeja, borrar el historial ni impedir el registro de nuevos avisos operativos dentro de mini me. Reactivar la entrega externa SHALL aplicarse únicamente a avisos futuros sin reenviar el historial previo.

#### Scenario: Desactivar la entrega externa sin perder avisos
- **WHEN** existen avisos guardados, el usuario desactiva la entrega externa en Administración → Notificaciones y llega un nuevo fallo definitivo de publicación
- **THEN** mini me no despacha la entrega externa desactivada, conserva el historial previo y registra el nuevo aviso en la bandeja de la campana

#### Scenario: Reactivar la entrega externa para avisos futuros
- **WHEN** el usuario reactiva la entrega externa en Administración → Notificaciones
- **THEN** la preferencia queda persistida para el usuario y no se reenvían los avisos históricos ya registrados

### Requirement: Registro idempotente de fallo definitivo de promoción a producción y Pages
Cuando una promoción a producción termine sin publicar tras los reintentos ya existentes, mini me SHALL registrar un aviso operativo visible sin pausar la cola del proyecto, sin reabrir issues y sin modificar mecanismos de despliegue ni agregar reintentos. Para GitHub Pages, el sistema SHALL evaluar el resultado del paso de despliegue (y no el cierre del issue ni el estado general del workflow). Un salto previsto donde no correspondía publicar SHALL NOT generar aviso, y reprocesar el mismo fallo SHALL NOT crear avisos duplicados.

#### Scenario: Un salto previsto no genera un aviso de fallo
- **WHEN** mini me procesa el resultado de un workflow o paso de despliegue marcado como salto previsto donde no correspondía publicar
- **THEN** no registra ningún aviso de publicación fallida

#### Scenario: Reprocesamiento idempotente del mismo fallo
- **WHEN** el mismo fallo definitivo de promoción a producción o paso de despliegue de Pages se procesa más de una vez
- **THEN** la bandeja conserva exactamente un único aviso para ese fallo
