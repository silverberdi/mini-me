# Design

## Context

La vista `AdminModelsComponent` carga `GET /api/v1/admin/providers/catalog` al entrar y ya conserva la lógica de AG Grid, filtros, paginación y toggles de habilitación. El backend ya implementa el descubrimiento administrativo mediante el endpoint autenticado `POST /api/v1/admin/providers/refresh`; las pruebas existentes observan sus resultados por proveedor, diagnósticos y preservación de `is_enabled`. Véanse `proposal.md` y el delta de `provider-model-registry` para el contrato observable.

## Goals / Non-Goals

**Goals:**

- Añadir una única acción accesible y localizada junto al encabezado del catálogo.
- Orquestar una sola invocación concurrente segura al endpoint existente desde la sesión autenticada.
- Exponer progreso, estados reales de descubrimiento y errores/parcialidad sin secretos.
- Reflejar el catálogo autorizado sin mutar habilitaciones, perfiles, proyectos ni crear runs.
- Probar el flujo en componente y navegador real con éxito, fallo/parcialidad y doble clic, manteniendo la cobertura existente de AG Grid y toggles.

**Non-Goals:**

- No crear endpoint, servicio de descubrimiento, catálogo paralelo, migración o dependencia nueva.
- No añadir refresco periódico, recarga global, Test Connection, inferencia, sondeo de cuotas ni acción de habilitación.
- No corregir la evidencia o arquitectura de #853 dentro de este Change, ni habilitar modelos automáticamente.
- No usar producción como prueba ni ejecutar despliegue.

## Decisions

### 1. Reutilizar el endpoint existente como única autoridad

La acción llamará directamente al contrato `POST /api/v1/admin/providers/refresh` mediante el `ApiService` autenticado ya usado por la aplicación. No se agrega una ruta ni se duplica la lógica de descubrimiento. La respuesta de refresco será la fuente para mostrar estados; si el contrato exige una lectura posterior para obtener la forma completa del catálogo, se hará únicamente la carga autorizada existente y se documentará/probará sin convertirla en otra acción de descubrimiento.

Alternativa rechazada: simular refresco con `GET /catalog` o forzar una recarga de página; ninguna ejecuta descubrimiento. También se rechaza un nuevo endpoint frontend porque duplicaría la autoridad backend.

### 2. Estado local mínimo y bloqueo durante la promesa

La componente tendrá un estado local de refresco (`refreshingCatalog`) y una función de acción que retorna temprano si ya está activa. El botón enlazará `[disabled]` al estado, mostrará texto de progreso y recuperará su estado en un bloque de finalización tanto para éxito como para error. El catálogo previo no se reemplazará por `null` durante la solicitud. Los mensajes se limitarán a datos sanitizados del contrato de respuesta o a un error HTTP genérico.

Alternativa rechazada: reutilizar `busyModelId`, porque ese estado pertenece a un toggle individual y mezclaría dos operaciones con semánticas y feedback diferentes.

### 3. Aplicar únicamente evidencia del servidor

Tras una respuesta exitosa, la UI conservará `is_enabled`, versiones y filas que el servidor devuelva, sin inferir disponibilidad ni cambiar perfiles. Para respuestas parciales se mostrará el estado por proveedor reportado y se mantendrá la información previa cuando el contrato no entregue un catálogo reemplazable. Los filtros, paginación y columnas siguen siendo responsabilidad de la instancia existente de AG Grid.

### 4. Evidencia y retiro

**Removal Ledger**

| Campo | Registro |
|---|---|
| Replaced behavior | La ausencia de una acción visible para ejecutar el descubrimiento desde la PWA. |
| Old entrypoints/writers | No hay writer ni ruta vieja de descubrimiento en la UI; el GET inicial permanece como lectura. |
| Reachability/consumers | `AdminModelsComponent` y sus pruebas/e2e existentes; backend y tests ya consumen el POST autorizado. |
| Migration / historical owners | Se conservan endpoint, registro persistente, migraciones, diagnósticos, perfiles y estados de habilitación. |
| New authority | Botón de la pestaña Modelos → `POST /api/v1/admin/providers/refresh` → respuesta/catalog GET autorizado. |
| Actions | ADD nueva acción; RETAIN GET inicial y toggles porque siguen teniendo consumidores legítimos; REMOVE none. |
| Evidence | Prueba focalizada de componente, Playwright con conteo exacto de POST y escenarios de éxito/error/doble clic, más prueba del backend existente si se detecta una brecha contractual. |
| Final state | Una sola ruta de descubrimiento alcanzable desde la UI, sin polling, llamadas duplicadas, secretos, runs ni mutaciones de proyectos. |

## Risks / Trade-offs

- [El endpoint puede devolver estados parciales o un contrato de error no uniforme] → tratar HTTP no exitoso como fallo explícito, representar los `results` realmente presentes y conservar el catálogo anterior si no hay payload seguro.
- [Doble clic o latencia de red] → guard local inmediato y botón deshabilitado hasta que termine la misma promesa; el E2E contará solicitudes.
- [Una recarga completa puede perder estado visual] → actualizar solo el modelo de datos del catálogo y no tocar la señal de pestaña ni la configuración de AG Grid.
- [Mensajes del backend podrían contener texto sensible] → usar códigos/resúmenes sanitizados definidos por la respuesta; no interpolar cuerpos crudos, tokens, cabeceras ni excepciones.

## Migration Plan

No hay migración de datos ni despliegue requerido por este Change. Apply modifica solo la superficie frontend y sus pruebas focalizadas; Verify ejecuta los checks acotados y el escenario de navegador con respuestas controladas. El rollback consiste en revertir el cambio de la componente y sus pruebas, dejando intacto el endpoint y el catálogo persistente.
