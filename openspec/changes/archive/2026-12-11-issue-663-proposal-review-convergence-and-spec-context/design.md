## Context

Véase `proposal.md` para la motivación. La revisión alta ya produce veredictos estructurados, mantiene hallazgos y rondas en `stop_details`, y enruta correcciones mediante `_run_propose_correction`, que usa el workflow nativo Update. La reentrada de Propose conoce `pending_proposal_revision`; el agente recibe actualmente Request, herramientas de prueba y Change actual, pero no un índice de specs principales existentes.

Restricciones: conservar el parser estructurado y su fallo seguro; no permitir que una respuesta humana apruebe la propuesta; ejecutar Update y Propose con skills/workflows oficiales; no añadir estado durable ni imitar la semántica de OpenSpec.

## Goals / Non-Goals

**Goals:**

- Aplicar una única clasificación de convergencia a resultados válidos, contando como bloqueantes solo hallazgos `BLOCKER` o `MAJOR`.
- Hacer que el estado pendiente de revisión/corrección gobierne el orden de reentrada, y limpiar ese estado solo tras la corrección nativa completada.
- Añadir al contexto del autor un índice acotado de rutas de specs principales pertinentes, sin copiar su contenido ni cambiar los workflows.

**Non-Goals:**

- Cambiar revisión de código, formato del veredicto, límites configurables de rondas para hallazgos sustantivos, gates humanos, CLI OpenSpec, esquema de base de datos o despliegue.
- Inferir que una salida inválida equivale a una revisión limpia.

## Decisions

1. **Filtrar por severidad antes de contabilizar una ronda.** Normalizar únicamente el resultado ya validado por el parser. Si ningún hallazgo tiene severidad `BLOCKER` o `MAJOR`, limpiar el gate vigente y cualquier `pending_proposal_revision` residual en `stop_details` antes de avanzar a `READY_TO_APPLY`; no llamar a la ruta de corrección ni incrementar la ronda. Si existe al menos un hallazgo sustantivo, conservar el flujo acotado actual. Una salida inválida sigue la ruta técnica fail-closed. Alternativa descartada: usar solamente el veredicto `CHANGES_REQUIRED`, que mantendría bloqueantes los resultados `MINOR` descritos por el Issue.

2. **Dar precedencia a la revisión pendiente de corrección al reanudar.** Tratar `pending_proposal_revision` como condición de despacho de Update en la entrada de Propose, manteniendo el mismo Run, Change y worktree. No volver a entrar a despacho de reviewer mientras ese marcador siga pendiente. Eliminarlo solo al recibir resultado exitoso del Update; un Update fallido o incompleto conserva el bloqueo/recuperación existente. Alternativa descartada: volver a inferir el orden desde el estado de etapa o el último veredicto, que permitió la re-revisión prematura observada.

3. **Construir un inventario limitado de rutas, no un segundo contexto semántico.** En el worktree actual, recorrer archivos regulares `openspec/specs/*/spec.md` de forma determinista y seleccionar rutas cuya ruta o contenido de requisito comparta términos significativos con el título, descripción o conceptos de los artefactos del Change. Enviar como máximo 20 rutas relativas, en orden determinista, en un bloque identificado como inventario de solo lectura a Propose y Update. No incluir contenido completo de specs, no escribir archivos ni inventar relaciones; si no hay coincidencias, indicar que no se identificaron rutas relacionadas. Alternativa descartada: entregar todas las specs, que crea ruido, o mantener un índice persistente, que añade estado y riesgo de obsolescencia sin necesidad actual.

## Risks / Trade-offs

- [El filtrado léxico puede omitir una spec relacionada expresada con vocabulario distinto] → Mantener búsqueda determinista sobre rutas y texto de requisitos, preferir coincidencias explícitas de términos del Change y cubrir escenarios representativos; la autoridad para descubrir y modificar specs sigue siendo OpenSpec/agente.
- [Un `MINOR` puede ocultar un defecto mal clasificado por el revisor] → La instrucción del revisor define `MINOR` como nit no bloqueante; solo los hallazgos estructurados y válidos reciben este tratamiento y cualquier `BLOCKER`/`MAJOR` conserva el bloqueo.
- [Reentrada con Update sin completar podría perder el orden] → Mantener `pending_proposal_revision` hasta observar éxito del workflow nativo; validar que el reviewer no se despacha antes.

## Migration Plan

No requiere migración de datos ni despliegue. Cambia el coordinador y sus pruebas enfocadas; se integra por la ruta normal de Change y CI del proyecto.
