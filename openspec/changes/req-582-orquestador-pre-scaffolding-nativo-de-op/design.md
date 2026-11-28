# Design

## Context

La ruta actual de Propose está repartida entre `src/minime/services/orchestration_coordinator.py` y `src/minime/adapters/openspec.py`. El coordinador ya resuelve y despacha workflows nativos, comprueba artefactos y ejecuta validación; el adaptador encapsula operaciones del CLI OpenSpec. La brecha ocurre antes del despacho: `openspec status` puede observar un Change inexistente cuando el agente no materializó el scaffold. Véase `proposal.md` y el delta `specs/openspec-native-propose/spec.md` para el contrato observable.

Restricciones: el worktree/candidato ya está aislado y su identidad pertenece al Run; OpenSpec es la autoridad de los artefactos; mini me no escribe contenido semántico ni sustituye el workflow del agente; no se agregan estados durables, migraciones ni dependencias externas.

## Goals / Non-Goals

**Goals:**

- Encapsular en el adaptador la inicialización oficial de un Change ausente, usando el schema configurado o `spec-driven`.
- Ejecutar ese preflight una sola vez, después de verificar el worktree canónico y antes de `agent_runner.run`.
- Tratar la existencia previa del directorio como estado ya satisfecho y preservar sus archivos y hashes.
- Propagar fallo, salida y diagnóstico del CLI sin convertirlo en éxito narrativo; impedir el despacho si la inicialización falla.
- Conservar la validación estricta, la evidencia de invocación y la recuperación existente de Propose.

**Non-Goals:**

- Generar o editar `proposal.md`, `design.md`, `tasks.md`, specs o `.openspec.yaml` fuera del CLI oficial.
- Cambiar la semántica de Explore, Update, validación, complejidad, revisión independiente o Apply.
- Introducir un scheduler, un lock nuevo, una tabla, una migración, una API pública o soporte para otro proveedor.
- Reparar retrospectivamente worktrees de Runs anteriores ni ejecutar agentes, despliegues o acciones pagas.

## Decisions

### 1. Preflight en la frontera del adaptador y despacho en el coordinador

El coordinador conserva la secuencia de etapa y llama a una operación pequeña del `OpenSpecAdapter` antes del runner. El adaptador valida rutas y ejecuta el CLI; el coordinador decide si el Run puede avanzar y registra la evidencia de etapa. Esto mantiene SRP y evita que el adaptador conozca estados de orquestación.

Alternativa descartada: ejecutar `openspec new change` dentro del agente o en un script del coordinador. No garantiza que el agente reciba el árbol inicializado y violaría la autoridad del CLI/workflow nativo.

### 2. Existencia del directorio como condición de idempotencia

La observación de `openspec/changes/<change-name>/` precede al comando. Si existe como directorio válido, el adaptador devuelve un resultado satisfecho sin escribir. No se inspeccionan ni regeneran archivos existentes. Si la ruta existe pero no es un directorio o contiene una condición insegura, la operación falla de forma explícita y preserva el worktree para recuperación.

Alternativa descartada: ejecutar siempre `openspec new change` y tolerar el error de “already exists”; podría modificar, rechazar o dejar ambiguo el estado de artefactos preexistentes.

### 3. Schema resuelto por configuración, con fallback oficial

El valor de schema se obtiene de la configuración OpenSpec del worktree/proyecto y, cuando está ausente, se usa `spec-driven`, igual que el CLI. La invocación debe conservar argumentos estructurados y salida/exit code observables. No se hardcodean proveedores ni workflows de agente.

Alternativa descartada: crear un `.openspec.yaml` propio o pasar una plantilla de schema desde mini me; eso duplicaría la autoridad de configuración y podría producir un scaffold incompatible.

### 4. Fallo cerrado y compatibilidad con recuperación existente

Un error de resolución del CLI, un exit code distinto de cero o una salida ambigua impide llamar al runner y se entrega al flujo existente de diagnóstico/recovery. La reentrada vuelve a observar el directorio antes de repetir; no se repite una creación ya observable ni se sobrescriben artefactos. No se añade un estado de Run nuevo.

## Risks / Trade-offs

- [CLI no instalado o schema inválido] → el preflight falla cerrado con stdout/stderr y exit code; el Run conserva candidato y ruta de recuperación.
- [Carrera entre dos despachos] → el claim de invocación de etapa existente sigue siendo la autoridad de exclusión; el adaptador no crea locks paralelos. La segunda entrada observa el estado antes de actuar.
- [Directorio creado parcialmente por un proceso interrumpido] → no se regeneran archivos; se conserva el estado para que el workflow nativo o la recuperación autorizada lo diagnostique.
- [Tests unitarios sobrestiman integración] → además de mocks del runner/CLI, Apply/Verify debe ejecutar las pruebas enfocadas y observar la invocación real del CLI en el worktree aislado, sin presentar mocks como E2E.

## Migration Plan

No hay migración de base de datos ni despliegue dentro de este Change. En Apply se incorporará la operación al camino de Propose, se migrarán las pruebas existentes al preflight y se retirarán únicamente helpers o aserciones obsoletos que intenten inferir éxito sin scaffold. La reversión consiste en restaurar el commit del candidato; no se deben borrar Changes ni artefactos históricos.

## Removal Ledger

| Elemento | Acción | Evidencia requerida |
| --- | --- | --- |
| Escritura ad-hoc de artefactos de Propose | `NONE` si no existe; `REMOVE` solo para cualquier ruta que se encuentre durante el censo y duplique `openspec new change` | búsqueda de writers/scripts, diff y pruebas enfocadas |
| Comprobación/dispatch existente de Propose | `MIGRATE` al preflight único, preservando validación y recuperación | tests red/green y una sola invocación observable |
| Artefactos OpenSpec, historial y Run/candidate evidence | `RETAIN-WITH-REASON` | son fuentes de autoridad e historia; no son código sustituido |

