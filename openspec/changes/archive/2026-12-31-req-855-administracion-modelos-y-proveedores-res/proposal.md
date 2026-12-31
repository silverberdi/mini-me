# Proposal

## Why

La PWA autenticada ya puede leer el catálogo administrativo y el backend ya ofrece `POST /api/v1/admin/providers/refresh`, pero la pestaña Modelos no expone ninguna acción para solicitar ese descubrimiento. El operador no puede actualizar evidencia de proveedores desde la interfaz sin consola, SSH o SQL, especialmente tras la pérdida de evidencia del catálogo histórico de DeepSeek directo observada en #853/#854.

## What Changes

- Añadir junto al encabezado «Catálogo de Modelos» un botón visible y accesible «Refrescar catálogo» en la pestaña Modelos.
- Conectar el botón exclusivamente con el endpoint autenticado existente `POST /api/v1/admin/providers/refresh`, usando la sesión vigente y una sola solicitud por activación.
- Mostrar progreso y deshabilitar el botón mientras el descubrimiento está en curso para evitar dobles solicitudes.
- Presentar el resultado real del servidor, incluyendo éxito, indisponibilidades o resultados parciales, sin secretos ni éxitos inventados; permitir reintentar después de finalizar.
- Actualizar el AG Grid desde el catálogo autorizado devuelto o recargado por la fuente existente, preservando filtros, paginación, toggles, perfiles de proyectos y estados de habilitación.
- Añadir pruebas focalizadas de componente y navegador privado para éxito, error/parcial, doble clic y preservación de los controles existentes.
- No crear endpoints, catálogo paralelo, sondeos periódicos, Test Connection, inferencias de modelos, runs ni cambios de backend salvo que el contrato existente revele una brecha demostrada.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `provider-model-registry`: hacer observable para el operador el refresco administrativo ya soportado por `POST /api/v1/admin/providers/refresh`, con feedback de progreso, resultados reales y preservación de la habilitación independiente del descubrimiento.

## Impact

- UI: `frontend/src/app/features/admin-models/admin-models.component.ts` y sus pruebas unitarias/focalizadas y Playwright.
- API: reutilización del contrato autenticado existente; no se prevé cambio de backend.
- Especificación: delta de `openspec/specs/provider-model-registry/spec.md` limitado a la invocación desde la PWA y sus resultados observables.
- No hay migraciones, cambios de PostgreSQL, nuevas dependencias ni despliegue productivo en este Change.
