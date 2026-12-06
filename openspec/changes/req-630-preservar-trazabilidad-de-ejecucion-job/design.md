# Design

## Context

La API ya obtiene logs mediante `uow.job_logs` en `src/minime/api/app.py` y el watchdog ya recibe esos registros en `src/minime/services/watchdog_service.py`. El dominio (`JobLog`), el contrato de repositorio (`JobLogRepositoryInterface`), el modelo SQLAlchemy (`JobLogModel`) y `PostgresJobLogRepository` ya existen; el hueco está en la conexión entre las invocaciones nativas y ese writer. Las invocaciones se concentran en `CliAgentRunner`/`AgentProcessConfinement`, mientras que la convergencia de Propose y la validación CLI viven en `orchestration_coordinator.py` y `adapters/openspec.py`.

La recuperación debe conservar la identidad del mismo run, branch y worktree. El CLI OpenSpec sigue siendo la autoridad para validar; mini me solo observa el estado y dirige el workflow oficial.

## Goals / Non-Goals

**Goals:**

- Conservar extractos acotados y redacted de stdout/stderr para éxito, fallo e interrupción, escribiendo en `job_logs` al cierre o mediante flush periódico controlado.
- Hacer que la evidencia sea visible para las superficies existentes de API y Watchdog, sin cambiar su autoridad ni duplicar consultas.
- En recuperación huérfana de `PROPOSING` sin `candidate_sha`, observar el worktree, validar con el CLI nativo y evitar una regeneración completa cuando el Change ya es válido.
- Mantener recuperación fail-closed: artefactos inválidos se preservan y se reanudan por OpenSpec nativo; no se resetea ni se fabrican archivos desde Python.
- Mantener seguridad de worktree, redacción de secretos, límites de tamaño, idempotencia y transacciones cortas.

**Non-Goals:**

- No crear tablas, migraciones, streams de logs, un segundo writer, un validador semántico o un generador de artefactos OpenSpec.
- No alterar endpoints públicos, estados de job, políticas de retención globales ni despliegues.
- No convertir stdout en evidencia de éxito: el resultado del proceso, `openspec validate` y los artefactos observables siguen siendo las autoridades separadas.

## Decisions

### 1. Captura centralizada en la frontera del runner

El runner entregará stdout/stderr a un capturador bounded que aplique la redacción existente y mantenga solo el extracto configurado. El capturador acumulará en memoria un buffer pequeño y persistirá por lotes en `uow.job_logs`, con flush periódico cuando la invocación sea larga y flush obligatorio en éxito, error, cancelación o excepción. El cierre será best-effort pero observable como fallo de persistencia; no bloqueará el proceso por una escritura de cada línea.

Se elige la frontera común del runner sobre instrumentar cada caller porque cubre Propose, Apply, Verify y revisión sin duplicar lógica. Se conserva `JobLog`/`job_logs` en vez de crear una tabla de invocaciones porque es la autoridad ya consumida por API y Watchdog.

### 2. Vinculación y redacción

Cada extracto se asociará al `job_id` existente, conservará el stream (`stdout`/`stderr` o la clasificación vigente) y usará timestamps de captura. La redacción reutilizará el mecanismo de secretos del runner; límites de bytes/caracteres y número de registros serán explícitos y probados. El texto no incluirá tokens, claves, cabeceras ni prompts sensibles. El flush usará la unidad de trabajo existente y no mantendrá locks PostgreSQL durante I/O externo.

### 3. Recuperación basada en observación y validación nativa

La rama de recuperación de `PROPOSING` observará primero existencia, contenido y estado Git del directorio del Change, y ejecutará el adaptador oficial `openspec validate <change> --strict --no-interactive`. Un resultado exitoso con el conjunto canónico completo permite continuar usando esos artefactos y omite la inicialización/regeneración. Un resultado fallido conserva el worktree y entrega el diagnóstico al workflow nativo de corrección/continuación, sin limpiar archivos no atribuibles ni escribir Markdown desde mini me.

Se elige validar antes de despachar porque distingue un Change reutilizable de un scaffold parcial usando la autoridad instalada. No se añade un checkpoint semántico paralelo: el estado observable del worktree, el CLI y la identidad durable del run son suficientes.

### 4. Evidencia y recuperación segura

Los tests comprobarán efectos reales sobre el repositorio de logs y la decisión de recuperación: invocación, exit code, filas persistidas/redactadas y lectura posterior por Watchdog/API; además de validación exitosa que evita el segundo turno y validación fallida que preserva el worktree y enruta el workflow nativo. Los mocks podrán aislar unidades, pero no se presentarán como E2E de la integración.

### 5. Removal Ledger

| Replaced behavior | Old entrypoints/writers | New authority | Action | Evidence |
|---|---|---|---|---|
| Invocaciones nativas sin extracto durable; recuperación que no distingue artefactos válidos | Ningún writer existente de `JobLog` en el runner; callers de Propose/recovery existentes | Runner bounded hacia `job_logs` y `openspec validate` nativo antes de continuar | RETAIN/MODIFY; no hay ruta vieja adicional que retirar | Tests enfocados, lectura posterior por Watchdog/API y validación CLI observable |

No se retiran migraciones, tablas, rutas API ni specs históricas; son consumidores/autoridades vigentes.

## Risks / Trade-offs

- **[Riesgo]** Un extracto limitado puede omitir contexto útil. → Mitigar con límites explícitos, conservar final de stdout/stderr y registrar el cierre/estado; el diagnóstico completo sigue en la evidencia del proceso cuando corresponda.
- **[Riesgo]** Flush periódico puede fallar o competir con el cierre. → Usar una sola cola por invocación, flush idempotente y cierre final; registrar el fallo sin repetir escrituras conocidas.
- **[Riesgo]** Validación CLI puede ser lenta o no disponible. → Ejecutarla solo en la recuperación huérfana, con timeout y resultado fail-closed; preservar el worktree y el diagnóstico.
- **[Riesgo]** Un worktree contiene cambios no atribuibles. → No resetear ni borrar durante esta recuperación; la autoridad existente de worktree/recovery decide cualquier limpieza segura.

## Migration Plan

No hay migración de esquema: `job_logs` ya existe. Aplicar el cambio en la rama del Change, ejecutar pruebas enfocadas y validar el Change con la CLI nativa. El rollback consiste en revertir el código del runner/coordinador; las filas históricas de `job_logs` se conservan y no se borran.

## Open Questions

Ninguna: el Issue fija la tabla existente, la validación nativa, el alcance acotado y la prohibición de generar sustitutos.
