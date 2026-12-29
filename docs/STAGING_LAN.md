# Mini me — Runbook Operativo de Test y Staging LAN

Este documento es el único runbook operativo para **Test** y **Staging LAN**. En la arquitectura vigente existen únicamente **dos bases de datos permanentes**:
1. `minime`: base exclusiva de producción (protegida; inaccesible desde Test y Staging LAN).
2. `minime_test`: base compartida permanente para **Test** y **Staging LAN**.

> **Nota sobre CI (`pr-validation.yml`):** el workflow de PR Validation en GitHub Actions levanta un contenedor PostgreSQL efímero en `localhost:5432/minime_test` y **no** migra la instancia compartida `minime_test` del host privado. Por ello, antes de validar un candidato en Staging LAN, el operador/flujo autorizado debe aplicar y probar la migración de ese candidato sobre `minime_test`. **Staging LAN nunca crea, borra ni migra bases.**

---

## 1. Matriz de configuración por entorno

| Entorno | Base compartida | Host / alias | Archivo / variable DSN | Cuenta / rol |
| --- | --- | --- | --- | --- |
| **Test (QA / local)** | `minime_test` | Alias privado resuelto por el entorno de pruebas (`<POSTGRES_HOST_ALIAS>:5432`; ver [config/staging.env.example](../config/staging.env.example)) | Variable `MINIME_TEST_DATABASE_URL` en el entorno privado de pruebas | Cuenta de pruebas autorizada sobre `minime_test` (sin acceso a `minime`) |
| **Staging LAN** | `minime_test` | Loopback del host privado (`127.0.0.1:5432` o alias interno configurado en privado) | Archivo privado `/opt/minime-staging/config/staging.env` (`chmod 0600`), variable `MINIME_DATABASE_URL` | `minime_staging_app` (sin `CREATEDB`, sin `SUPERUSER`, sin acceso a `minime`) |

- Los identificadores internos de red y credenciales reales permanecen exclusivamente en configuración privada (`/opt/minime-staging/config/staging.env` y variables privadas del entorno de pruebas), nunca en este repositorio.
- Plantilla versionada sin secretos: [config/staging.env.example](../config/staging.env.example).

---

## 2. Preflight de solo lectura (obligatorio)

El script [scripts/db_preflight.py](../scripts/db_preflight.py) comprueba entorno, base conectada, rol y revisión(es) Alembic **sin imprimir DSN, contraseñas ni datos** y **sin caer automáticamente en `localhost` ni en producción**:

```bash
# Entorno Test (verifica MINIME_TEST_DATABASE_URL -> minime_test y revisión Alembic del checkout)
python3 scripts/db_preflight.py \
  --env-name test \
  --env-var MINIME_TEST_DATABASE_URL \
  --expected-db minime_test \
  --forbidden-dbs minime \
  --repo-root .

# Entorno Staging LAN (añade verificación de rol no privilegiado y acceso exclusivo)
python3 scripts/db_preflight.py \
  --env-name staging-lan \
  --env-var MINIME_DATABASE_URL \
  --expected-db minime_test \
  --expected-role minime_staging_app \
  --require-non-admin \
  --forbidden-dbs minime \
  --check-exclusive \
  --repo-root .
```

Si falta la variable, apunta a otra base (p. ej. `minime`), el rol tiene `CREATEDB`/`SUPERUSER`, existe otro consumidor activo o la revisión Alembic no coincide con `alembic heads` del candidato, el preflight falla de forma accionable antes de iniciar Staging LAN sin alterar ni vaciar `minime_test`.

---

## 3. Flujo previo de migración/prueba en `minime_test` y coordinación exclusiva

1. **Probar previamente en `minime_test` con el mismo SHA:** ejecutar las pruebas del candidato contra `minime_test` (y `alembic upgrade head` si hay migración nueva, antes de Staging LAN).
2. **Coordinar ventana de uso exclusivo:** confirmar con los demás consumidores que ningún proceso externo usará `minime_test` durante toda la prueba (`--check-exclusive` valida `pg_stat_activity` al arranque, pero no bloquea consumidores posteriores).
3. **Ejecutar Staging LAN sobre el SHA exacto:** `.github/workflows/staging-lan.yml` verifica `HEAD == EXPECTED_SHA`, ejecuta `db_preflight.py --check-exclusive`, despliega API + PWA en `127.0.0.1:8797`, conserva los fixtures y operadores/sesiones preexistentes en `minime_test`, y reporta el estado real del scheduler (`before` y `after`, mostrando `no verificado` si el paso final se omitió).

---

## 4. Acceso por túnel SSH y operación segura

- **Túnel SSH (desde estación autorizada):** `ssh -N -L 8797:127.0.0.1:8797 <USER>@<STAGING_HOST_ALIAS>`
  - UI: `http://127.0.0.1:8797`
  - Health API + SHA: `curl -sS http://127.0.0.1:8797/health | python3 -m json.tool`
- **Scheduler apagado por defecto:**
  - Estado: `/opt/minime-staging/bin/staging-ctl.sh status`
  - Detener scheduler/instancia: `/opt/minime-staging/bin/staging-ctl.sh scheduler-stop` / `/opt/minime-staging/bin/staging-ctl.sh stop`
- **Limpieza de workspaces de Staging LAN (sin tocar `minime_test`):**
  - `/opt/minime-staging/bin/staging-ctl.sh stop && rm -rf /opt/minime-staging/workspaces/* /opt/minime-staging/repos/*`
