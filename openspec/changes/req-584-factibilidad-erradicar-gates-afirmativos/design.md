# Design

## Context

La motivación y el alcance funcional están en `proposal.md`; los contratos observables están en las dos delta specs del Change. La implementación existente concentra la comprobación de precondiciones de etapa en `NativeOrchestrationCoordinator._check_stage_feasibility`, que recopila de nuevo tareas y escenarios mediante `ProposalFeasibilityEvaluator`, compara hashes contra `complexity_assessment` y actualmente convierte cualquier discrepancia en un gate `proposal_feasibility`. El mismo coordinador ya congela el candidato limpio y con pruebas aprobadas antes de entrar en `VERIFYING`, y conserva diagnósticos en `stop_details` y en los eventos de etapa.

El cambio debe preservar la autoridad de OpenSpec, el SHA del candidato, las preguntas/opciones nativas y los gates humanos para decisiones materiales. No existe una migración de datos ni una nueva etapa: el diagnóstico no bloqueante se guarda en la evidencia durable ya asociada al Run.

## Goals / Non-Goals

**Goals:**

- Clasificar de forma determinista las discrepancias observadas durante la transición a `verify`, usando el inventario de tareas/escenarios, su contenido y la evidencia de tareas completadas.
- Permitir únicamente para una tarea ya completada cuyo texto cambió de forma descriptiva o cosmética, sin alterar IDs, dependencias, etapa, actor, precondiciones, escenarios ni requisitos, que Verify continúe sin `NEEDS_HUMAN` cuando la única acción disponible sea un acuse afirmativo.
- Registrar la observación, hashes y diagnóstico de la clasificación en la auditoría/diagnóstico existente, manteniendo la trazabilidad del candidato y permitiendo que Verify inspeccione el código real.
- Mantener el gate actual, su pregunta vigente, diff observable y valores de opciones nativas para divergencias sustantivas o evidencia ambigua.
- Cubrir ambos caminos con pruebas unitarias enfocadas en el evaluador y el coordinador.

**Non-Goals:**

- No cambiar el contrato de OpenSpec, generar o fusionar artefactos, ni crear un workflow sustituto.
- No inferir arquitectura mediante un LLM, aceptar automáticamente cambios de `specs/`, requisitos, escenarios o alcance, ni convertir una autorización humana material en una heurística.
- No añadir estados, tablas, migraciones, proveedores, flags globales o endpoints.
- No sustituir la verificación nativa del implementador ni afirmar E2E real mediante mocks; las pruebas de este Change validan el enrutamiento y los datos persistidos, mientras Apply/Verify aportan la evidencia de integración real.

## Decisions

### 1. Clasificación en la autoridad de factibilidad, enrutamiento en el coordinador

Se añadirá al componente existente `ProposalFeasibilityEvaluator` una decisión/resultado pequeño para clasificar discrepancias de tareas y escenarios. El evaluador recibirá los hechos ya recopilados por `collect_inputs` y el assessment guardado, y devolverá una clasificación explícita (refinamiento descriptivo, divergencia sustantiva o no determinable) junto con los elementos afectados y hashes/detalle observado.

`NativeOrchestrationCoordinator._check_stage_feasibility` seguirá siendo responsable de transicionar, persistir el diagnóstico y construir el gate. Si la clasificación es un refinamiento descriptivo seguro para `verify`, limpiará únicamente un gate previo de factibilidad de la misma transición, registrará la observación en `stop_details`/evento disponible y devolverá `None`; el bloque existente de `VERIFYING` continuará entonces con la invocación nativa del implementador. Si es sustantiva o no determinable, reutilizará la ruta de gate actual.

Esto evita duplicar la regla entre servicios y conserva la separación entre evaluación de evidencia y coordinación de etapas. Se descarta un clasificador libre basado en texto de agente porque no ofrecería una decisión reproducible ni un fail-closed ante ambigüedad.

### 2. Criterios conservadores para un refinamiento descriptivo

La clasificación autónoma solo será elegible si se cumplen simultáneamente estas invariantes:

- la etapa evaluada es `verify` y todas las tareas aplicables ya constan completadas;
- el inventario de tareas conserva exactamente sus IDs y no cambia el inventario de escenarios;
- el cambio está limitado al texto descriptivo de una o más tareas completadas, después de aplicar la normalización canónica existente;
- no cambian actor, etapa de ejecución, dependencias, precondiciones, referencias de capacidad, estado de tarea ni contenido de `specs/`;
- existe evidencia de que la única acción ofrecida es el acuse de proceder, sin una alternativa técnica o de diseño divergente.

Un cambio de escenario, requisito, ID, dependencia, precondición, tarea pendiente, alcance o cualquier comparación no determinable permanecerá bloqueante. La normalización no se ampliará para ocultar cambios semánticos; si no se puede demostrar equivalencia, se conserva el gate.

### 3. Diagnóstico no bloqueante sin alterar la autoridad del gate

El diagnóstico incluirá la transición, candidato, IDs afectados, hashes anterior/actual, clasificación y motivo de que no se creó gate. Se escribirá en la estructura de diagnóstico/auditoría existente de la corrida y se conservará con el candidato; no se marcará `human_gate`, `stop_outcome` ni el estado de la corrida como `NEEDS_HUMAN`.

Cuando ya exista un gate de factibilidad de `verify` por la misma observación, se eliminará solo al confirmar la clasificación segura. No se consumirán respuestas humanas ni se marcará `feasibility_overridden`: el avance es una decisión determinista sobre evidencia, no una autorización del operador.

### 4. Pruebas enfocadas y evidencia de integración

Se añadirán pruebas unitarias para la clasificación en `tests/test_proposal_feasibility.py` (o el módulo focal equivalente si el árbol de pruebas existente requiere conservar su agrupación) y para `_check_stage_feasibility`/el avance a `VERIFYING` en `tests/test_orchestration_coordinator.py`. Cubrirán refinamiento seguro, cambio sustantivo de `specs`/escenario y caso ambiguo, verificando tanto la ausencia/presencia de `NEEDS_HUMAN` como el diagnóstico y los hashes.

Las pruebas unitarias podrán usar dobles para aislar persistencia y Git. La tarea de Apply/Verify deberá ejecutar la suite acotada pertinente y, si el flujo invoca Verify nativo, conservar la evidencia observable de invocación, resultado, SHA y estado limpio; ningún mock se presentará como prueba E2E.

### 5. Retirada y compatibilidad

La ruta antigua que convierte indiscriminadamente toda discrepancia en gate queda sustituida dentro del mismo método; no se conservará un fallback silencioso ni un flag de compatibilidad. Se mantienen los campos históricos de payload y los gates sustantivos para que los registros existentes sigan siendo legibles. No hay escritores, tablas ni migraciones que retirar: la auditoría existente sigue siendo la autoridad.

## Risks / Trade-offs

- **[Riesgo] Un cambio semántico podría parecer textual.** → Comparar también estructura, escenarios, requisitos, actor, etapa, dependencias, precondiciones y estado; cualquier duda se clasifica como sustantiva/no determinable y queda en gate.
- **[Riesgo] Se podría limpiar un gate legítimo anterior.** → Limpiar solo gates de `proposal_feasibility` cuyo `blocked_transition` sea `verify` y después de obtener una clasificación segura con el mismo candidato; conservar los demás gates y eventos.
- **[Riesgo] El diagnóstico no bloqueante se perdería al reanudar.** → Guardarlo en `stop_details` y en el mecanismo de evento/auditoría ya usado por la corrida, con candidate SHA y hashes, y probar su persistencia en el coordinador.
- **[Riesgo] La suite focal no detectaría una regresión del workflow nativo.** → Mantener como criterio de Apply/Verify la invocación real del workflow OpenSpec del implementador y la comprobación del SHA limpio, ejecutando los checks declarados pertinentes al Change.

## Migration Plan

1. Implementar la clasificación y el enrutamiento en el Change activo, reutilizando las estructuras de evaluación, diagnóstico y gate existentes.
2. Ejecutar validación OpenSpec y las pruebas unitarias focales; después comprobar Apply/Verify nativos sobre el mismo candidato, con evidencia de invocación, resultado y SHA.
3. No se requiere migración de base de datos ni despliegue productivo. Runs históricos con payloads antiguos permanecen válidos; la nueva lógica solo se aplica al reevaluar una transición futura.
4. Para rollback, revertir el commit del candidato mediante la ruta Git autorizada. La persistencia anterior no requiere transformación porque no cambian estados ni contratos de payload; ante evidencia ambigua, el comportamiento seguro es conservar el gate.

## Open Questions

No quedan preguntas diferibles que cambien las specs, el enfoque o la descomposición de tareas.
