## ADDED Requirements

### Requirement: Autoridad única del proveedor de ejecución y revisión en capacidad y proyecto
`Project` SHALL exponer una autoridad única (`effective_execution_provider()` y `effective_review_provider()`) derivada de `agent_profiles["execution"]` y `agent_profiles["independent_review"]` (con fallback a `implementer` y `reviewer` cuando no exista perfil). `CapacityLifecycleService` SHALL evaluar elegibilidad y salud usando dicha autoridad única, y `ProjectService` SHALL mantener sincronizados `implementer` y `reviewer` al crear o actualizar `agent_profiles`.

#### Scenario: Cambio de proveedor de ejecución en caliente habilita capacidad inmediatamente
- **WHEN** un proyecto con `implementer="codex"` actualiza `agent_profiles.execution` a `antigravity`
- **THEN** `project.implementer` queda sincronizado a `antigravity` y `CapacityLifecycleService.can_execute_inflight_apply` autoriza `antigravity` sin intervención manual en base de datos

#### Scenario: Fila existente con implementer desfasado respecto a agent_profiles
- **WHEN** una fila persistida tiene `agent_profiles.execution.provider_id="antigravity"` pero `implementer="codex"`
- **THEN** `Project.effective_execution_provider()` y `CapacityLifecycleService` resuelven `antigravity` como proveedor vigente
