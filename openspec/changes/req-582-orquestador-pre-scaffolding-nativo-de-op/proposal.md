# Proposal

## Why

Al iniciar `PROPOSING`, el agente puede recibir un worktree sin `openspec/changes/<change_name>/`, aunque el workflow nativo de Propose espera trabajar sobre ese árbol canónico. El posterior `openspec status` falla con `Change not found`, provoca una recuperación innecesaria y puede detener el scheduler; el orquestador debe preparar el scaffold mediante el CLI oficial antes de despachar al agente.

## What Changes

- Verificar la existencia de `openspec/changes/<change_name>/` en el worktree canónico antes de invocar `agent_runner.run` para Propose.
- Cuando el directorio no exista, ejecutar `openspec new change <change_name>` mediante el CLI oficial, respetando el schema configurado y su valor por defecto `spec-driven`.
- Mantener la operación idempotente: si el Change ya existe, no volver a ejecutar `openspec new change` ni modificar sus artefactos.
- Entregar al agente el worktree ya inicializado con el scaffold oficial para que Propose redacte el contenido semántico y continúe con la validación existente.
- Cubrir los caminos de creación, no creación cuando ya existe y avance hasta `VALIDATING` con pruebas unitarias acotadas del coordinador y del adaptador OpenSpec.
- No crear generadores Python, escritores Markdown, plantillas ad-hoc ni una implementación alternativa de OpenSpec.

## Capabilities

### New Capabilities

<!-- No se introduce una capacidad independiente; el comportamiento pertenece al despacho nativo de Propose. -->

### Modified Capabilities

- `openspec-native-propose`: el despacho nativo debe garantizar la inicialización CLI idempotente del Change antes de ejecutar el agente de propuesta.

## Impact

- **Backend:** coordinador de orquestación en la transición a `PROPOSING` y adaptador OpenSpec que encapsula la invocación del CLI oficial.
- **Pruebas:** `tests/test_orchestration_coordinator.py` y `tests/test_openspec_adapter.py`, o los módulos de prueba equivalentes existentes que cubran esas responsabilidades.
- **Workflow:** se conserva la invocación del agente y la validación estricta; solo se añade el preflight nativo en el worktree del candidato.
- **Compatibilidad:** no cambia el contrato del agente ni sobrescribe Changes existentes; el schema se obtiene de la configuración OpenSpec del proyecto.
- **Fuera de alcance:** implementación de la funcionalidad del Change, despliegues, migraciones, scheduler nuevo o generadores propios de artefactos.
