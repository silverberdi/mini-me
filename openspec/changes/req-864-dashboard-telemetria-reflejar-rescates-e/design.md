# Design

## Context

La propuesta modifica dos contratos existentes (ver `proposal.md` y sus delta specs). `TemporalMultiseriesTelemetryService` ya clasifica eventos externos confirmados por Run/etapa y separa Watchdog; `ExternalRunInterventionTelemetryService` valida, sanea y persiste esos hechos de forma append-only. `StageBottleneckService` ya reconcilia intervalos de trabajo, capacidad, gates humanos y esperas observadas, pero no tiene una categoría propia para la espera de rescate externo.

La autoridad permanece en los registros de #836. Las referencias del Run #837 sirven como casos de verificación, no como una segunda fuente ni como permiso para reconstruir intervalos desde PRs, logs o texto narrativo.

## Goals / Non-Goals

**Goals:**

- Exponer conteo externo confirmado y duración externa medida en las proyecciones existentes, con identidad de Run/etapa y estados de cobertura explícitos.
- Añadir una categoría de espera externa al desglose por etapa y mantenerla separada de ejecución activa, aprobación humana, capacidad y cobertura desconocida.
- Mantener lecturas por lote/request-scoped, idempotencia, no-data y clasificación autoritativa existentes.
- Probar los tres rescates de referencia y los casos de ausencia, intervalos incompletos, solapamientos y separación Watchdog/gobernanza.

**Non-Goals:**

- No crear un registro paralelo de rescates, migrar datos históricos no medidos ni inferir marcas temporales.
- No cambiar la pausa `disabled`, el ciclo de autorización, el comportamiento de Watchdog ni la vista de Historial de #837.
- No desplegar, cerrar el Issue, ejecutar scheduler ni convertir PRs en autoridad de telemetría.

## Decisions

1. **Reutilizar la evidencia inmutable de #836.** El servicio leerá eventos externos ya validados y filtrará por Run, etapa, `classification=confirmed` y `origin=external`; la identidad de proveedor/actor, la proximidad temporal y los PRs no podrán crear una observación.
   - Alternativa descartada: escanear logs/PRs para backfill; no es autoritativo y contradice el contrato de no inferencia.

2. **Representar rescate como medida/categoría explícita.** Se ampliarán los contratos de punto/serie y de etapa para que el conteo externo y la espera externa tengan claves estables, etiquetas y cobertura, sin reutilizar `human_approval_wait`, `effective_work` ni `autonomous_recovery`.
   - Alternativa descartada: sumar el rescate a `other_observed_wait`; ocultaría la distinción que el Issue exige.

3. **Medir duración solo con un par válido de límites.** La proyección aceptará únicamente un inicio y un fin autoritativos, con fin no anterior al inicio; intervalos incompletos o contradictorios se excluyen de la suma y se reflejan como cobertura incompleta/no-data. Los intervalos válidos se recortan a la ventana y se fusionan con la misma regla de no doble conteo usada por cuellos de botella.
   - Alternativa descartada: usar `created_at` del evento de registro como inicio o la duración total del Run; ambos inventarían precisión y mezclarían espera con trabajo.

4. **Conservar la semántica de no-data.** El valor cero solo se emitirá cuando la fuente autoritativa mida explícitamente cero; ausencia de registro o falta de límites mantiene `no_data`/cobertura sin observación. La UI mostrará esa señal sin convertirla en cero.
   - Alternativa descartada: rellenar buckets vacíos con cero para hacer líneas continuas; contradice la telemetría confiable existente.

5. **Cargar evidencia sin N+1.** Se reutilizará el preload/request-scoped UoW y se incorporarán los registros de rescate a la lectura por conjunto de Runs; la clasificación y agregación serán funciones puras pequeñas sobre datos cargados. No se añadirá un repositorio ni una API paralela.
   - Alternativa descartada: consultar cada rescate dentro del bucle de Run/etapa; degrada la proyección y contradice el requisito de batch loading.

6. **Compatibilidad UI hacia adelante.** Los DTOs conservarán campos existentes y añadirán datos opcionales/estables; el Dashboard reutilizará Chart.js y el estado de filtros actual, mostrando leyendas y cobertura para la nueva categoría. Si una respuesta antigua no contiene la categoría, la UI mantiene el comportamiento vigente.
   - Alternativa descartada: reemplazar las gráficas o cambiar escalas globales; aumentaría el alcance y rompería la paridad existente.

## Risks / Trade-offs

- [Riesgo] Los registros históricos de referencia pueden carecer de uno de los límites del rescate → [Mitigación] mostrar el rescate contado pero duración no medida, conservar la limitación de cobertura y verificar que no se fabrique tiempo.
- [Riesgo] Un intervalo externo puede solaparse con un gate o ejecución → [Mitigación] mantener categorías de origen, reconciliar solapamientos por etapa y no sumar un mismo tramo dos veces.
- [Riesgo] El shape del DTO cambia para consumidores existentes → [Mitigación] campos opcionales con defaults compatibles y pruebas de contrato API/frontend acotadas.
- [Riesgo] La autoridad #836 no está disponible para una ventana → [Mitigación] fail-closed con no-data; no usar logs, PRs ni identidad del agente como sustituto.

## Migration Plan

No se requiere migración de base de datos: se reutilizan eventos existentes. Apply añadirá la proyección, serialización y presentación; Verify ejecutará únicamente pruebas unitarias de los servicios/DTOs y specs E2E del Dashboard definidos en `tasks.md`. Rollback consiste en retirar los campos/categorías del Change sin modificar los hechos append-only de #836.
