# Proposal: Prohibir en `tasks.md` tareas de etapas post-Apply del orquestador (Issue #697)

## Por qué
En `multiplo#144`, la etapa `PROPOSING` generó dentro de `tasks.md` una tarea (`3.3`) exigiendo solicitar y registrar revisión independiente de solo lectura, estado `POST_PR1_E2E_PENDING` y PR. Esas acciones pertenecen a etapas posteriores coordinadas por `mini me` (y en complejidad `moderate` ni siquiera se ejecuta `CODE_REVIEW`), por lo que `codex` en `Apply` no puede ejecutarlas y `Verify` rechaza el candidato en bucle hasta pausar en `NEEDS_HUMAN`.

## Qué cambia
1. Explicitar en las skills canónicas `openspec-propose` (`.agent/` y `.agents/`), en `openspec/config.yaml` (`rules.tasks`) y en las instrucciones del stage `PROPOSING` en `src/minime/services/orchestration_coordinator.py` que `tasks.md` **solo** puede incluir tareas implementables y verificables dentro de `Apply` / `Verify` pre-PR.
2. Aclarar explícitamente la compatibilidad con staging: preparar la E2E para staging (soporte por variable de entorno y conexión al comando real de CI `npm run test:e2e:staging`) y ejecutarla localmente pre-PR **sí** corresponde a `tasks.md`; lo prohibido es exigir en `tasks.md` la ejecución post-merge (`POST_PR1_E2E_PENDING`), `CODE_REVIEW`, `PR1` o `DOC_CLOSING`.
3. Añadir prueba unitaria que verifique que el prompt/contrato de `PROPOSING` incluye esta frontera sin crear un motor semántico propio.

## Impacto
- `AGENTS.md` / `CONTRATO_RECTOR.md` §1 y §4: preservados intactos; no se crea motor semántico ni validador heurístico pesado.
- Alcance acotado exclusivamente a Issue #697.
