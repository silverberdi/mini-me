# Operaciones: Publicación y Reversión Independiente de API y PWA

## Arquitectura en el mismo dominio y origen
- **API (`current-api`)**: FastAPI + `minime-scheduler`, expone `/api/*`, `/health`, `/health/live`, OAuth callbacks y SSE `/api/v1/events`. Lee su versión desde `MINIME_API_VERSION_FILE` (`api-version.json`).
- **PWA (`current-pwa`)**: Artefacto estático Angular (`index.html`, `ngsw.json`, `ngsw-worker.js`, `manifest.webmanifest`, `version.json`, chunks con hash). FastAPI sirve desde `MINIME_STATIC_DIR` (o el proxy inverso sirve `current-pwa` en el mismo origen).

### Ejemplo de enrutamiento Nginx en el mismo origen
```nginx
location /api/ {
    proxy_pass http://127.0.0.1:8000;
    proxy_buffering off; # requerido para SSE /api/v1/events
}
location /health {
    proxy_pass http://127.0.0.1:8000;
}
location / {
    root /opt/minime/app/current-pwa;
    try_files $uri $uri/ /index.html;
}
```
> `index.html`, `ngsw.json`, `ngsw-worker.js` y `version.json` deben servirse con `Cache-Control: no-cache, no-store, must-revalidate`.

## Matriz de compatibilidad y orden de publicación
- **Combinaciones soportadas**: `API(n) + PWA(n-1)` y `API(n-1) + PWA(n)` dentro de contratos retrocompatibles.
- **Entregas mixtas**: Publicar y verificar primero `API(n)` y después `PWA(n)`.
- **Migraciones PostgreSQL**: Toda migración elegible para rollback independiente de API debe seguir el patrón **expand-and-contract** (aditiva y retrocompatible con `API(n-1)`).

## Verificación post-activación y rollback independiente
- `scripts/deploy_release.sh`:
  - **API**: verifica `GET /health` (`status == "healthy"` y `commit_sha == expected`). Si falla, revierte `current-api` y reinicia solo API/scheduler.
  - **PWA**: verifica `GET /version.json` (`commit_sha == expected`), `GET /ngsw.json` y HTTP `200` de todos los assets en `hashTable`. Retiene chunks con hash de hasta 3 releases anteriores para que clientes abiertos en `PWA(n-1)` no reciban `404`. Si falla, revierte solo `current-pwa` sin reiniciar API/scheduler.

## Promoción inmutable Preproducción → Producción
- `deploy_preprod` valida el artefacto en entorno privado y genera `promotion-evidence.json` (`environment: "preprod"`, `component`, `commit_sha`, `artifact_sha256`).
- `deploy_production` descarga ese mismo paquete sin reconstruirlo y ejecuta `scripts/release_component.py verify-promotion` (fail-closed ante evidencia ausente o huella/SHA distinto, incluso vía `workflow_dispatch`).
