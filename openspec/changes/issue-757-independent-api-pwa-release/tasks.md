# Tasks

## 1. Versionado, scripts reales de empaquetado/despliegue/rollback y backend desacoplado

- [ ] 1.1 Actualizar `scripts/generate_version.py` y crear `scripts/release_component.py` para generar metadata separada (`api-version.json` y `version.json`) y calcular qué componentes cambian contra el último SHA desplegado de cada uno (ignorando PRs de solo documentación y tratando archivos compartidos explícitamente); verificar con `pytest tests/test_independent_api_pwa_release.py`.
- [ ] 1.2 Crear `scripts/deploy_release.sh` para instalar/activar `api` y `pwa` por separado mediante symlinks (`current-api`, `current-pwa`), retener chunks con hash de la PWA anterior en transición, reiniciar `minime-api`/`minime-scheduler` solo cuando cambia API, y revertir únicamente el artefacto afectado ante fallo de salud; verificar con `pytest tests/test_independent_api_pwa_release.py`.
- [ ] 1.3 Actualizar `src/minime/api/app.py` para soportar `MINIME_STATIC_DIR` y `MINIME_API_VERSION_FILE` (leyendo `api-version.json` con fallback compatible para `/health` y SSE `app.version`), conservando `no-cache, no-store, must-revalidate` en `index.html`, `sw.js`, `ngsw-worker.js` y `ngsw.json`; verificar con `pytest tests/test_independent_api_pwa_release.py`.

## 2. Desacople de actualización del Service Worker y detección UI en Frontend

- [ ] 2.1 Actualizar `frontend/src/app/core/refresh.service.ts` y `frontend/src/app/app.component.ts` para que `app.version` y la reconexión de `/api/v1/events` solo reconcilien proyecciones visibles sin invocar `SwUpdate.checkForUpdate()` ni recargar la UI, y para que una PWA abierta detecte publicaciones de UI mediante `visibilitychange`/`focus` y un intervalo acotado de 60s mostrando el aviso en español sin recarga silenciosa; verificar con `node --test frontend/tests/independent-api-pwa-release.test.mjs`.

## 3. CI/CD con separación preproducción/producción y documentación de compatibilidad

- [ ] 3.1 Actualizar `.github/workflows/release-and-deploy.yml` para usar `scripts/release_component.py` y `scripts/deploy_release.sh`, publicar `minime-api` y `minime-pwa` por separado, separar la validación en preproducción privada de la activación explícita en producción (`environment: production` / `workflow_dispatch`), y documentar en `docs/OPERATIONS_INDEPENDENT_RELEASE.md` el enrutamiento mismo-origen, orden mixto `API(n) -> PWA(n)` y migraciones expand-and-contract; validar con `python -c "import yaml; yaml.safe_load(open('.github/workflows/release-and-deploy.yml'))"`.

## 4. Verificación E2E con artefactos reales y scripts reales en entorno privado

- [ ] 4.1 Crear y ejecutar `frontend/e2e/independent-api-pwa-release.spec.ts` contra un entorno privado real (artefacto Angular compilado real + `scripts/deploy_release.sh` + servidor API real) verificando: (a) deploy API-only conserva sesión, SHA de PWA, reconecta SSE y refresca datos sin reload; (b) deploy PWA-only mantiene PIDs de API/scheduler y Run activo, detecta actualización en el plazo definido y no devuelve `404` en chunks hash de `PWA(n-1)`; (c) rollback inducido por fallo de `/health` revierte solo el artefacto fallido conservando el SHA del otro. Ejecutar `npm --prefix frontend run test:e2e -- independent-api-pwa-release.spec.ts` y `npm --prefix frontend run build`.
