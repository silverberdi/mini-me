# Tasks

## 1. Clasificación determinista de discrepancias

- [x] 1.1 Inspeccionar y reutilizar las estructuras existentes de evaluación, inventario, normalización y hashes en `ProposalFeasibilityEvaluator`, verificando con la suite focal de `tests/test_proposal_feasibility.py` que no se cambian los contratos de entrada ni se aceptan cambios no observables.
- [x] 1.2 Implementar la clasificación fail-closed de discrepancias para distinguir refinamientos descriptivos de tareas completadas, divergencias sustantivas y casos no determinables; verificar con `pytest tests/test_proposal_feasibility.py` los casos de IDs, escenarios, requisitos, dependencias, precondiciones, actor, etapa, estado e inventario alterados.
- [x] 1.3 Cubrir el refinamiento cosmético o descriptivo posterior a la finalización de tareas, conservando los hashes anterior/actual, elementos afectados y motivo de clasificación; verificar con `pytest tests/test_proposal_feasibility.py` el diagnóstico observable y la ausencia de autorización implícita.

## 2. Enrutamiento seguro hacia Verify

- [x] 2.1 Integrar la clasificación en `NativeOrchestrationCoordinator._check_stage_feasibility` para que solo una discrepancia descriptiva elegible en la transición `verify`, con todas las tareas completadas y únicamente un acuse afirmativo disponible, avance sin crear `NEEDS_HUMAN`; verificar con `pytest tests/test_orchestration_coordinator.py` la transición a `VERIFYING` y la preservación del diagnóstico.
- [x] 2.2 Mantener la ruta de gate para divergencias sustantivas, ambigüedad, tareas pendientes o cambios en `specs/`, escenarios, alcance, dependencias o precondiciones, incluyendo pregunta vigente, opciones nativas, evidencia y diff observable cuando exista; verificar con `pytest tests/test_orchestration_coordinator.py` la presencia de `NEEDS_HUMAN` y la ausencia de avance prematuro.
- [x] 2.3 Limpiar únicamente un gate previo de `proposal_feasibility` asociado a la misma transición y candidato cuando la clasificación segura lo confirme, sin consumir respuestas humanas ni alterar otros gates; verificar con `pytest tests/test_orchestration_coordinator.py` la idempotencia y conservación de gates no relacionados.
- [x] 2.4 Persistir la observación no bloqueante en `stop_details` y el mecanismo de auditoría/evento existente con transición, candidato SHA, IDs afectados, hashes y clasificación; verificar con `pytest tests/test_orchestration_coordinator.py` los datos persistidos y su disponibilidad para Verify.

## 3. Compatibilidad con Verify nativo y retirada

- [x] 3.1 Confirmar que el avance conserva la precondición de workflow Verify nativo del mismo implementador y que ningún camino crea un sustituto, bypass o flag de compatibilidad; verificar con `pytest tests/test_orchestration_coordinator.py` los casos de capacidad Verify ausente y presente.
- [x] 3.2 Retirar dentro de la ruta sustituida la conversión indiscriminada de toda discrepancia en gate, conservando payloads históricos y campos opcionales sin escritores o estados paralelos; verificar con `pytest tests/test_proposal_feasibility.py tests/test_orchestration_coordinator.py` y revisión del diff que no quedan consumidores muertos ni fallback silencioso.

## 4. Integración y evidencia del workflow

- [x] 4.1 Ejecutar la validación OpenSpec nativa del Change y registrar su resultado junto con el SHA del candidato, sin crear verificadores semánticos paralelos; verificar el artefacto validado y el código de salida observable.
- [x] 4.2 Ejecutar Apply y Verify mediante los workflows oficiales sobre el mismo candidato y el mismo implementador, con las pruebas focales pertinentes y evidencia de invocación, resultado, archivos afectados, SHA y estado limpio; verificar que Verify inspecciona el código real y que un refinamiento descriptivo llega a `VERIFYING` sin gate afirmativo sintético.
