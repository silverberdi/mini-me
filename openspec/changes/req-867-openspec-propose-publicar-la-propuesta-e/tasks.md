# Tasks

## 1. Contrato de publicación e identidad

- [x] 1.1 Censar los consumidores y writers actuales en `src/minime/adapters/github.py`, `src/minime/adapters/openspec.py`, `src/minime/services/pr_preparer_service.py` y la coordinación de Propose; documentar en el Change qué ruta se reutiliza, qué writer duplicado se retira y verificarlo con búsquedas `rg` acotadas a esos archivos y sus pruebas solicitadas.
- [x] 1.2 Implementar la operación de publicación con allowlist de `proposal.md`, `design.md`, `tasks.md`, `specs/` y documentación explícitamente autorizada, reservando identidad durable por proyecto/Request/Change/repositorio/rama/huella; verificar con `pytest tests/test_proposal_publication.py -k allowlist` que rechaza código, secretos, logs y paths ajenos.
- [x] 1.3 Integrar la publicación con la identidad GitHub App y la verificación de repositorio, rama, ascendencia y SHA; verificar con `pytest tests/test_proposal_publication.py -k identity` que no entrega credenciales al agente y falla cerrado ante mismatch.

## 2. Coordinación e idempotencia

- [x] 2.1 Conectar la publicación únicamente después de Propose/Update/Continue validado y mantenerla informativa, sin gate humano ni modificación de Apply; verificar con `pytest tests/test_native_propose_lifecycle.py -k proposal_publication` que el ciclo continúa y no se dispara para Apply.
- [x] 2.2 Implementar reconciliación para respuesta ambigua, reintento confirmado, SHA ya existente y divergencia remota sin force push; verificar con `pytest tests/test_proposal_publication.py -k 'retry or ambiguous or divergent'` que no duplica commits y registra el resultado observado.
- [x] 2.3 Persistir el SHA y estado observable de publicación usando el ledger/estado durable existente, sin agregar una cola ni una entidad paralela; verificar con `pytest tests/test_proposal_publication_persistence.py` que reinicio y reintento conservan la identidad y no inventan éxito.

## 3. Reconciliación de preparación de PR1

- [x] 3.1 Reconciliar PREPARING_PR para aceptar solo la cabecera propia publicada cuando el candidato auditado es descendiente verificable, manteniendo fail-closed ante cabecera ajena o no descendiente; verificar con `pytest tests/test_pr_preparation_publication_reconciliation.py` los casos propio, ajeno, divergente y fast-forward.
- [x] 3.2 Confirmar que la publicación no altera la política vigente de revisión, candidato auditado ni cierre, y retirar cualquier writer ad-hoc sustituido que el censo demuestre sin consumidores; verificar con `pytest tests/test_two_phase_pr_and_closure.py -k publication` y `rg` sobre los archivos del Change.

## 4. E2E focalizado con repositorio privado de prueba

- [ ] 4.1 Preparar el fixture privado autorizado con dos proyectos aislados, ramas/Issues separados y credenciales del entorno de prueba fuera del repositorio; verificar con `pytest tests/test_proposal_publication_e2e.py -k isolation` que ninguna operación apunta al repositorio operativo. [EVIDENCE_PENDING: faltan los identificadores de los dos repositorios privados autorizados en el entorno.]
- [ ] 4.2 Ejecutar el E2E real de propuesta validada, actualización publicada, duplicados/reintentos, respuesta ambigua, cabecera inesperada y handoff al flujo normal de PR1; verificar con `pytest tests/test_proposal_publication_e2e.py` únicamente el archivo de este Change y conservar invocación, SHA remoto, resultado y efectos observables. [EVIDENCE_PENDING: no se ejecutó contra GitHub App sin fixture privado autorizado.]
- [ ] 4.3 Verificar después del E2E que el commit publicado contiene solo artefactos documentales del Change, que no hubo force push ni código de Apply, y que el fallo informativo no creó gate humano; verificar con `pytest tests/test_proposal_publication_e2e.py -k 'contents or no_gate or no_force_push'`. [EVIDENCE_PENDING: depende de 4.2 y de SHA remoto observable.]
