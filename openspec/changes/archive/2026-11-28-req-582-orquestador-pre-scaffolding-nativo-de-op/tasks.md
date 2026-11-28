# Tasks

## 1. Preflight nativo e integración del despacho

- [x] 1.1 Extender el contrato mínimo del adaptador OpenSpec para observar `openspec/changes/<change_name>/`, resolver el schema configurado con fallback `spec-driven` y ejecutar `openspec new change <change_name>` solo cuando el directorio no exista; verificar con pruebas de adaptador que el comando, argumentos, worktree, schema, exit code y diagnóstico quedan observables.
- [x] 1.2 Integrar el preflight en la ruta `PROPOSING` de `src/minime/services/orchestration_coordinator.py` antes de `agent_runner.run`, preservando claims, identidad de candidato, recuperación y validación existentes; verificar con una prueba del coordinador que un fallo de inicialización no despacha al agente.
- [x] 1.3 Mantener la ruta existente sin cambios semánticos cuando el Change ya existe, incluyendo preservación de contenidos y hashes de `proposal.md`, `specs/`, `design.md`, `tasks.md` y `.openspec.yaml`; verificar con una prueba de no sobrescritura y una sola invocación del runner.

## 2. Pruebas enfocadas del contrato

- [x] 2.1 Crear o ajustar `tests/test_openspec_adapter.py` para cubrir Change ausente, schema explícito, fallback `spec-driven`, Change existente, ruta insegura y error no cero del CLI; verificar con `pytest tests/test_openspec_adapter.py`.
- [x] 2.2 Crear o ajustar `tests/test_orchestration_coordinator.py` para cubrir el orden preflight → `agent_runner.run`, entrega del árbol scaffolded, idempotencia y transición a `VALIDATING`; verificar con `pytest tests/test_orchestration_coordinator.py`.
- [x] 2.3 Añadir una prueba de integración enfocada que ejecute el CLI oficial en un worktree temporal real, observe la creación de `proposal.md`, `specs/`, `design.md`, `tasks.md` y `.openspec.yaml`, y confirme que una segunda preparación no modifica el árbol; verificar con el comando pytest del archivo de integración específico, sin ejecutar la suite completa.

## 3. Retiro seguro y validación del Change

- [x] 3.1 Censar callers, writers, fixtures y scripts de cualquier inicialización ad-hoc de Changes; retirar únicamente duplicados sustituidos por el adaptador oficial y actualizar sus tests; verificar con búsqueda estática y `pytest` sobre los archivos afectados.
- [x] 3.2 Ejecutar validación estricta del Change y conservar evidencia de la invocación y resultado: `openspec validate req-582-orquestador-pre-scaffolding-nativo-de-op --strict --no-interactive`; verificar exit code 0 y que los escenarios del delta permanecen cubiertos.
