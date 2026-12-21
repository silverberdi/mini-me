# Proposal

## Why

La admisión actual confunde la disponibilidad de OpenSpec con la existencia válida de un proyecto: un repositorio Node legado, un OpenSpec antiguo o la ausencia temporal de la integración puede impedir registrarlo y hacerlo visible. El Issue #774 separa la configuración/admisión de proyectos de la capacidad posterior de ejecutar workflows OpenSpec, preservando el fail-closed únicamente donde esa capacidad sea necesaria.

## What Changes

- Permitir registrar y listar proyectos Brownfield aunque OpenSpec/Node sean antiguos, no estén instalados o el repositorio no tenga integración OpenSpec.
- Separar el Node usado por la aplicación del runtime aislado y observable que ejecuta OpenSpec; no inferir compatibilidad de OpenSpec desde el runtime de la app.
- Exponer diagnóstico concreto de OpenSpec, Node aislado, integraciones y causa de incompatibilidad sin secretos.
- Mostrar una sugerencia de preparación oficial con las opciones explícitas de aprobar o dejar pendiente; aprobar solo prepara una rama/PR revisable y deja la decisión de merge al operador.
- Mantener la admisión del proyecto y la navegación UI/API disponibles cuando la preparación OpenSpec esté pendiente, bloqueando únicamente workflows que requieran OpenSpec.
- Reutilizar las capacidades verificables introducidas por #762 para inspección, preview, evidencia e idempotencia, sin cambiar workflows ni ejecutar migraciones durante este Change.
- Verificar posteriormente, en entorno privado, la API/UI con un proyecto Node legado y otro sin integración OpenSpec, incluyendo la ausencia de runs, merge y despliegue durante la preparación.

## Capabilities

### New Capabilities

<!-- No new capability boundary is needed; the behavior belongs to the existing project, readiness, and runtime contracts. -->

### Modified Capabilities

- `project-registry`: registrar proyectos sin convertir la compatibilidad OpenSpec en requisito de admisión y exponer estado de preparación pendiente.
- `openspec-runtime-compatibility`: distinguir el runtime aislado de OpenSpec del Node de la aplicación y permitir diagnóstico/preparación no destructiva.
- `openspec-readiness`: reservar el bloqueo de runtime/integraciones para Changes y workflows que realmente invoquen OpenSpec.

## Impact

- Servicios y contratos: `ProjectCatalogService`, `OpenSpecAdapter`, `ProjectOnboardingService`, validación de perfiles/admisión y payloads API de proyectos.
- UI: vista de Proyectos y estado/acción de preparación oficial, sin confirmar mutaciones simuladas.
- Pruebas: tests enfocados de catálogo, adaptador, onboarding/API y una E2E privada acotada a los dos fixtures del Issue.
- No se cambia código en esta etapa documental, no se modifican workflows de CI, no se despliega, no se ejecutan runs y no se crea/mergea un PR remoto.
