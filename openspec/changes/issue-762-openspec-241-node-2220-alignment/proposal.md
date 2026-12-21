# Proposal

## Why

Mini me, su CI y los siete proyectos administrados pueden estar ejecutando versiones distintas de OpenSpec y Node, aunque sus perfiles aparenten tener las mismas capacidades. Esa divergencia impide saber si los skills, workflows y schemas observados por el ejecutor son realmente compatibles; el Issue fija OpenSpec `2.4.1` y Node `>=22.20.0` para los procesos que invocan la CLI y exige una migración reversible basada en evidencia.

## What Changes

- Fijar OpenSpec `2.4.1` y el requisito Node `>=22.20.0` en los jobs de CI y en los procesos que invocan la CLI de OpenSpec, sin usar `latest` ni cambiar el runtime de servicios ajenos.
- Añadir observación por workspace de la ruta efectiva de la CLI, versión de OpenSpec, versión de Node, agente activo, skills/workflows/schemas oficiales y personalizaciones relevantes, sin capturar secretos ni logs sensibles.
- Adaptar el instalador, detector y resolver de capacidades para las interfaces reales de OpenSpec `2.4.1`, preservando la distinción entre proveedor, modelo, ejecutor/harness y workflow nativo.
- Habilitar una previsualización oficial en copias aisladas de Mini me y de un proyecto piloto; conservar cambios, historial, schemas y personalizaciones, y bloquear ante conflictos o incompatibilidades.
- Definir validación enfocada de un ciclo privado desechable —preparar/continuar, proponer, aplicar, verificar y archivar— para Codex y Antigravity cuando estén configurados, manteniendo los gates existentes.
- Mantener disponible la versión anterior y documentar reversión; la migración gradual de los siete proyectos y cualquier despliegue requieren una ventana posterior autorizada.
- **Fuera de alcance:** cambios funcionales de los proyectos administrados, migración masiva sin piloto, despliegue productivo, reinicio de scheduler, interrupción de runs activos y ejecuciones pagas adicionales.

## Capabilities

### New Capabilities

- `openspec-runtime-compatibility`: observar y validar la compatibilidad de la CLI OpenSpec, Node y las integraciones oficiales por workspace, con migración previewable y reversible.

### Modified Capabilities

- `openspec-readiness`: la preparación debe incluir evidencia verificable de versión/runtime e integración oficial antes de declarar un workspace listo.
- `project-agent-configuration`: el catálogo debe descubrir workflows, skills, modelos, proveedores y harnesses compatibles con la versión OpenSpec efectivamente instalada, sin asumir comandos o paths de una versión anterior.

## Impact

- CI: `.github/workflows/pr-validation.yml` y cualquier job que instale o invoque OpenSpec; el cambio debe fijar versión exacta y Node compatible.
- Backend: `src/minime/adapters/openspec.py`, `src/minime/services/canonical_capabilities.py`, resolución de workflows/capacidades y las validaciones de readiness relacionadas.
- Tests: pruebas enfocadas de identidad de runtime, detección de capacidades, compatibilidad de Codex/Antigravity, preview, conflictos, workspace incompatible, reversión y ciclo privado; no se declara evidencia E2E real disponible hasta ejecutar el piloto autorizado.
- Repositorios administrados: siete workspaces y el propio Mini me, únicamente mediante copias/ramas/PRs autorizados. No se presupone que estén disponibles localmente ni se escribirá en ellos durante la planificación.
- Dependencias: OpenSpec `2.4.1` y Node `>=22.20.0` para invocaciones de la CLI; la instalación debe conservar una ruta explícita de rollback a `1.13.1` donde corresponda.
