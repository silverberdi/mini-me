# Proposal

## Why

Las pruebas locales del agente pueden pasar y aun así un PR de implementación fallar en CI cuando una migración Alembic usa inspección dinámica o DDL incompatible con la generación offline (`alembic upgrade head --sql`). El candidato debe detectar ese defecto en su worktree, antes de exponerlo a revisión/PR1, conservando el error exacto para la recuperación guiada del mismo candidato.

## What Changes

- Detectar, durante la verificación del candidato y el pre-flight previo a PR1, si el changeset crea o modifica archivos bajo `alembic/versions/`.
- Ejecutar obligatoriamente `alembic upgrade head --sql` para esos candidatos y exigir código de salida cero antes de avanzar.
- Interrumpir localmente la verificación cuando la generación offline falle, conservar el diagnóstico de Alembic y devolverlo al flujo nativo de recuperación de Apply.
- Mantener el bloqueo de push/PR1 hasta que la validación offline y las pruebas unitarias pertinentes pasen contra el candidato correcto.
- Añadir cobertura en `tests/test_candidate_verification.py` para el caso compatible y para la intercepción de una migración incompatible, demostrando que no se abre un PR roto.
- No ejecutar migraciones contra producción, no crear un verificador semántico paralelo y no alterar la autoridad de los workflows nativos OpenSpec.

## Capabilities

### New Capabilities

<!-- None. The behavior extends existing candidate verification and check execution capabilities. -->

### Modified Capabilities

- `deterministic-checks-runner`: exigir la comprobación offline de Alembic cuando el changeset contiene migraciones y persistir su resultado observable junto con los demás checks del candidato.
- `openspec-native-apply-and-verify`: incorporar el gate offline de migraciones y su recuperación guiada antes de Verify/PR1, con fail-closed ante fallos o evidencia ausente.

## Impact

- `src/minime/services/orchestration_coordinator.py` y los servicios/adaptadores existentes de ejecución de checks, para seleccionar el gate según los archivos realmente modificados y mantener la identidad del candidato.
- `tests/test_candidate_verification.py` y la configuración existente de checks, sin ampliar la suite a verificaciones no relacionadas.
- La preparación de PR1 queda condicionada por una invocación local observable de Alembic; no cambia el pipeline de despliegue ni la base PostgreSQL durable.
