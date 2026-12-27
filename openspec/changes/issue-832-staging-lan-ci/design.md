# Design: Ambiente privado de Mini me con CI de staging LAN (#832)

## Arquitectura de aislamiento en `192.168.0.194`
- **Usuario Linux dedicado:** `minime-staging` (sin grupo `docker`, sin `sudo`, sin grupo `minime`).
- **Directorios exclusivos:** `/opt/minime-staging/{app,bin,config,data,logs,repos,run,runtime,workspaces}`.
  - `/opt/minime-staging/config/staging.env` (`0600`) contiene únicamente credenciales de `minime_staging`, secretos propios de prueba, `MINIME_AUTH_ENABLED=false` y `MINIME_SCHEDULER_ENABLED=false`. Sin claves de VAPID/push ni proveedores IA.
  - Arranque sin `systemd` ni `cron`: `/opt/minime-staging/bin/staging-ctl.sh` ejecuta `uvicorn minime.api.app:app --host 127.0.0.1 --port 8797` con PID file en `/opt/minime-staging/run/`.
- **Base PostgreSQL exclusiva:** rol `minime_staging_app` (`NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT`) propietario de `minime_staging`, con `REVOKE ALL ON DATABASE minime, minime_test FROM PUBLIC/minime_staging_app`.
- **Runner dedicado:** `/opt/actions-runner-minime-staging` (`mini-me-staging-lan`, etiqueta `mini-me-staging`), ejecutándose como `minime-staging`.

## Flujo CI (`.github/workflows/staging-lan.yml`)
- `workflow_run` sobre `PR Validation` (`completed`), filtrado a `conclusion == 'success'` y `head_repository.full_name == github.repository` (bloquea forks no confiables y evita `pull_request_target`).
- `workflow_dispatch` con input `commit_sha` para lanzar manualmente candidatos autorizados sin fusionar (ej. `#830`).
- `concurrency: group: staging-lan-instance, cancel-in-progress: false` para serializar ejecuciones.
- Reutiliza `scripts/generate_version.py`, `scripts/release_component.py` y `scripts/deploy_release.sh` apuntando a `/opt/minime-staging/app` y `http://127.0.0.1:8797`, seguido de smoke test real contra UI (`/`, `main-*.js`, `/version.json`) y API (`/health`, `/status`, `/scheduler/status`, `/api/v1/projects`).
