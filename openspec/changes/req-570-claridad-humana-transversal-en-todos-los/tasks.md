# Tasks

## 1. Inventario y contrato de presentación humana

- [x] 1.1 Inventariar todos los constructores de `human_payload` y sus consumidores en OrchestrationCoordinator, ProposalFeasibilityService, Apply checkpoint recovery, Verify/review y autorización de presupuesto; verificar mediante búsqueda reproducible que cada escritor del catálogo queda mapeado a un consumidor y a una familia de gate.
- [x] 1.2 Definir el contrato interno compatible de proyección humana, conservando `question`, `options`, valores de respuesta, identificadores de gate y datos de idempotencia; verificar con pruebas de contrato que la proyección agrega resumen funcional, etapa/candidato, `affected_items`/`pending_items`, referencias o extractos y consecuencias sin alterar los campos nativos.
- [x] 1.3 Implementar el servicio/helper pequeño de normalización y resolución de contexto usando los lectores existentes de Change, tasks y specs; verificar con pruebas unitarias que un elemento resoluble incluye texto completo y referencia navegable o extracto acotado, y que una referencia no resoluble produce diagnóstico explícito en español sin inventar contenido ni desbloquear el Run.

## 2. Enriquecimiento de gates del backend

- [x] 2.1 Enriquecer los gates de Explore, propuesta, factibilidad, corrección y revisión de propuesta con contexto funcional, tareas/precondiciones completas, origen del artefacto y consecuencias de cada opción; verificar con pruebas enfocadas de OrchestrationCoordinator y ProposalFeasibilityService que los valores nativos y la autoridad de respuesta permanecen intactos.
- [x] 2.2 Enriquecer los gates de Apply, escalamiento y recuperación de checkpoint con candidato, intentos/límite, evidencia de pruebas, trabajo pendiente y disposición de recuperación; verificar con pruebas enfocadas de ApplyCheckpointRecovery que cada opción explica reintento acotado, preservación/descarte y estado persistido, manteniendo el comportamiento fail-closed.
- [x] 2.3 Enriquecer los gates de Verify, discrepancias y hallazgos de revisión independiente con requisito afectado, evidencia observada, corrección esperada y ubicación de fuente; verificar con pruebas enfocadas de review/verdict que un hallazgo ambiguo conserva el Run detenido y no se transforma en aprobación.
- [x] 2.4 Enriquecer el camino existente de autorización de presupuesto cuando emita `human_payload`, explicando costo, autorización requerida y estado durable resultante sin resolver la autorización; verificar con la prueba del servicio de presupuesto que la opción conserva su valor autorizado y que el rechazo o falta de contexto permanece detenido.
- [x] 2.5 Añadir una aserción/regresión en la frontera común para que todos los escritores cubiertos entreguen la forma humana mínima o un fallback legible; verificarla con una matriz de fixtures por familia de gate, incluyendo un payload legado incompleto y sin introducir una nueva tabla, estado o implementación de OpenSpec.

## 3. API y presentación PWA

- [x] 3.1 Exponer la proyección enriquecida desde la proyección existente de runs sin cambiar la ruta de respuesta ni el esquema PostgreSQL; verificar con una prueba de API que Dashboard y Trabajo actual reciben los campos humanos, conservan los datos crudos y muestran el gate como detenido cuando falta contexto.
- [x] 3.2 Actualizar `human-gate-presentation.ts` para normalizar payloads completos, legados e incompletos con fallback seguro en español; verificar con las pruebas unitarias frontend pertinentes que nunca se muestran identificadores aislados ni se inventan títulos, enlaces, consecuencias o transiciones.
- [x] 3.3 Actualizar el componente de gate de Trabajo actual y el enlace del Dashboard para mostrar qué ocurrió, por qué se requiere atención, etapa/candidato, elementos afectados, fuentes, consecuencias y pregunta/valores nativos distinguibles; verificar con pruebas de componente que la respuesta sigue usando la ruta autorizada y que la UI no infiere transiciones.

## 4. Evidencia de integración y cierre técnico

- [x] 4.1 Añadir pruebas backend enfocadas para propuesta/factibilidad, Apply/recuperación, Verify/review, presupuesto y evidencia incompleta; verificar ejecutando únicamente los módulos o archivos de pytest pertinentes al Change y comprobando código de salida 0 y efectos observables en el payload/estado detenido.
- [x] 4.2 Añadir pruebas frontend enfocadas para normalización y renderizado del gate; verificar ejecutando únicamente los archivos de test frontend pertinentes al Change y el build frontend configurado, ambos con código de salida 0.
- [x] 4.3 Implementar un escenario Playwright real sobre la UI servida que observe el payload enriquecido, compruebe texto humano de elementos/opciones/fuente, envíe la respuesta por el endpoint existente y observe la resolución autoritativa del gate; verificarlo con `npm --prefix frontend run test:e2e -- <spec-pertinente>` ejecutado por el executor durante Apply o Verify, registrando resultado observado y sin delegar navegación al operador.
- [x] 4.4 Revisar y retirar dentro del alcance cualquier formateador, consumidor o prueba de gate legado que quede suplantado por la proyección común, sin borrar historia ni cambiar autoridad nativa; verificar mediante búsqueda de consumidores y la suite enfocada que no quedan salidas crudas cubiertas ni regresiones en idempotencia, candidato, permisos o fail-closed.
