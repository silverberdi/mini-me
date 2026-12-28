# staging-lan-ci Specification

## Purpose

Proveer un ambiente privado LAN de Mini me (UI + API en loopback con base PostgreSQL exclusiva) y un workflow `Staging LAN` en GitHub Actions aislado de producción y de código de PRs no confiables.

## Requirements

### Requirement: Ambiente privado aislado y loopback-only
El ambiente de Staging LAN SHALL operar bajo un usuario Linux, directorio, puerto loopback (`127.0.0.1:8797`), usuario PostgreSQL (`minime_staging_app`) y base (`minime_staging`) exclusivos, sin acceso a Docker socket, secretos de producción ni bases ajenas (`minime`, `minime_test`), sin nuevos servicios `cron` o `systemd` para la aplicación y con el scheduler de pruebas apagado por defecto.

#### Scenario: Instancia privada aislada accesible por túnel SSH
- **WHEN** la API y la UI de Staging LAN están levantadas en el servidor
- **THEN** el puerto `8797` escucha exclusivamente en `127.0.0.1`
- **AND** responde `/health` con `status: healthy`, `database.healthy: true` y el `commit_sha` exacto, manteniendo el scheduler apagado.

### Requirement: Workflow Staging LAN separado y seguro
El workflow `.github/workflows/staging-lan.yml` SHALL ejecutarse tras `PR Validation` en verde solo para ramas confiables del repositorio o mediante `workflow_dispatch` con un `commit_sha` candidato autorizado, sin `pull_request_target`, sin modificar `pr-validation.yml` ni `release-and-deploy.yml`, serializando ejecuciones sobre el runner dedicado `mini-me-staging` y validando UI + API reales del mismo SHA.

#### Scenario: Despliegue y humo de un SHA candidato en Staging LAN
- **WHEN** `PR Validation` termina en verde para un cambio confiable o se dispara `workflow_dispatch` con un `commit_sha`
- **THEN** el runner `mini-me-staging-lan` construye, migra `minime_staging`, despliega UI + API en `127.0.0.1:8797` y verifica `/health`, `/status`, `/scheduler/status`, `/api/v1/projects`, `/` y `/version.json` con el SHA exacto.
