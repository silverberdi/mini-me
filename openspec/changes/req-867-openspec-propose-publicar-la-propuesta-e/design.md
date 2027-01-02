# Design

## Context

El repositorio ya coordina Propose nativo, conserva `candidate_sha`, prepara PR1 y autentica GitHub mediante adaptadores de App. El cambio cruza esas fronteras: la publicación temprana debe ser una operación Git/GitHub verificable, no una nueva semántica OpenSpec ni una decisión de UI. La autoridad sigue siendo el CLI/workflow OpenSpec, el binding durable del proyecto y el candidato auditado.

El inventario relevante incluye `src/minime/adapters/github.py`, `src/minime/adapters/openspec.py`, `src/minime/services/pr_preparer_service.py`, la coordinación de etapas y las pruebas focalizadas `tests/test_native_propose_lifecycle.py`, `tests/test_two_phase_pr_and_closure.py` y adaptadores GitHub. El diseño deberá confirmar consumidores y puntos exactos durante Apply antes de modificar símbolos.

## Goals / Non-Goals

**Goals:**

- Publicar solo el conjunto permitido de artefactos de propuesta, con commit/SHA y referencia remota verificables.
- Hacer la operación idempotente ante reintentos, respuestas ambiguas y recuperación del run.
- Mantener aislamiento por proyecto, rama, repositorio, Issue y candidato; fallar cerrado ante identidad o ascendencia no demostradas.
- Reconciliar PREPARING_PR con una publicación propia sin debilitar la auditoría de PR1.
- Probar el comportamiento real contra un repositorio privado fixture con dos proyectos aislados.

**Non-Goals:**

- No modificar Apply para publicar, ni delegar credenciales o permisos Git al agente.
- No crear un gate humano, aprobación, PR extra, merge, despliegue, scheduler o cola nueva.
- No publicar código de Apply, secretos, logs, cambios ajenos ni artefactos fuera del Change autorizado.
- No reimplementar OpenSpec, ni reemplazar las skills nativas por prompts, generadores o mergers propios.

## Decisions

### 1. Reusar la autoridad Git/GitHub existente

La coordinación invocará las operaciones Git y el adaptador GitHub App existentes, con una operación pequeña de publicación/reconciliación si falta. Se elige esto sobre un servicio de publicación separado porque conserva límites de identidad, reservas e instrumentación actuales y evita otra fuente de verdad. El agente solo produce artefactos mediante Propose/Update/Continue nativos; no recibe tokens ni ejecuta una publicación privilegiada.

### 2. Publicar un conjunto allowlist y verificar por SHA

El conjunto se deriva del Change validado (`proposal.md`, `design.md`, `tasks.md`, `specs/` y solo documentación explícitamente autorizada por el Change). Antes del commit se rechazan secretos, logs, código y paths fuera de esa allowlist; después se confirma repositorio, rama, ascendencia y SHA remoto. Un resultado no observable se registra como desconocido y no como éxito.

### 3. Idempotencia por identidad durable de publicación

La operación reserva una identidad ligada a proyecto, Request/Issue, Change, repositorio, rama y huella del conjunto/SHA. Antes de repetir una mutación observa la referencia remota: si el SHA ya existe, adopta el resultado; si diverge o la respuesta no puede resolverse, conserva evidencia y falla cerrado. Nunca usa force push.

### 4. Fast-forward explícito al preparar PR1

PREPARING_PR aceptará la cabecera publicada solo cuando sea la propia, esté verificada y el candidato auditado sea descendiente demostrable. El avance remoto será fast-forward y volverá a verificar el SHA final; una cabecera ajena, una rama distinta o una relación de ascendencia no demostrada bloquean. La política vigente de revisión/merge de PR1 permanece intacta.

### 5. Persistencia mínima y eventos aditivos

Se reutilizarán columnas, referencias o ledger existente cuando cubran la identidad; solo se agregará persistencia mínima si Apply demuestra que el SHA de publicación no puede sobrevivir a reinicio/reintento con el estado actual. Los resultados se registrarán como hechos aditivos (confirmado, no observable, divergente o fallido), preservando auditoría y sin replicar GitHub.

## Risks / Trade-offs

- **[Rama remota avanzó por un actor externo]** → comparar binding, cabecera, ascendencia y SHA antes de cada mutación; bloquear sin sobrescribir.
- **[Respuesta HTTP/Git ambigua después de mutar]** → reconciliar por identidad y SHA antes de repetir; registrar `UNKNOWN` hasta evidencia confirmada.
- **[Allowlist omite un artefacto documental autorizado]** → obtener el conjunto desde el Change y cubrirlo con prueba focalizada; fallar si falta un artefacto requerido.
- **[Publicación expone información sensible]** → revisar paths y contenido permitido, excluir secretos/logs/código y probar una negativa explícita en fixture.
- **[Dos proyectos contaminan la misma rama o evidencia]** → binding completo por proyecto/Issue/Change y E2E con dos proyectos aislados que intenten duplicados.

## Migration Plan

1. Implementar la operación dentro del Change y conservar rutas existentes de Apply/PR cuando no sean parte del alcance.
2. Ejecutar pruebas unitarias/contrato focalizadas y un E2E real contra repositorio privado de prueba con dos proyectos, reintentos, cabecera inesperada y PR1 normal.
3. Verificar que el candidato contiene solo los cambios autorizados y que la publicación funciona con configuración deshabilitada por defecto hasta que el orquestador la invoque tras Propose validado.
4. Rollback: detener la publicación informativa y conservar las referencias/evidencias ya creadas; no borrar commits remotos ni reescribir ramas. La ruta normal Propose→review→Apply permanece disponible.

## Removal Ledger

## Apply census

`rg` over the requested consumers found that `GitHubAdapter.push_branch` and
`get_remote_branch_head` are the existing authenticated Git writers/readers;
`OpenSpecAdapter` remains the native planning/validation authority; the
coordinator is the only Propose/Update/Continue handoff; and
`PrPreparerService` is the existing PR1 formatter. No proposal-specific writer
was present to retire. The implementation therefore reuses the GitHub adapter,
adds `ProposalPublicationService` as the single allowlist/reconciliation seam,
and records outcomes in the existing event ledger. Apply is not modified to
publish.

| Campo | Registro |
|---|---|
| Replaced behavior | Ninguna ruta de producto se sustituye por una segunda fuente; se añade visibilidad informativa al final de Propose y reconciliación en PREPARING_PR. |
| Old entrypoints/writers | Cualquier writer ad-hoc de publicación de proposal o push previo que Apply identifique dentro del alcance; no retirar GitHub/App ni PR1 vigente. |
| Reachability/consumers | Censar coordinador de Propose/Update/Continue, preparación PR1, adaptador GitHub, reservas externas, ledger/eventos y pruebas existentes antes de editar. |
| Migration / historical owners | Conservar commits, SHA, eventos, bindings, auditoría, migraciones y archivos OpenSpec históricos; no borrar datos durables. |
| New authority | Operación nativa coordinada por mini me, Git verificado y GitHub App vinculada, con SHA remoto confirmado y pruebas E2E del fixture. |
| Actions | `REMOVE` solo writers duplicados/ad-hoc demostrados; `MIGRATE` referencias de publicación al contrato durable; `RETAIN-WITH-REASON` cualquier compatibilidad aún consumida. |
| Evidence | Búsqueda estática, diff, SHA candidato, respuesta GitHub observada, prueba de reintento/divergencia y E2E de dos proyectos. |
| Final state | Una ruta efectiva de publicación, sin secretos/código publicados, sin force push, sin duplicados y sin gate adicional. |
