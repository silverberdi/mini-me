## ADDED Requirements

### Requirement: Separación entre campana de avisos y configuración Web Push en la cabecera
El botón de la campana en la cabecera global SHALL abrir únicamente la bandeja de avisos operativos y mostrar el contador o indicador de avisos no leídos, delegando toda configuración y suscripción de notificaciones externas a **Administración → Notificaciones**.

#### Scenario: Abrir la campana sin disparar el modal ni permisos Web Push
- **WHEN** el operador autenticado pulsa el botón de la campana en la cabecera
- **THEN** se despliega la bandeja de avisos operativos y no se invoca `Notification.requestPermission()` ni se muestra el modal de configuración Web Push
