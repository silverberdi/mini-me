# Tasks

## 1. Infraestructura aislada y workflow Staging LAN

- [x] 1.1 Provisionar en `192.168.0.194` el usuario aislado `minime-staging`, directorios `/opt/minime-staging/*`, base/rol PostgreSQL exclusivos `minime_staging` / `minime_staging_app` (sin acceso a `minime` ni `minime_test`), script `/opt/minime-staging/bin/staging-ctl.sh` en `127.0.0.1:8797` y runner dedicado `mini-me-staging-lan` (`mini-me-staging`).
- [x] 1.2 Crear `.github/workflows/staging-lan.yml` y `docs/STAGING_LAN.md`, validar el workflow con `openspec validate --type change --strict issue-832-staging-lan-ci`, ejecutar una validación real contra la instancia `127.0.0.1:8797` y verificar loopback, base exclusiva y scheduler apagado.
