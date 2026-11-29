# Tasks

## 1. Integración de la verificación offline en el runner

- [x] 1.1 Extender `ChecksRunner` para normalizar el changeset del candidato e identificar de forma determinista archivos creados, modificados o eliminados bajo `alembic/versions/`, conservando el SHA observado; verificar la detección con casos de rutas positivas y negativas en `tests/test_candidate_verification.py`.
- [x] 1.2 Ejecutar, solo cuando la detección de migraciones sea positiva, `alembic upgrade head --sql` dentro del worktree candidato usando el entorno aislado, timeout y límites de salida existentes; verificar con una prueba que el comando exacto se invoca una vez y que no se invoca para candidatos sin cambios de migración.
- [x] 1.3 Registrar el resultado de Alembic mediante la evidencia existente de checks, incluyendo nombre estable, comando exacto, salida limitada/redactada, código de salida, duración y SHA; verificar los campos persistidos en el resultado del check mediante `tests/test_candidate_verification.py`.
- [x] 1.4 Hacer que el runner detenga la secuencia y devuelva diagnóstico fail-closed cuando Alembic termine con código distinto de cero o la identidad/diff del candidato sea ambiguo; verificar que no se ejecutan checks posteriores y que se conserva el error combinado de Alembic.

## 2. Integración con Verify y pre-flight de PR1

- [x] 2.1 Conectar el punto común de `orchestration_coordinator.py` que prepara y consume los checks para suministrar rutas y SHA tanto a Verify como al pre-flight previo a PR1; verificar que ambas rutas ejecutan el mismo gate sin una implementación duplicada.
- [x] 2.2 Propagar el `EvidenceDiagnostic` de Alembic a la recuperación nativa de Apply sobre el mismo Change, rama, worktree y candidato, sin añadir bypass ni estado durable nuevo; verificar que el diagnóstico recibido contiene el comando y error observados.
- [x] 2.3 Mantener bloqueados push y creación de PR1 cuando falle el resultado completo de checks, y permitir progresión únicamente con Alembic exitoso y pruebas pertinentes aprobadas; verificar en `tests/test_candidate_verification.py` que el candidato incompatible no invoca la ruta de PR1.

## 3. Pruebas focales y evidencia de aceptación

- [x] 3.1 Añadir o ajustar pruebas de `tests/test_candidate_verification.py` para una migración compatible y otra incompatible con `--sql`, comprobando respectivamente código cero, evidencia de salida y bloqueo local con código no cero.
- [x] 3.2 Ejecutar `python -m pytest tests/test_candidate_verification.py` y conservar evidencia de código de salida cero, comandos, resultados y SHA del candidato; corregir cualquier regresión del alcance antes de avanzar.
- [x] 3.3 Ejecutar el conjunto de checks configurado pertinente al candidato y verificar que una modificación bajo `alembic/versions/` produce evidencia observable de `alembic upgrade head --sql` antes de declarar Verify/pre-flight aprobados; no abrir ni empujar PR1 ante evidencia ausente, ambigua o fallida.
