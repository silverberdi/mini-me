# Design

## Context

See `proposal.md` and the three delta specs. El checkout actual instala OpenSpec `1.9.0` con Node 20 en `.github/workflows/pr-validation.yml`. `src/minime/adapters/openspec.py` ya observa la CLI e inicializa integraciones oficiales; `src/minime/services/canonical_capabilities.py` y `src/minime/services/agent_runner.py` resuelven skills/workflows; `ProjectCatalogService` expone capacidades de proveedor, modelo y harness. La migración debe ampliar esas autoridades sin crear un generador semántico ni mezclar proveedor, modelo, ejecutor o workflow.

## Goals / Non-Goals

**Goals:**

- Fijar la dependencia exacta de OpenSpec y el requisito de Node únicamente donde la CLI sea invocada.
- Obtener evidencia comparable por workspace de CLI, Node, integraciones oficiales y personalizaciones.
- Hacer que readiness y el catálogo de agentes fallen cerrados ante runtime incompatible o workflow no verificable.
- Preparar una preview aislada, un piloto privado y una reversión explícita sin tocar runs activos.
- Mantener el ciclo OpenSpec nativo y los gates existentes para Codex y Antigravity.

**Non-Goals:**

- No cambiar la semántica de proposal/spec/design/tasks ni reimplementar workflows OpenSpec.
- No introducir un proveedor nuevo, un modelo fijo, un executor global ni una segunda API.
- No migrar siete repositorios en esta etapa, no desplegar, no reiniciar scheduler y no ejecutar trabajo pagado.
- No modificar servicios ajenos cuyo runtime Node no invoque OpenSpec.

## Decisions

1. **Usar un adaptador de compatibilidad sobre las autoridades existentes.** Extender `OpenSpecAdapter.inspect_cli()` e `inspect_integrations()` para devolver una identidad estructurada y validar el mínimo requerido de 2.4.1/Node 22.20.0. Reutilizar `ProjectCatalogService`, `canonical_capabilities` y los gates de readiness en vez de crear un detector paralelo. La alternativa de leer solo `package.json` o confiar en la terminal se rechaza porque no prueba el binario efectivo del proceso.

2. **Pin explícito en CI y en el runtime de invocación.** Cambiar el job que hoy instala `@fission-ai/openspec@1.9.0` y usa Node 20 a una referencia exacta de `2.4.1` y Node `22.20.0` o una restricción equivalente verificable. El backend debe comprobar la CLI que realmente resolverá el proceso, no solo una variable o documentación. No se actualizarán jobs que no invoquen OpenSpec.

3. **Resolver por capacidades observadas, no por nombres históricos.** El catálogo conservará `provider_id`, `model_id`, `harness_id`, rol y operación como campos distintos. El resolver seleccionará el workflow oficial disponible para ese harness y versión; si OpenSpec 2.4.1 cambia formato, path o comando y no existe una integración oficial compatible, el perfil será `NOT_READY`/bloqueado. No habrá alias ni prompt sustituto.

4. **Preview con compare-and-preserve.** Para Mini me y el piloto, preparar una copia autorizada desde el binding del repositorio, ejecutar el inicializador oficial en esa copia y comparar archivos, schemas, personalizaciones, historial y cambios abiertos antes de cualquier escritura. Un conflicto o una modificación concurrente detiene la migración; no se usa `--force`, reset ni limpieza automática.

5. **Evidencia en las estructuras existentes.** Reutilizar la evidencia de capacidades, diagnósticos de readiness y eventos/artefactos ya existentes para registrar ruta, versiones, hashes de integraciones, resultado, workspace y SHA. No añadir una tabla de backlog ni guardar secretos; si el modelo actual no soporta algún campo, el cambio debe extender el registro existente con la mínima forma compatible, no crear una persistencia paralela.

6. **Piloto antes de la expansión.** El piloto privado será un workspace desechable y aislado con un Change mínimo. La evidencia debe mostrar invocación, resultado y efecto de preparar/continuar, propose, apply, verify y archive. Codex y Antigravity se cubren solo cuando estén configurados y disponibles; una capacidad ausente se reporta como no verificada, no se sustituye con mocks como prueba de agente real.

7. **Rollback conservador.** Conservar la referencia anterior `1.13.1` y los archivos previos hasta que el piloto sea aprobado. No modificar un workspace con run activo. La reversión debe restaurar únicamente archivos cuya identidad/hash anterior esté verificada y dejar evidencia del motivo y resultado.

## Risks / Trade-offs

- [OpenSpec 2.4.1 cambia la ubicación de skills o comandos] → detectar capacidades oficiales reales antes de resolver perfiles; bloquear si faltan.
- [La CLI del shell difiere de la del proceso Mini me] → ejecutar la inspección desde el mismo entorno/resolución del proceso y registrar ruta efectiva.
- [Personalizaciones o Changes abiertos colisionan con el inicializador] → preview aislada, comparación de hashes y fail-closed sin `--force`.
- [Un workspace remoto no está disponible o tiene un run activo] → no inventar evidencia ni mutarlo; registrar `NOT_VERIFIED` y conservar la versión anterior.
- [Se mezclan proveedor, modelo y harness en la migración] → mantener identidades separadas en catálogo, perfil, evidencia y pruebas.
- [La validación CI verde no prueba el ciclo real] → exigir piloto privado con trazas de invocación, resultados y efectos por etapa.

## Migration Plan

1. Inventariar Mini me, CI y los siete bindings mediante acceso de solo lectura, identificando runtime efectivo y personalizaciones sin imprimir secretos.
2. Crear una copia aislada de Mini me y un workspace piloto; fijar allí OpenSpec 2.4.1/Node compatible, ejecutar la preview oficial y revisar el diff.
3. Adaptar el detector, instalador, catálogo, resolver y gates; ejecutar pruebas enfocadas y validar que un workspace incompatible queda bloqueado.
4. Probar el ciclo privado completo y registrar la evidencia real disponible; detenerse ante cualquier conflicto o fallo.
5. Solo con piloto aprobado y ventana explícita, preparar PRs separados por repositorio para la migración gradual. El despliegue y cualquier ejecución contra los siete proyectos quedan fuera de este Change hasta esa autorización.

Rollback: detener la expansión, conservar los workspaces intactos y restaurar la versión anterior únicamente en la copia/branch con identidad verificada. No se hace rollback destructivo sobre un run activo.
