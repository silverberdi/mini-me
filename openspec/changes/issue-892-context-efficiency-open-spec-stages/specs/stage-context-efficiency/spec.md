# Spec Delta

## Purpose

Define un contrato agnóstico para que cada etapa OpenSpec reciba el contexto mínimo suficiente, pueda consultar información autorizada bajo demanda y produzca evidencia sanitizada de eficiencia sin sacrificar calidad, seguridad, independencia ni recuperación.

## ADDED Requirements

### Requirement: Each OpenSpec stage receives purpose-specific sufficient context

Cada etapa SHALL recibir un paquete explícito, trazable y suficiente para su objetivo, sin cargar por defecto contenido ajeno ni eliminar restricciones necesarias. La suficiencia SHALL conservar AGENTS.md, Contrato Rector, configuración OpenSpec, reglas por directorio, dependencias, decisiones humanas y señales de seguridad aplicables al repositorio.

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

#### Scenario: Stage table proves delivered versus accessible context
- **GIVEN** una etapa tiene fuentes obligatorias y fuentes consultables bajo demanda
- **WHEN** se valida su paquete de primera ronda o ronda correctiva
- **THEN** la evidencia distingue por fuente si fue entregada, quedó accesible por referencia verificable o fue recuperada bajo demanda, cómo se comprobó su lectura/vigencia y qué decisión permite tomar

#### Scenario: Repository instructions remain authoritative
- **GIVEN** el repositorio contiene AGENTS.md, Contrato Rector, `openspec/config.yaml` o reglas de directorio aplicables
- **WHEN** se construye cualquier paquete de etapa
- **THEN** esas instrucciones vinculantes y sus dependencias no se omiten por límites de bytes, resúmenes no acreditados, heurísticas de cantidad de specs o supuesta lectura previa del modelo

#### Scenario: Context reuse does not retain stale decisions
- **GIVEN** una regla de arquitectura, dependencia o decisión humana cambia en el worktree
- **WHEN** se inicia una nueva ronda o una etapa posterior con el mismo Issue
- **THEN** la etapa observa la versión vigente y no reutiliza un resumen, referencia o manifest obsoleto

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

#### Scenario: Boundary evidence distinguishes forwarding layers
- **GIVEN** Mini me construye un paquete, un CLI/harness lo recibe y OpenCode puede reenviar una solicitud a un proveedor
- **WHEN** cada frontera observable termina su transporte
- **THEN** se registran por separado los bytes/hash/categorías Mini me→CLI, cada request/turn OpenCode→proveedor y las señales nativas de Codex/Antigravity, indicando `UNKNOWN` cuando la frontera no expone lecturas, tool calls, tokens o costo

#### Scenario: Legitimate repeated requests remain distinct
- **GIVEN** dos solicitudes legítimas comparten el mismo hash de contenido o son cache hits
- **WHEN** se agrega su evidencia
- **THEN** cada solicitud conserva su run, etapa, ronda, intento e identidad, se cuenta la repetición sin deduplicación global y no se suman dos veces las mismas mediciones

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

#### Scenario: Original recovery and new correction have different identities
- **GIVEN** una invocación original puede recuperarse o una corrección/revisión nueva es legítima
- **WHEN** se decide continuar
- **THEN** la recuperación original conserva identidad, efecto y resultado durable y reconcilia antes de reintentar, mientras que la corrección nueva obtiene identidad propia vinculada al intento anterior, candidato y contrato vigente

#### Scenario: Partial or unknown result cannot advance the lifecycle
- **GIVEN** una invocación termina parcialmente, con resultado `UNKNOWN` o sin evidencia suficiente
- **WHEN** se evalúa el avance de etapa
- **THEN** no se marca la etapa completa ni se salta a la siguiente; se conserva checkpoint, claim, reserva y evidencia para recuperación o clarificación

#### Scenario: Existing runs without a manifest remain continuous
- **GIVEN** un run previo tiene claims, reservas o efectos persistidos pero no tiene manifest/version de contexto
- **WHEN** el runtime continúa después de la adopción de esta capacidad
- **THEN** conserva sus registros, retira o reconcilia efectos según las reglas existentes, no inventa un manifest retroactivo y ejecuta la próxima operación con una identidad compatible y evidencia explícita de la ausencia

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

#### Scenario: Real builder optimization follows demonstrated redundancy
- **GIVEN** la captura end-to-end de una ruta productiva demuestra una categoría repetida o una lectura innecesaria
- **WHEN** se modifica el builder o dispatch real de esa ruta
- **THEN** la comparación usa el mismo entrypoint y frontera, reduce solo la redundancia demostrada, conserva decisiones/reglas/identidad y deja sin cambios las rutas que ya eran mínimas

#### Scenario: Measurement fixture is not claimed as provider savings
- **GIVEN** un fixture de CLI, gateway o adaptador simula transporte sin respuesta facturada del proveedor
- **WHEN** se presenta su resultado
- **THEN** acredita únicamente el contrato y el transporte observados, no tokens facturados, ahorro monetario ni cuota real del proveedor
