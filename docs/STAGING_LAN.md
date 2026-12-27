# Mini me — Ambiente Privado Staging LAN (#832)

Ambiente privado de pruebas en `192.168.0.194`, completamente aislado de producción (`/opt/minime`, `minime-api.service`, `minime-scheduler.service`, base `minime` y base compartida `minime_test`).

## Recursos exclusivos
- **Usuario Linux:** `minime-staging` (sin `docker`, sin `sudo`, sin lectura de `/etc/minime/`).
- **Directorio raíz:** `/opt/minime-staging/` (`app/`, `bin/staging-ctl.sh`, `config/staging.env`, `repos/`, `workspaces/`, `logs/`, `run/`).
- **PostgreSQL:** base `minime_staging`, rol `minime_staging_app` en `127.0.0.1:5432`.
- **Puerto loopback:** `127.0.0.1:8797` (sin DNS ni exposición pública).
- **Runner GitHub Actions:** `mini-me-staging-lan` (etiqueta `mini-me-staging`, `/opt/actions-runner-minime-staging`).

## 1. Acceder desde el Mac por túnel SSH
```bash
ssh -N -L 8797:127.0.0.1:8797 silverman@192.168.0.194
```
Luego abrir en el navegador:
- UI: `http://127.0.0.1:8797`
- Health API + SHA: `curl -sS http://127.0.0.1:8797/health | python3 -m json.tool`

## 2. Activación del workflow y actualización a otro SHA candidato
### Registro inicial sin disparar producción
GitHub Actions exige que los workflows `workflow_dispatch` / `workflow_run` existan en la rama por defecto (`main`) antes de poder invocarlos (`HTTP 404` si solo viven en una rama de PR).
- Al fusionar únicamente los cambios de infraestructura (`.github/workflows/staging-lan.yml`, `docs/STAGING_LAN.md`, `openspec/`), `release-and-deploy.yml` detecta `deploy_api=false` y `deploy_pwa=false`, por lo que **no promociona ni reinicia producción**.
- Para SHAs candidatos fuera de `main`/`release/*` (como `#830`), se requiere aprobación del Environment `staging-lan` antes de reservar el runner y pasar el SHA completo de 40 caracteres:

### Vía GitHub Actions (recomendado)
```bash
gh workflow run staging-lan.yml --ref main -f commit_sha=<SHA_40_CARACTERES>
```
### Vía SSH (sin tocar producción)
```bash
ssh silverman@192.168.0.194 'sudo -u minime-staging /opt/minime-staging/bin/staging-ctl.sh status'
```

## 3. Base descartable para candidatos con esquema incompatible (ej. #830)
Nunca reutilizar ni revertir la base de producción (`minime`) ni la compartida (`minime_test`). Para probar un candidato con migraciones incompatibles:
```bash
# Crear DB descartable en local-ai-stack-postgres-1 (solo operador autorizado):
docker exec local-ai-stack-postgres-1 psql -U n8n -c "CREATE DATABASE minime_staging_cand OWNER minime_staging_app;"
# Ajustar temporalmente MINIME_DATABASE_URL en /opt/minime-staging/config/staging.env, migrar con alembic upgrade head,
# y al finalizar restaurar minime_staging y eliminar la DB descartable:
docker exec local-ai-stack-postgres-1 psql -U n8n -c "DROP DATABASE IF EXISTS minime_staging_cand;"
```

## 4. Scheduler de pruebas (apagado por defecto) y apagado exclusivo
```bash
# Ver estado de Staging LAN:
ssh silverman@192.168.0.194 'sudo -u minime-staging /opt/minime-staging/bin/staging-ctl.sh status'

# Apagar SOLO la instancia de pruebas (API + scheduler de staging, sin tocar producción):
ssh silverman@192.168.0.194 'sudo -u minime-staging /opt/minime-staging/bin/staging-ctl.sh stop'

# Iniciar/detener manualmente el scheduler de pruebas (solo si se autoriza un caso):
ssh silverman@192.168.0.194 'sudo -u minime-staging /opt/minime-staging/bin/staging-ctl.sh scheduler-start'
ssh silverman@192.168.0.194 'sudo -u minime-staging /opt/minime-staging/bin/staging-ctl.sh scheduler-stop'
```

## 5. Limpieza exclusiva de recursos de Staging LAN
```bash
ssh silverman@192.168.0.194 'sudo -u minime-staging /opt/minime-staging/bin/staging-ctl.sh stop && sudo -u minime-staging rm -rf /opt/minime-staging/workspaces/* /opt/minime-staging/repos/*'
```
