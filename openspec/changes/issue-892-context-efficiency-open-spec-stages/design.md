# Design

## Context

El issue define una auditoría transversal de construcción y transporte de contexto para las etapas OpenSpec. La autoridad continúa separada: GitHub aporta el ticket, OpenSpec los artefactos, Git la identidad del candidato, PostgreSQL la continuidad mínima y cada ejecutor conserva su transporte nativo. La propuesta se apoya en los contratos existentes de identidad/recovery de #880 y no los sustituye.

## Goals / Non-Goals

**Goals:**

- Introducir un contrato de paquete por etapa, con manifest de fuentes y medición sanitizada.
- Hacer explícita la diferencia entre contexto enviado, acceso local, recuperación bajo demanda y reservas de consumo.
- Permitir comparar redundancia, latencia y uso observado sin asumir equivalencia entre cuotas, tokens o costo.
- Conservar el mismo comportamiento de seguridad, independencia, claims/fencing, checkpoints y workflows nativos en Codex, Antigravity y OpenCode.
- Aplicar cambios únicamente en los builders/dispatch reales cuya redundancia se demuestre mediante captura en su frontera; documentar las rutas mínimas sin forzar una refactorización.

**Non-Goals:**

- Cambiar modelos, proveedores, roles, presupuestos, permisos, pools, timeouts o la semántica de OpenSpec.
- Crear un motor de prompts, un ledger paralelo, una cola, un ranking o un gate humano nuevo.
- Invocar modelos pagados, repetir revisiones, desplegar producción o alterar runs históricos/activos.

## Decisions

1. **Contrato por etapa, no un prompt universal.** Cada etapa declara categorías mínimas y fuentes opcionales. Esto evita copiar el contexto de revisión a Apply o el diff de código a Explore; una interfaz común de manifest mantiene la comparación entre ejecutores.

2. **Manifestes de evidencia, no contenido persistido.** Se registran hashes, tamaños, conteos, categorías, repeticiones y tiempos. Prompts completos, código, secretos y respuestas privadas quedan fuera de la telemetría. Se prefieren identificadores verificables y acceso al worktree bajo demanda.

3. **Observación separada de reserva.** La reserva conservadora de presupuesto se conserva como límite operativo; el uso/costo del proveedor solo se registra cuando existe respuesta observable. Ningún cálculo de `len(body)` o `max_tokens` se presenta como consumo real.

4. **Recuperación incremental con expansión fail-closed.** La ronda correctiva recibe la delta verificable y reutiliza identidad/claims/fencing de #880. Si la delta no basta, se repone contexto suficiente o se detiene con diagnóstico; no se recorta por ahorro ni se reejecuta una solicitud aceptada o ambigua.

5. **Validación por matrices y contraejemplos.** Las pruebas focalizadas compararán etapas y familias de ejecutor con fixtures sanitizados, incluyendo un caso normal y otro que obliga a consultar una dependencia. El contrato común se valida independientemente de la forma concreta de transporte.

6. **Tabla operativa de suficiencia.** Antes de recortar se documentará, por etapa y primera/ronda correctiva, la fuente obligatoria, si fue entregada o consultable, cómo se verifica lectura/vigencia y qué handoff produce. AGENTS.md, Contrato Rector, configuración OpenSpec, reglas de directorio, dependencias y decisiones humanas se consideran rectoras; no se sustituyen por límites de bytes, resúmenes o una lista heurística de specs.

7. **Captura en fronteras reales.** La instrumentación separará Mini me→CLI/harness de OpenCode→proveedor y de las señales nativas Codex/Antigravity. Cada request/turn mantiene identidad propia aunque comparta hash o cache; lo no expuesto queda `UNKNOWN`. La optimización modifica el constructor/dispatch real solo después de observar una discrepancia en esa misma ruta.

8. **Continuidad compatible.** La recuperación de una invocación original conserva identidad/efecto/resultado y reconcilia antes de reintentar; una corrección legítima recibe identidad nueva vinculada al intento anterior. Runs previos sin manifest no se reescriben: continúan con ausencia explícita y persistencia compatible.

## Risks / Trade-offs

- **[Riesgo]** Un manifiesto incompleto puede ocultar una repetición real. → **Mitigación:** correlacionar run, etapa, ronda, intento, request fingerprint y hashes, y declarar desconocido lo no observable.
- **[Riesgo]** Reducir contexto puede degradar calidad o seguridad. → **Mitigación:** contraejemplos obligatorios, validación de restricciones/decisiones y fallback fail-closed a contexto suficiente.
- **[Riesgo]** Diferencias de CLI/API impiden comparar transportes literalmente. → **Mitigación:** comparar categorías, identidad y evidencia común; mantener detalles específicos separados.
- **[Riesgo]** Instrumentación puede añadir latencia o datos sensibles. → **Mitigación:** metadatos acotados, hash antes de persistir, sin contenido, y medición focalizada de sobrecarga.
- **[Riesgo]** Un fixture del gateway se confunde con ahorro real del proveedor. → **Mitigación:** separar fronteras, declarar `UNKNOWN` y reservar afirmaciones de costo/cuota para respuestas o histórico observables.
