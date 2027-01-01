# Design

## Context

La propuesta se apoya en `OrchestrationStageEvent` y su repositorio PostgreSQL existentes (`src/minime/domain/models.py`, `src/minime/domain/interfaces.py`, `src/minime/db/models.py` y `src/minime/db/repository.py`). El servicio `WatchdogObservationService` ya registra hechos de intervención de Watchdog y el servicio `TemporalMultiseriesTelemetryService` ya proyecta `autonomy_outcomes`, cobertura y eventos por Run. La API expone la proyección en `/api/v1/dashboard/overview`; la UI actual ya visualiza la autonomía y no debe rediseñarse.

El diseño debe extender esas autoridades sin crear una tabla de rescates, una cola, una segunda API, un parser de comandos o una fuente paralela de métricas. Los registros de Watchdog y los externos requieren origen explícito, vínculo por Run/etapa y evidencia sanitaria para no confundir recuperación automática, gobernanza e intervención técnica.

## Goals / Non-Goals

**Goals:**

- Añadir una operación autenticada y autorizada, append-only e idempotente, sobre el ledger durable existente.
- Validar proyecto, Run, etapa e intento; sanitizar la referencia de evidencia; impedir efectos operativos.
- Representar clasificación `confirmed`, `attempt`/`unverified` y `ambiguous` con vínculo al mismo Run y etapa.
- Hacer que la proyección temporal distinga `external_rescue`, la clave pública compatible `autonomous_recovery`, `governance_authorization` e intentos no confirmados, con desglose por actor y cobertura incompleta. El origen Watchdog permanece en el ledger y no se publica como una clave nueva del Dashboard.
- Mantener aislamiento por proyecto, concurrencia segura, reenvío idempotente y evidencia histórica inmutable.
- Entregar pruebas enfocadas de API/servicio/persistencia y una E2E real de API + proyección sin modelos pagos ni datos de producción.

**Non-Goals:**

- Ejecutar rescates, reanudar Runs, mutar estados, claims, worktrees o scheduler desde el registro.
- Inferir rescates por nombre de agente, ausencia de evento, cercanía temporal o retrospectiva.
- Crear un parser de alias, una cola, un tablero nuevo, backfill histórico o una nueva autoridad de Watchdog.
- Cambiar el diseño visual de Dashboard, la navegación de Trabajo Actual o el despliegue/producción.

## Decisions

### 1. Reutilizar el ledger de eventos por Run

Se agregará un tipo/payload de evento de intervención externa al registro durable existente, o los campos mínimos al modelo existente si la representación actual no permite conservarlos. La clave de idempotencia debe estar respaldada por una restricción única y la persistencia debe estar dentro de la transacción PostgreSQL del registro; los hechos nunca se actualizan para cambiar su historia.

Alternativa descartada: una tabla `external_rescues` separada. Duplicaría la autoridad de eventos, obligaría a reconciliar dos escritores y contradice el requisito de usar el registro durable existente.

### 2. Separar origen de identidad de agente

El payload distinguirá el origen/autoridad de la intervención (`external` frente a `watchdog`) y conservará el agente declarado solo como dato descriptivo. Watchdog seguirá escribiendo por su ruta existente; la nueva entrada externa no invoca Watchdog. La clasificación confirmada requiere acción y evidencia de resultado con el mismo Run, etapa e intento cuando exista.

Alternativa descartada: usar `actor_identity` o proveedor como señal de origen. Un mismo agente puede actuar bajo Watchdog o por fuera de él y esa identidad no prueba la autoridad.

### 3. Mantener la proyección fail-closed

`TemporalMultiseriesTelemetryService` leerá ambos conjuntos de hechos mediante sus lecturas por lote existentes, cruzará las claves de Run/etapa y conservará las categorías actuales. Solo la etapa con rescate externo confirmado deja de contar como autónoma; los registros sin resultado o contradictorios se reportan como no verificados y no alteran silenciosamente el denominador. La respuesta añadirá cobertura/contadores compatibles con el contrato existente, sin exigir una migración de la UI para declarar el hecho.

Alternativa descartada: rellenar ausencia de eventos como autonomía o atribuir por proximidad temporal. Ambas opciones falsean la métrica y violan la cobertura declarada.

### 4. Una guía operativa compartida, sin parser nuevo

La operación de registro se expondrá por el contrato autorizado ya usado por acciones/eventos del Run y se documentará en la skill/guía operativa común disponible para los asistentes. Los alias solo se usarán si el cliente ya los soporta; el backend no creará un intérprete de comandos ni una ruta específica por agente.

### 5. Migración conservadora y retirada

Antes de aplicar se verificará el esquema actual, escritores y consumidores. Si los campos existentes son suficientes, el cambio será de código y contrato sin migración. Si falta una clave/campo necesario, se añadirá una migración Alembic reversible y se mantendrán intactos eventos históricos. Removal Ledger: `RETAIN-WITH-REASON` para los escritores de Watchdog y la proyección vigente porque siguen siendo autoridades legítimas; `REMOVE` solo para duplicados concretos encontrados con consumidores comprobados. No se borrarán eventos, auditorías ni migraciones aplicadas.

## Risks / Trade-offs

- **[Riesgo]** El ledger actual puede no contener todos los campos de actor/evidencia requeridos. → Inspeccionar modelo, migraciones y consumidores antes de codificar; añadir solo campos mínimos con migración offline verificable.
- **[Riesgo]** Una entrada externa puede ser aceptada antes de que exista resultado observable. → Persistirla como intento/no verificada; confirmar únicamente con vínculo al mismo Run/etapa y no atribuir retrospectivamente.
- **[Riesgo]** El nombre de evento nuevo puede confundirse con Watchdog en consumidores históricos. → Usar origen explícito y preservar los tipos Watchdog; probar negativos de clasificación y regresión del servicio existente.
- **[Riesgo]** La cobertura fuera del mecanismo sigue siendo inobservable. → Exponer `coverage_limitations`/estado no verificado y no presentar ausencia como autonomía.
- **[Riesgo]** Datos de otro proyecto se mezclan en una consulta por lote. → Filtrar y validar por `project_id` + `run_id`, con prueba E2E de dos proyectos y reenvío idempotente.
- **[Riesgo]** Se expone información sensible en evidencia. → Aceptar solo referencias sanitizadas y redaccionadas; rechazar prompts, tokens y logs crudos en validación y respuestas.

## Migration Plan

1. Inspeccionar esquema, migraciones, writers, consumidores y fixtures del ledger; registrar el Removal Ledger y confirmar si la extensión requiere migración.
2. Implementar el contrato de registro autorizado e idempotente y su skill/guía común, sin activar scheduler ni rescatar Runs.
3. Integrar la lectura/clasificación en la proyección temporal y validar API/aislamiento de proyectos.
4. Ejecutar migración offline solo si existe cambio de esquema, seguida de pruebas enfocadas del Change y E2E privada con datos sintéticos; no tocar producción.
5. Si la validación falla, revertir únicamente la migración nueva y preservar los eventos existentes; no borrar historia ni editar registros previos.

## Change Removal Ledger

| Authority/consumer | Action | Reason/evidence |
| --- | --- | --- |
| `orchestration_stage_events` | RETAIN and extend | Existing unique `transition_key`, Run foreign key, Watchdog writers and temporal readers make this the only durable Run-event authority. |
| Watchdog diagnosis/recovery writers | RETAIN-WITH-REASON | They remain the authoritative `watchdog` origin and must stay distinct from external audit records. Focused Watchdog regression remains green. |
| `TemporalMultiseriesTelemetryService` | MODIFY | Existing projection is the sole Dashboard consumer; it now reads the new event type without creating a parallel metric source. |
| External intervention writer | ADD | The Change had no existing external writer; the new authenticated service is the single writer and shared guidance points to it. |
| `external_rescues` table, command parser, provider-specific routes | NONE | No such active consumer or authority exists; creating them would duplicate the ledger or expand scope. |
