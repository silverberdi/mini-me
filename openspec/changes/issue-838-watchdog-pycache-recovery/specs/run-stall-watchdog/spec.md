## ADDED Requirements

### Requirement: Content-bound test proof and strict preconditions for bytecode cleanup
In `RUNNING_TESTS` with no frozen candidate SHA and no active process, Watchdog SHALL allow cleanup only when `test_evidence` (`exit_code=0`) proves exact worktree/index content identity (discounting only untracked `.pyc`/`.pyo` in `__pycache__/`) and every dirty entry is untracked regular bytecode in `__pycache__/`. Otherwise it SHALL delete nothing and SHALL NOT reuse prior tests.

#### Scenario: Mismo HEAD pero contenido distinto en worktree o índice
- **WHEN** el Run está detenido en `RUNNING_TESTS` con `HEAD` igual al registrado en las pruebas exitosas, pero el contenido del worktree o del índice cambió respecto al snapshot probado
- **THEN** Watchdog no reutiliza las pruebas previas, no borra ningún archivo, no muta el estado de ejecución y registra el resultado `bloqueado`

#### Scenario: Una modificación legítima, enlace simbólico o residuo ambiguo acompaña a la caché
- **WHEN** el Run está detenido en `RUNNING_TESTS` con `__pycache__/` presente, pero existe además un archivo rastreado modificado, un cambio en staging, un enlace simbólico, una ruta fuera del worktree o cualquier residuo ambiguo
- **THEN** Watchdog no borra ningún archivo, no muta el estado de ejecución del Run y registra la razón exacta del bloqueo

### Requirement: Fenced reservation before cleanup and restart-safe re-entry
Before deleting any file, Watchdog SHALL acquire a fenced claim (`uow.claims`), revalidate preconditions under that claim, and abort without mutating state if the claim is held elsewhere or lost. After verified cleanup, it SHALL persist a durable checkpoint, verify clean worktree and intact `pre_rescue_head_sha`, re-enter the same Run to `VERIFYING` (`post_rescue_candidate_sha`), and stop fail-closed if cache reappears.

#### Scenario: Pruebas verdes y solo caché generada
- **WHEN** un Run está detenido en `RUNNING_TESTS` antes de congelar su SHA tras pruebas exitosas (`exit_code=0`) con identidad de contenido verificada para ese worktree, sin proceso activo, y `git status --porcelain --untracked-files=all` muestra únicamente bytecode nuevo no rastreado dentro de `__pycache__/`
- **THEN** Watchdog adquiere la reserva con fencing, revalida las precondiciones, elimina únicamente los archivos bytecode verificados, confirma worktree limpio y `pre_rescue_head_sha` intacto, y reentra el mismo Run por la vía normal hasta congelar `post_rescue_candidate_sha` y avanzar a `VERIFYING` sin repetir `Explore`, `Propose` ni `Apply`

#### Scenario: Dos observadores concurrentes compiten por el rescate
- **WHEN** dos workers u observadores de Watchdog intentan rescatar simultáneamente el mismo Run en `RUNNING_TESTS`
- **THEN** solo el dueño que adquiere la reserva con fencing ejecuta la limpieza y reentrada, y el competidor (o un dueño que pierda la reserva) se detiene sin borrar archivos, sin duplicar la ejecución y sin duplicar el registro

#### Scenario: Reinicio o interrupción entre borrado y reentrada
- **WHEN** el proceso se interrumpe después de limpiar la caché verificada y persistir el checkpoint bajo reserva, pero antes de completar la reentrada a `VERIFYING`
- **THEN** al reanudar bajo nueva reserva con el worktree limpio y la misma identidad de contenido verificada, el mismo Run completa la reentrada hasta congelar el candidato y avanzar a `VERIFYING` sin repetir borrados ni etapas previas

#### Scenario: La caché reaparece tras la limpieza o reentrada
- **WHEN** tras limpiar la caché verificada y reentrar el mismo Run, el bytecode en `__pycache__/` vuelve a aparecer antes de congelar el candidato
- **THEN** el sistema se detiene fail-closed sin repetir el ciclo de limpieza ni entrar en bucle, conserva el worktree y el SHA intacto, y registra el resultado `bloqueado`

### Requirement: Single Mejora Continua outcome record for post-test cache recovery
Watchdog SHALL persist a single Mejora Continua record per project, run, stage, and SHA (`pre_rescue_head_sha` / `post_rescue_candidate_sha`) with cause, evidence, action, Watchdog origin, and outcome (`recuperado`, `bloqueado`, or `no aplicable`). It SHALL mark `recuperado` only after verifying the same Run advanced beyond `RUNNING_TESTS`, without duplicating records on repeated observation.

#### Scenario: Registro único marcado como recuperado solo tras avance real
- **WHEN** Watchdog ejecuta una única recuperación efectiva y el mismo Run congela `post_rescue_candidate_sha` y avanza a `VERIFYING`
- **THEN** actualiza el único registro en Mejora Continua con resultado `recuperado`, proyecto, run, etapa, SHA previo/final, causa, evidencia, acción y origen Watchdog

#### Scenario: Observación repetida es idempotente
- **WHEN** Watchdog vuelve a observar el mismo Run, etapa y evento ya procesados
- **THEN** no repite el borrado ni la acción de reentrada y no duplica el registro en Mejora Continua
