# Proposal: Ambiente privado de Mini me con CI de staging LAN (#832)

## Why
Validar cambios de Mini me (como #830 o #831) requiere una instancia privada de UI + API en el servidor Ubuntu conectada a GitHub Actions, completamente aislada de producción (`minime-api.service`, `minime-scheduler.service`, base `minime`, base compartida `minime_test`, secretos de producción y Docker socket), accesible solo vía túnel SSH desde el Mac.

## What Changes
- Agregar el workflow `.github/workflows/staging-lan.yml` (**Staging LAN**), separado de `pr-validation.yml` y `release-and-deploy.yml`:
  - Se ejecuta automáticamente vía `workflow_run` tras el éxito de `PR Validation` únicamente para cambios confiables del repositorio (`head_repository.full_name == github.repository`), sin usar `pull_request_target` ni ejecutar PRs de forks.
  - Permite ejecución manual (`workflow_dispatch`) sobre un `commit_sha` candidato autorizado sin fusionarlo a `main`.
  - Serializa ejecuciones (`concurrency: staging-lan-instance`, `cancel-in-progress: false`) sobre el runner LAN dedicado e aislado `mini-me-staging-lan` (`minime-staging`, sin acceso a Docker socket ni secretos de producción).
  - Empaqueta e instala UI + API del SHA exacto usando los scripts soportados del repo (`generate_version.py`, `release_component.py`, `deploy_release.sh`), migra exclusivamente la base `minime_staging` (`minime_staging_app`), arranca la API en `127.0.0.1:8797` con el scheduler apagado y ejecuta la prueba de humo real sobre UI y API.
- Documentar en `docs/STAGING_LAN.md` el instructivo reproducible de acceso por túnel SSH, actualización a otro SHA candidato, base descartable para esquemas incompatibles (#830), arranque/apagado manual del scheduler de pruebas y limpieza exclusiva.

## Capabilities

### New Capabilities
- `staging-lan-ci`: Ambiente privado LAN loopback-only de Mini me y check de CI `Staging LAN` aislado de producción y de PRs no confiables.

## Impact
- `.github/workflows/staging-lan.yml`: Nuevo workflow de Staging LAN.
- `docs/STAGING_LAN.md`: Instructivo operativo y de limpieza exclusiva.
- Servidor Ubuntu (`192.168.0.194`): Usuario `minime-staging`, `/opt/minime-staging/`, base PostgreSQL `minime_staging` (`minime_staging_app`) y runner `mini-me-staging-lan`.
