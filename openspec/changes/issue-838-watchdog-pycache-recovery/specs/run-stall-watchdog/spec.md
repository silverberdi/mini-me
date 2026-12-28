## ADDED Requirements

### Requirement: Strict preconditions for post-test bytecode cleanup
When an active Run is stopped in `RUNNING_TESTS` with no frozen candidate SHA and no active child process, Watchdog SHALL allow cleanup only if passing `test_evidence` (`exit_code=0`) matches that exact worktree and `HEAD` SHA and every dirty entry is a new untracked regular bytecode file (`.pyc` or `.pyo`) inside `__pycache__/` within that worktree. Otherwise it SHALL delete nothing, leave run state untouched, and record the blocking reason.

#### Scenario: Una modificación legítima, enlace simbólico o residuo ambiguo acompaña a la caché
- **WHEN** el Run está detenido en `RUNNING_TESTS` con `__pycache__/` presente, pero existe además un archivo rastreado modificado, un cambio en staging, un enlace simbólico, una ruta fuera del worktree o cualquier residuo ambiguo
- **THEN** Watchdog no borra ningún archivo, no muta el estado de ejecución del Run y registra la razón exacta del bloqueo

### Requirement: Verified cleanup and loop-free re-entry from RUNNING_TESTS
After removing only verified bytecode files in `__pycache__/`, Watchdog SHALL confirm a clean worktree and intact `HEAD` SHA and re-enter the same Run via the normal path up to `VERIFYING` without repeating `Explore`, `Propose`, or `Apply` or bypassing controls. If `__pycache__` bytecode reappears before candidate freeze, the system SHALL stop fail-closed without looping.

#### Scenario: Pruebas verdes y solo caché generada
- **WHEN** un Run está detenido en `RUNNING_TESTS` antes de congelar su SHA tras pruebas exitosas (`exit_code=0`) ligadas a ese mismo worktree y `HEAD` SHA, sin ningún proceso activo, y `git status --porcelain --untracked-files=all` muestra únicamente bytecode nuevo no rastreado dentro de `__pycache__/`
- **THEN** Watchdog elimina únicamente los archivos bytecode verificados dentro del worktree, confirma worktree limpio y `HEAD` SHA intacto, y reentra el mismo Run por la vía normal hasta congelar el candidato y avanzar a `VERIFYING` sin repetir `Explore`, `Propose` ni `Apply`

#### Scenario: La caché reaparece tras la limpieza o reentrada
- **WHEN** tras limpiar la caché verificada y reentrar el mismo Run, el bytecode en `__pycache__/` vuelve a aparecer antes de congelar el candidato
- **THEN** el sistema se detiene fail-closed sin repetir el ciclo de limpieza ni entrar en bucle, conserva el worktree y el SHA intacto, y registra el resultado `bloqueado`

### Requirement: Single Mejora Continua outcome record for post-test cache recovery
Watchdog SHALL persist a single Mejora Continua diagnosis record per project, run, stage, and candidate/worktree SHA with cause, evidence, action, Watchdog origin, and real outcome (`recuperado`, `bloqueado`, or `no aplicable`). It SHALL mark the outcome as `recuperado` only after verifying that the same Run actually advanced beyond `RUNNING_TESTS`, and repeating the observation SHALL NOT repeat the cleanup action or duplicate the record.

#### Scenario: Registro único marcado como recuperado solo tras avance real
- **WHEN** Watchdog ejecuta el rescate acotado y el mismo Run congela su candidato y avanza a `VERIFYING`
- **THEN** actualiza el único registro en Mejora Continua con resultado `recuperado`, proyecto, run, etapa, SHA, causa, evidencia, acción y origen Watchdog

#### Scenario: Observación repetida es idempotente
- **WHEN** Watchdog vuelve a observar el mismo Run, etapa y evento ya procesados
- **THEN** no repite el borrado ni la acción de reentrada y no duplica el registro en Mejora Continua
