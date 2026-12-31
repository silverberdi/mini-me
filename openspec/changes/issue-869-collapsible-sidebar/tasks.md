## 1. Implementación
- [x] 1.1 Adaptar el shell Angular con un control accesible, barra expandida/compacta, preferencia local tolerante a fallos y una única plantilla de navegación independiente del drawer móvil; aside sticky con altura limitada al viewport, links con scroll propio si hace falta y versión anclada al pie expandido.
- [x] 1.2 Agregar prueba Playwright focalizada para navegación, tamaño y accesibilidad, preferencia tras recarga, tablet, contenido principal largo, viewport bajo, versión anclada y regreso a móvil; mantener cobertura de drawer móvil existente.

## 2. Verificación
- [ ] 2.1 Ejecutar `npm --prefix frontend run build` ; `cd frontend && node --test tests/dashboard-multi-project-layout.test.mjs` y `npm --prefix frontend run test:e2e -- e2e/desktop-navigation-collapse.spec.ts e2e/mobile-navigation-drawer.spec.ts` en entorno privado; registrar evidencia de resultados observados y validar el Change con OpenSpec CLI. No ejecutar toda la campaña.

**Evidencia local previa a CI:** compilación Angular exit 0; Chromium sobre la PWA compilada con API de fixtures controlados: 9/9 (3 nuevos y 6 del drawer existente); prueba unitaria de layout focalizada 3/3. La verificación E2E con PostgreSQL/backend real queda pendiente de CI oficial.
