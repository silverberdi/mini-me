# Proposal

## Why

Una propuesta OpenSpec validada puede quedar invisible para el operador mientras el run continúa en su worktree, impidiendo revisar de forma independiente los artefactos y su identidad antes de Apply. El cambio hace observable esa propuesta en GitHub sin añadir una aprobación, alterar el ciclo normal ni publicar trabajo de implementación.

## What Changes

- Publicar, al terminar Propose y después de validación estricta, únicamente los artefactos documentales autorizados del Change en la rama dedicada al Request, mediante un commit trazable y nunca mediante force push.
- Persistir y verificar la identidad de repositorio, rama y SHA publicado contra GitHub; registrar tanto éxito confirmado como fallos o resultados no observables sin inventar publicación.
- Hacer la publicación idempotente frente a reintentos, respuestas ambiguas y propuestas ya publicadas, evitando commits duplicados y preservando divergencias para resolución fail-closed.
- Mantener la publicación informativa: no crear un gate humano, no aprobar la propuesta, no publicar código de Apply, no abrir un PR obligatorio adicional, no fusionar y no desplegar.
- Reconciliar la preparación de PR1 para que una cabecera propia de propuesta permita únicamente el fast-forward al candidato auditado descendiente, con ascendencia y SHA durable verificados; una cabecera ajena o inesperada continúa bloqueada.
- Reusar la identidad de GitHub App, los bindings de repositorio y las reservas/idempotencia existentes; no delegar credenciales ni permisos Git al modelo.

## Capabilities

### New Capabilities

<!-- No new capability: the behavior extends the existing native Propose and PR identity contracts. -->

### Modified Capabilities

- `openspec-native-propose`: publicar y verificar los artefactos de una propuesta validada antes de continuar a la revisión existente, sin gate adicional.
- `pr-preparation-and-recovery`: reconciliar una cabecera propia de propuesta y permitir solo el fast-forward autorizado al candidato auditado descendiente.
- `github-app-runtime-identity`: ejecutar la publicación y sus verificaciones bajo la identidad GitHub App vinculada, con resultados observables e idempotentes.

## Impact

Afecta la coordinación de las etapas Propose/Update/Continue cuando cambian una propuesta validada, la integración Git/GitHub App, la persistencia mínima de publicación y la preparación de PR1. Requiere pruebas focalizadas contra un repositorio privado de prueba con dos proyectos aislados, reintentos, respuesta ambigua, divergencia/cabecera inesperada y el flujo normal de PR1. No cambia Apply, el despliegue, la producción ni los contratos de cierre documental.
