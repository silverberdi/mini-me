## 1. Convergencia de revisión y reentrada

- [x] 1.1 Ajustar la clasificación de resultados válidos de `PROPOSAL_REVIEW` para que solo hallazgos `BLOCKER` o `MAJOR` consuman rondas o bloqueen; limpiar `pending_proposal_revision` residual antes de avanzar a `READY_TO_APPLY` y mantener fail-closed para resultados malformados/ambiguos.
- [x] 1.2 Asegurar que `pending_proposal_revision` despache y complete OpenSpec Update antes de cualquier nueva revisión independiente, conservando el estado pendiente ante corrección incompleta.
- [x] 1.3 Añadir pruebas enfocadas para hallazgos solo `MINOR`, resultado limpio, severidad sustantiva, salida inválida y reentrada que verifica el orden Update→revisión.

## 2. Contexto de specs para Propose/Update

- [x] 2.1 Incluir en el contexto nativo de Propose/Update un inventario determinista de hasta 20 rutas de `openspec/specs/*/spec.md` relacionadas con los conceptos del Change, sin copiar contenido ni alterar archivos.
- [x] 2.2 Añadir pruebas enfocadas que comprueben coincidencias, orden estable, máximo de 20 rutas, contexto de solo rutas y ausencia de inventario cuando no hay specs relacionadas; verificar también la limpieza del marcador residual al converger.

## 3. Verificación acotada

- [x] 3.1 Ejecutar `./.venv/bin/python -m pytest -q tests/test_proposal_review_convergence.py tests/test_reentry_continuity_governance.py -k 'proposal_review or proposal_changes_required'` y `./.venv/bin/python -m pytest -q tests/test_proposal_revision_update_dispatch.py tests/test_review_verdict_parser_robustness.py`; confirmar resultado exitoso para los casos del Change.
- [x] 3.2 Ejecutar `openspec validate issue-663-proposal-review-convergence-and-spec-context --strict` y resolver cualquier defecto de los artefactos de este Change.
