## 1. Implementación
- [x] 1.1 Adaptar el shell Angular con un control accesible, barra expandida/compacta, preferencia local tolerante a fallos y una única plantilla de navegación independiente del drawer móvil; aside sticky con altura limitada al viewport, links con scroll propio si hace falta y versión anclada al pie expandido.
- [x] 1.2 Agregar prueba Playwright focalizada para navegación, tamaño y accesibilidad, preferencia tras recarga, tablet, contenido principal largo, viewport bajo, versión anclada y regreso a móvil; mantener cobertura de drawer móvil existente.

## 2. Verificación
- [ ] 2.1 Ejecutar `npm --prefix frontend run build` y `npm --prefix frontend run test:e2e -- e2e/desktop-navigation-collapse.spec.ts e2e/mobile-navigation-drawer.spec.ts` en entorno privado; registrar evidencia de resultados observados y validar el Change con OpenSpec CLI. No ejecutar toda la campaña.
