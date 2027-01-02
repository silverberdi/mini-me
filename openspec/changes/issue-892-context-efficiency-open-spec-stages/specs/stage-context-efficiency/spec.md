# Spec Delta

## Purpose

Define un contrato agnóstico para que cada etapa OpenSpec reciba el contexto mínimo suficiente, pueda consultar información autorizada bajo demanda y produzca evidencia sanitizada de eficiencia sin sacrificar calidad, seguridad, independencia ni recuperación.

## ADDED Requirements

### Requirement: Each OpenSpec stage receives purpose-specific sufficient context

Cada etapa SHALL recibir un paquete explícito, trazable y suficiente para su objetivo, sin cargar por defecto contenido ajeno ni eliminar restricciones necesarias.

#### Scenario: Explore receives bounded investigative context
- **GIVEN** un Issue autorizado con criterios, restricciones y acceso a un worktree confinado
- **WHEN** se inicia Explore
- **THEN** el agente recibe el problema, objetivo, criterios, restricciones, identidad del repositorio y acceso a inspección pertinente, y puede consultar archivos adicionales autorizados bajo demanda sin recibir el repositorio completo a ciegas

#### Scenario: Propose receives planning evidence
- **GIVEN** Explore produjo hallazgos observables y el Change nativo está inicializado
- **WHEN** se inicia Propose, Update o Continue
- **THEN** el agente recibe el ticket, hallazgos útiles, reglas y skills aplicables, arquitectura y specs pertinentes, decisiones autorizadas y referencias verificables, además del cambio exacto respecto de artefactos previos cuando exista

#### Scenario: Apply and Verify receive candidate-specific evidence
- **GIVEN** existe una propuesta aprobada y un candidato/base identificados
- **WHEN** se inicia Apply o Verify
- **THEN** Apply recibe propuesta, tareas/specs aplicables, reglas, candidato, pruebas y dependencias necesarias, y Verify recibe SHA candidato, requisitos aprobados, cambios relevantes y evidencia de Apply/pruebas, conservando capacidad de detectar regresiones

#### Scenario: Sync and Archive receive only documentary closure context
- **GIVEN** la implementación fue fusionada y el Change requiere cierre documental
- **WHEN** se inicia Sync o Archive
- **THEN** el agente recibe el Change aplicable, la evidencia inmutable del candidato y las decisiones previas pertinentes, sin regurgitar el historial completo ni introducir cambios de runtime

### Requirement: Context transport is measured without exposing sensitive content

Cada invocación SHALL producir un manifiesto sanitizado que diferencie contexto enviado, contexto local accesible y lecturas bajo demanda, sin persistir prompts íntegros, código privado, secretos ni respuestas sensibles.

#### Scenario: Manifest identifies repeated context categories
- **GIVEN** una etapa transporta instrucciones, reglas, ticket, artefactos, diff, historial, herramientas o pruebas
- **WHEN** termina la invocación
- **THEN** el manifiesto registra categorías, rutas o identificadores sanitizados, hashes, bytes, conteos, repeticiones entre llamadas y duración, sin guardar el contenido completo

#### Scenario: Observed usage is distinct from reservation limits
- **GIVEN** el gateway calcula una reserva conservadora y el proveedor devuelve uso observable parcial o completo
- **WHEN** se registra la invocación
- **THEN** se almacenan por separado límites reservados, tokens de entrada/salida/cache observados, costo observado y unidad de cuota del proveedor, dejando explícitamente desconocidos los valores no observados

#### Scenario: Provider transport preserves the common contract
- **GIVEN** la etapa se ejecuta mediante Codex nativo, Antigravity nativo u OpenCode con un proveedor autorizado
- **WHEN** el adaptador envía el paquete
- **THEN** conserva las mismas categorías mínimas, identidad y reglas de seguridad, y registra las diferencias específicas del transporte sin convertir una simulación o estimación en consumo real

### Requirement: Context recovery preserves durable identity and independence

Las recuperaciones, reintentos y rondas correctivas SHALL reutilizar la identidad durable, evidencia y controles existentes, y SHALL ampliar contexto solo con causa verificable.

#### Scenario: Corrective round sends the verified delta
- **GIVEN** una etapa falla, devuelve resultado parcial o requiere corrección sobre el mismo candidato
- **WHEN** se reanuda la etapa
- **THEN** el paquete incluye hallazgos, decisiones autorizadas, estado real del candidato y cambios que los resuelven, evitando repetir contexto sin cambio y conservando claims, fencing, reserva y checkpoint

#### Scenario: Missing evidence restores sufficient context
- **GIVEN** falta una fuente, cambió el alcance, el candidato no coincide o el agente demuestra contexto insuficiente
- **WHEN** se valida el paquete antes o durante la invocación
- **THEN** se restituye el contexto completo necesario o se sigue la clarificación nativa existente, se bloquea fail-closed si no puede garantizarse suficiencia y no se inventa un gate ni se redespacha una solicitud ambigua

#### Scenario: Independent review remains independent
- **GIVEN** una propuesta o código requiere revisión independiente
- **WHEN** se construye el paquete de revisión inicial o correctivo
- **THEN** conserva issue/aceptación, artefactos, reglas, base/candidato, diff, pruebas y dependencias pertinentes, mantiene acceso read-only bajo demanda y no hereda contexto redundante de otras etapas que debilite independencia o cobertura

### Requirement: Efficiency changes preserve correctness and are empirically bounded

Una optimización SHALL aprobarse solo con una comparación reproducible antes/después por etapa y escenario que demuestre reducción o ausencia de redundancia sin deterioro funcional.

#### Scenario: Baseline comparison covers representative stages
- **GIVEN** una línea base sanitizada y escenarios aislados para las etapas afectadas
- **WHEN** se valida una construcción de contexto modificada
- **THEN** se comparan paquete enviado, repeticiones, llamadas, recuperación, duración y uso/costo observado cuando exista evidencia, sin inferir tokens facturados desde una cuota de cinco horas

#### Scenario: Context reduction does not hide required information
- **GIVEN** un caso normal y un contraejemplo que necesita una restricción, dependencia, decisión humana o archivo adicional
- **WHEN** se ejecuta la validación focalizada
- **THEN** el caso normal reduce contenido redundante y el contraejemplo conserva cobertura, trazabilidad, seguridad y capacidad de detectar una regresión o solicita contexto bajo demanda

#### Scenario: No paid or production measurement is introduced
- **GIVEN** se requiere evidencia de eficiencia o transporte
- **WHEN** se ejecuta la validación
- **THEN** usa fixtures, PostgreSQL aislado y transportes autorizados sin invocar modelos pagados, cambiar presupuestos, reiniciar producción, alterar perfiles o modificar pools/timeouts
