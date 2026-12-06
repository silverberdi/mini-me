# Design

## Context

La propuesta modifica cuatro contratos existentes. `WorktreeManager` ya centraliza las rutas administradas, la autorización `ManagedWorkspaceGuard`, las operaciones Git y el estado durable `orchestration_worktree_ownerships`; el coordinador completa Runs después de merge/cierre remoto y `RunCancellationService` cancela Runs y recorre sus propietarios. La implementación actual llama a `remove_clean_worktree_path` en ambos cierres, por lo que una negativa de limpieza limpia puede dejar el directorio y su registro. La admisión/adopción también valida la identidad del Job contra una ruta previa.

Restricciones: conservar SHAs, auditoría y ownership histórico; no borrar worktrees ajenos o de Runs activos/ambiguos; no crear tablas, estados, daemons, crons ni una segunda autoridad de Git; la limpieza es best-effort respecto a la transición terminal, pero sus decisiones deben ser observables.

## Goals / Non-Goals

**Goals:**

- Centralizar en `WorktreeManager` la decisión terminal de cuándo puede usarse la eliminación forzada y cuándo debe preservarse el worktree.
- Hacer que COMPLETED y CANCELLED retiren worktrees sucios administrados solo después de validar ownership, terminalidad y ausencia de referencias activas.
- Podar huérfanos terminales antes de crear/adoptar el destino y mantener el fallo cerrado para conflictos de identidad.
- Registrar el resultado de `remove`, `prune` y la actualización de ownership, permitiendo probar el efecto real en disco y en `git worktree list`.
- Mantener idempotencia: repetir cierre o admisión después de una eliminación confirmada no debe duplicar efectos ni fallar por la ausencia esperada.

**Non-Goals:**

- Limpieza global de worktrees no pertenecientes al proyecto, al Run o a los patrones administrados.
- Eliminación de ramas remotas, cambios OpenSpec, históricos, migraciones o registros de auditoría.
- Nuevos servicios de housekeeping, scheduler, daemon, cron, tabla o estado de Run.
- Limpieza de un Run activo, pausado o en `NEEDS_HUMAN`, aunque su contenido sea dirty.

## Decisions

### 1. Una autoridad de decisión y dos modos explícitos de retiro

`WorktreeManager` conservará la evaluación de ownership y expondrá el comportamiento terminal como una extensión de la ruta existente, diferenciando limpieza segura de un worktree limpio y limpieza terminal forzada. La autoridad de cierre solo solicitará el modo terminal después de establecer COMPLETED/CANCELLED y comprobar que no hay otro Run activo. Se descarta añadir `shutil.rmtree` directo en los servicios: duplicaría las comprobaciones de ruta, ocultaría Git y podría dejar metadatos enlazados.

### 2. Revalidación antes del efecto destructivo

Antes de `git worktree remove --force`, se resolverá el owner por ruta/Job, se comprobará que el owner corresponde al proyecto y Run esperado, se verificará el estado terminal y se buscarán referencias activas para la misma ruta. Si cualquiera de estas comprobaciones falla, el resultado será pending/conflict y se preservarán directorio y ownership. La ruta continuará limitada al `worktree_parent_dir` validado por el binding.

### 3. Fallback solo para una negativa de limpieza limpia

Cuando la primera operación limpia devuelva `POLICY_DENIED` por suciedad, el servicio terminal reintentará mediante la operación terminal autorizada, no mediante una excepción genérica ni una eliminación del filesystem. Otros errores de binding, identidad, permisos o path no se convertirán en force cleanup. Después del remove se ejecutará `git worktree prune`, y solo tras observar ambos resultados se marcará ownership como DELETED/eliminado.

### 4. Poda defensiva integrada en creación/adopción

Las rutas `create_request_worktree` y `create_documentation_worktree` consultarán el owner durable antes de rechazar una ruta existente. Si el owner está terminal o no existe Run activo asociado, invocarán la misma operación terminal segura y luego continuarán con la creación/adopción. Si existe un owner activo, conflicto de propietarios o evidencia insuficiente, conservarán la ruta y devolverán el conflicto existente con una razón determinista. No se aceptará una ruta solo porque el directorio tenga el nombre esperado.

### 5. Evidencia y retiro

El cambio reutiliza eventos/operaciones Git y ownership existentes. El censo de retiro es: `remove_clean_worktree_path` permanece como entrypoint compatible, pero su política se amplía para delegar en el modo terminal; los callers de COMPLETED y CANCELLED se ajustan para propagar/registrar el resultado; no se conserva un camino alternativo de borrado directo. No hay migración de DB. Las pruebas actuales de preservación de worktrees dirty se mantienen y se agregan casos terminales reales con repositorio Git temporal.

## Risks / Trade-offs

- [Risk] Un proceso externo puede crear una referencia activa entre la comprobación y `remove`. → Mitigar con la revalidación durable justo antes de la operación, ownership por proyecto/Run y propagación de errores; no afirmar limpieza si `git worktree list` aún muestra la ruta.
- [Risk] `git worktree prune` podría retirar metadatos de un worktree concurrente si el scope es demasiado amplio. → Ejecutarlo únicamente desde la raíz Git administrada tras confirmar que el path objetivo pertenece al binding y que no hay otro Run activo; verificar la lista posterior.
- [Risk] Un fallo de Git puede dejar filesystem y ownership en estados distintos. → Registrar la operación fallida, conservar ownership como no eliminado y devolver pending; la reejecución observará `git worktree list` y el estado durable antes de repetir.
- [Risk] La adopción de un directorio legado puede no tener evidencia suficiente. → Fail-closed: conservarlo y no usar force; solo se poda con owner terminal o ausencia comprobable de Run activo.

## Migration Plan

No hay migración de esquema. Apply modificará los servicios y pruebas en el mismo Change; Verify ejecutará las pruebas enfocadas y los casos Git reales. El rollback consiste en revertir el candidato antes del merge; no se borran datos ni SHAs y los worktrees preservados siguen disponibles para recuperación.

## Open Questions

No quedan preguntas materiales: el Issue fija los estados terminales, los patrones de worktree y la reutilización de las autoridades existentes.
