# Design

## Context

La propuesta y las specs de este Change amplían la verificación determinista de un candidato ya identificado. El repositorio ya cuenta con `ChecksRunner` para ejecutar checks secuencialmente en el worktree aislado y producir `CheckResult` y `EvidenceDiagnostic`, además de `CandidateManifestService` y la coordinación de Apply / Verify en `orchestration_coordinator.py`. La solución debe reutilizar esas autoridades, mantener la identidad del candidato y no convertir a mini me en una implementación alternativa de OpenSpec.

El gate solo aplica cuando el changeset contiene archivos creados, modificados o eliminados bajo `alembic/versions/`. La decisión debe basarse en el diff/manifest del candidato y no en el contenido narrado por el agente. La ejecución ocurre dentro del worktree candidato, con el entorno de checks ya sanitizado y sin conexión a una base de datos; `--sql` genera el script offline. Los resultados se almacenan mediante el mismo mecanismo de evidencia de checks existente.

## Goals / Non-Goals

**Goals:**

- Detectar de forma determinista si el candidato toca `alembic/versions/` y, únicamente en ese caso, ejecutar `alembic upgrade head --sql` antes de declarar aprobada la verificación.
- Registrar comando exacto, salida redactada/limitada, código de salida, duración y SHA del candidato usando los modelos y repositorios de checks existentes.
- Detener el flujo inmediatamente ante un fallo de Alembic, conservar el diagnóstico exacto para la recuperación guiada del mismo Apply y mantener bloqueados push y PR1.
- Ejecutar la comprobación en Verify y en el pre-flight que reutilice la ruta de checks, evitando que una ruta alternativa pueda eludir el gate.
- Cubrir éxito y fallo local en `tests/test_candidate_verification.py`, incluyendo la ausencia de invocación de PR1 para el candidato incompatible.

**Non-Goals:**

- No ejecutar `alembic upgrade` contra una base real, ni cambiar el esquema de PostgreSQL, ni introducir una migración de mini me.
- No crear un analizador semántico de migraciones, un segundo runner, un nuevo estado durable o una ruta propia que sustituya los workflows OpenSpec nativos.
- No ampliar la selección a la suite completa del repositorio ni convertir checks CI remotos en una aprobación local.
- No cambiar la política de revisión independiente, merge, despliegue o cierre remoto.

## Decisions

### 1. El runner existente será la única autoridad de ejecución

Se añadirá al flujo de `ChecksRunner` una comprobación sintética, con nombre estable y comando `alembic upgrade head --sql`, después de resolver el changeset y antes de finalizar `ChecksRunResult`. La integración recibirá la lista de rutas modificadas (o la derivará de la manifest/diff ya generado) y reutilizará el mismo directorio de trabajo, entorno filtrado, confinamiento de proceso, timeout y límites de salida que los demás checks.

Alternativas consideradas: invocar Alembic directamente desde el coordinador (duplica política de procesos y permite que otras rutas lo omitan) o crear un servicio de `MigrationVerifier` separado (duplica persistencia y semántica de checks). Se elige la extensión mínima del runner porque concentra la secuencia y la evidencia ya existente.

### 2. La detección será por rutas del changeset, no por inspección del archivo

La condición será una coincidencia de ruta relativa normalizada cuyo prefijo sea `alembic/versions/`, incluyendo archivos nuevos, modificados y eliminados según el changeset que se verificará. El SHA y el conjunto de rutas se fijarán antes de ejecutar el comando; si la identidad del candidato no puede observarse o el diff es ambiguo, el resultado será fail-closed y no se intentará un PR.

Alternativas consideradas: ejecutar Alembic siempre (coste y falsos bloqueos para candidatos ajenos a migraciones) o buscar texto como `op.create_table` (frágil y fuera del contrato). Se elige la señal Git/manifest, que es observable y coincide con la condición de las specs.

### 3. La salida de Alembic será evidencia de check y entrada de recuperación

El resultado exitoso se guardará como `CheckResult` con el comando, código cero, duración, snippet de salida y SHA. Un fallo conservará stdout/stderr combinado y redactado con el límite normal, además de un `EvidenceDiagnostic` de `CHECKS` que identifique el comando y el error de Alembic. La ejecución secuencial se detendrá en el fallo; no se ejecutarán checks posteriores ni se considerará aprobado el lote.

La coordinación pasará esa evidencia a la recuperación nativa de Apply sobre el mismo Change, rama, worktree y candidato. El coordinador seguirá siendo responsable de no invocar push/preparación de PR1 cuando `ChecksRunResult.passed` sea falso; no se añade un flag de bypass.

### 4. El gate se ejecutará en los puntos ya usados por Verify/pre-flight

Se localizará el punto común donde `orchestration_coordinator.py` prepara y consume los checks del candidato. Ese punto suministrará rutas y SHA al runner tanto para Verify como para el pre-flight previo a PR1. Si alguna ruta existente ejecuta checks sin pasar por el runner común, se corregirá dentro de este Change para que comparta el mismo gate, sin crear una tercera implementación.

La apertura de PR1 permanecerá detrás del resultado completo de Verify y de sus pruebas pertinentes. Las pruebas de este Change sustituirán cualquier mock que solo compruebe que un método fue llamado por una aserción sobre comando, salida, código y decisión de no abrir PR1; los dobles seguirán limitados a fronteras externas no disponibles.

### 5. No se agregará persistencia ni configuración nueva

Se reutilizarán `check_results`, los repositorios/UoW y los campos de evidencia ya existentes. El nombre del check y su comando serán constantes del runner, no una nueva opción configurable que permita desactivar el requisito. El entorno continuará usando la allowlist de checks, `TMPDIR` aislado y el runtime existente; Alembic no recibirá URLs de base de datos para la generación offline.

## Risks / Trade-offs

- **[Alembic o una dependencia no está disponible en el worktree]** → registrar el diagnóstico con código no cero y fallar cerrado; no descargar dependencias ni degradar el gate.
- **[La ejecución offline falla por inspección de conexión o DDL inválido]** → conservar stderr/stdout exactos en la evidencia y devolverlo a Apply; no avanzar a PR1.
- **[El diff y el SHA dejan de corresponder durante la verificación]** → invalidar el resultado por identidad de candidato y exigir reanudación/verify sobre el mismo candidato observado, sin reutilizar evidencia obsoleta.
- **[Salida extensa o contiene secretos]** → aplicar la redacción y límite de salida existentes; persistir solo el snippet seguro y mantener el código de salida/duración.
- **[Un punto de entrada de pre-flight no usa el runner común]** → añadir una prueba de regresión que demuestre el bloqueo antes de PR1 y retirar la ruta duplicada dentro del mismo Change.

## Migration Plan

No hay migración de datos ni despliegue productivo. La implementación se aplica en el worktree del candidato. Primero se conecta la detección de rutas al runner y después la coordinación de Verify/pre-flight; luego se ejecutan las pruebas focales del candidato, incluidos los casos compatible e incompatible. Solo con código cero de Alembic y de las pruebas pertinentes puede continuar la revisión/PR1. Si la comprobación falla, se conserva el candidato y su evidencia para Apply correctivo; no se publica la rama ni se crea PR1. El rollback consiste en revertir el commit del Change, sin tocar bases de datos, migraciones aplicadas ni historial de evidencias.

## Open Questions

No hay preguntas abiertas que puedan posponerse sin cambiar las specs o el desglose de tareas.
