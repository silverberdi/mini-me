# Tasks

## 1. Versionado y servicio estático desacoplado en Backend y scripts

- [ ] 1.1 Actualizar `scripts/generate_version.py` para generar de forma independiente metadata de API (`api-version.json`) y de PWA (`version.json`) según el artefacto objetivo, y verificar con `pytest tests/test_independent_api_pwa_release.py`.
- [ ] 1.2 Actualizar `src/minime/api/app.py` para soportar `MINIME_STATIC_DIR` y `MINIME_API_VERSION_FILE` (leyendo `api-version.json` con fallback compatible a `version.json` para `/health` y `app.version` en SSE), manteniendo encabezados `no-cache, no-store, must-revalidate` en `index.html`, `sw.js`, `ngsw-worker.js` y `ngsw.json`; verificar con `pytest tests/test_independent_api_pwa_release.py`.

## 2. Desacople de actualización del Service Worker y reconexión SSE en Frontend

- [ ] 2.1 Actualizar `frontend/src/app/core/refresh.service.ts` y `frontend/src/app/app.component.ts` para que `app.version` y la reconexión compatible del stream `/api/v1/events` reconcilien las proyecciones visibles sin forzar `checkForUpdate()` ni recargar la UI cuando la versión de PWA no cambió, mientras `SwUpdate` sigue detectando cambios reales de `ngsw.json`; verificar con `node --test frontend/tests/independent-api-pwa-release.test.mjs`.

## 3. Artefactos, despliegue y reversión independiente en CI/CD y proxy mismo-origen

- [ ] 3.1 Actualizar `.github/workflows/release-and-deploy.yml` (detección por componente y entradas `workflow_dispatch`) y añadir plantilla/documentación de enrutamiento mismo-origen y rollback independiente (`config/nginx/` o `docs/` correspondiente) para construir, publicar y revertir `minime-api` y `minime-pwa` por separado sin reiniciar `minime-api`/`minime-scheduler` cuando solo cambia la PWA; validar sintaxis YAML y estructura del workflow con `python -c "import yaml; yaml.safe_load(open('.github/workflows/release-and-deploy.yml'))"`.

## 4. Verificación de integración y E2E acotada

- [ ] 4.1 Crear y ejecutar `frontend/e2e/independent-api-pwa-release.spec.ts` cubriendo: (a) cambio compatible de API conserva sesión/UI y reconecta SSE sin recarga, (b) publicación solo de PWA ofrece actualización sin reiniciar API, y (c) reversión independiente de artefacto; verificar con `npm --prefix frontend run test:e2e -- independent-api-pwa-release.spec.ts` y `npm --prefix frontend run build`.
