# Design: Acotar las E2E de implementación (`APPLY`/`VERIFY`) al alcance del Change (`#736`)

## Contexto y diagnóstico
En `Pilopia/multiplo#254`, la ejecución de `APPLY`/`VERIFY` superó el timeout del proveedor (`PROVIDER_TIMEOUT`) porque:
1. El prompt de `PROPOSE` en `src/minime/services/orchestration_coordinator.py` no prohíbe explícitamente emitir comandos de suite completa en `tasks.md` (`npm run test:e2e`, `npm run test`, `npm test`, `pytest` sin ruta).
2. `CandidateTestResolver.resolve` en `src/minime/services/candidate_test_resolver.py` selecciona un script genérico (`test:e2e`, `e2e`, `test`, `tests`) para `NODE_TEST` en lugar de acotar la ejecución a los archivos de prueba modificados o creados en `changed_paths` cuando no hay `project_checks` explícitos.
3. Los prompts de `APPLY` y `VERIFY` no instruyen de forma uniforme acotar las pruebas iniciales de implementación a los archivos/specs del Change.
4. `AGENTS.md` y `openspec/config.yaml` limitaban la regla de acotación a *"Changes verticales acotados"*, dejando ambigüedad para otros Changes.

## Decisiones de diseño

### 1. Guardia determinística en `PROPOSE` para `tasks.md`
- En `src/minime/services/orchestration_coordinator.py`:
  - Actualizar el prompt de `PROPOSE` (junto a `Scope rule for tasks.md:`) para exigir que toda tarea de verificación en `tasks.md` acote sus comandos a los archivos o specs del Change (por ejemplo `npm --prefix frontend run test:e2e -- <spec>`, `node --test <archivo>`, `pytest tests/test_<modulo>.py`) y prohíba comandos globales (`npm run test:e2e`, `npm run test`, `npm test`, `pytest` sin argumentos de ruta).
  - Añadir una validación determinística sobre el contenido de `tasks.md` generado durante `PROPOSE` que detecte y rechace comandos de suite completa sin acotación, fallando explícitamente (`fail-closed`) o exigiendo corrección antes de aprobar el artefacto.

### 2. Acotación en `APPLY`, `VERIFY` y `CandidateTestResolver`
- En `src/minime/services/orchestration_coordinator.py`:
  - Reforzar los prompts de `APPLY` y `VERIFY` para indicar explícitamente que la verificación inicial de implementación y pre-PR debe ejecutar únicamente las pruebas unitarias y E2E correspondientes a lo solicitado en el Change (dejando la regresión completa del repositorio únicamente para CI/staging post-PR si el proyecto la tiene).
- En `src/minime/services/candidate_test_resolver.py`:
  - Cuando `CandidateTestResolver.resolve` evalúe un proyecto Node/JS (`NODE_TEST`) sin `project_checks` explícitos y `changed_paths` contenga archivos de prueba JS/Node relevantes, priorizar una estrategia acotada a esos archivos específicos en vez de ejecutar la suite completa (`npm run test:e2e` / `npm run test` sin filtro).
  - Mantener intacto el comportamiento cuando existan `project_checks` explícitos configurados por el proyecto o cuando se trate de verificación explícita de suite completa fuera del flujo inicial del Change.

### 3. Alineación de `AGENTS.md` y `openspec/config.yaml`
- Actualizar `AGENTS.md` y `openspec/config.yaml` para establecer de forma general que todas las E2E iniciales de implementación (`APPLY`/`VERIFY`) y las tareas de verificación en `tasks.md` deben acotarse únicamente a lo solicitado en el Change.
- Corregir el formato YAML de la línea 38 en `openspec/config.yaml` (comillas adecuadas para evitar el warning de parseo de `openspec` CLI por el carácter `` ` ``).

## Riesgos y mitigaciones
- **Falsos positivos en el validador de `tasks.md`:** Un comando como `npm --prefix frontend run test:e2e -- tests/foo.spec.ts` contiene la subcadena `test:e2e`, pero sí está acotado tras `--`. La validación debe comprobar que el comando no esté "desnudo" (es decir, debe aceptar comandos que incluyan `-- <ruta/spec>` o rutas explícitas de archivo de test, y rechazar únicamente invocaciones sin acotación).
- **Proyectos Node con frameworks distintos (`playwright`, `node --test`, `vitest`, `jest`):** `CandidateTestResolver` puede acotar usando el script correspondiente pasando `-- <archivos>` o `node --test <archivos>` cuando los archivos de `changed_paths` correspondan a tests `.test.js`/`.spec.js`/`.spec.ts`/`.test.ts` detectables.
