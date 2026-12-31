# Tasks

## 1. Acción de refresco en la pestaña Modelos

- [x] 1.1 Implementar en `frontend/src/app/features/admin-models/admin-models.component.ts` el botón accesible «Refrescar catálogo» junto a «Catálogo de Modelos», con estado local de progreso, `disabled` durante la solicitud, guard contra doble activación, mensajes sanitizados de éxito/parcialidad/error y reactivación para reintento; verificar mediante una prueba focalizada que usa exactamente `POST /api/v1/admin/providers/refresh` y no añade polling, Test Connection, runs ni mutaciones de habilitación.
- [x] 1.2 Mantener la actualización del AG Grid y la carga inicial existentes en `frontend/src/app/features/admin-models/admin-models.component.ts`, aplicando únicamente el catálogo/evidencia devueltos por el servidor y preservando `is_enabled`, filtros, paginación y toggles; verificar con `node --test frontend/tests/admin-models-refresh.test.mjs` y la prueba existente relacionada solo si el cambio la modifica.

## 2. Verificación de navegador y resultados reales

- [x] 2.1 Crear `frontend/e2e/admin-models-refresh.spec.ts` con sesión autenticada y respuestas controladas para éxito, proveedor no disponible/error HTTP y doble clic; contar exactamente una solicitud POST, observar progreso/deshabilitación, comprobar el resultado visible, conservar el AG Grid y comprobar que no se invoca ningún endpoint adicional de descubrimiento.
- [x] 2.2 Ejecutar la prueba focalizada de fuente `node --test frontend/tests/admin-models-refresh.test.mjs` y la prueba de navegador `npm --prefix frontend run test:e2e -- e2e/admin-models-refresh.spec.ts`; exigir código de salida cero y conservar la evidencia de las solicitudes observadas, resultados mostrados y estados de controles.
- [x] 2.3 Validar los artefactos de este Change con `openspec validate --change req-855-administracion-modelos-y-proveedores-res --strict` y revisar que el diff no incluya cambios de backend, migraciones, secretos, producción ni archivos fuera del alcance; verificar que la única ruta de descubrimiento UI alcanzable es el POST existente.
