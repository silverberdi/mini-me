# Spec Delta

## MODIFIED Requirements

### Requirement: Circular admission across authorized projects
En modo paralelo, el scheduler SHALL considerar todos los proyectos utilizables, preparados, no pausados y autorizados con `execution_policy.is_executor=true`, ordenados por `project_id`, sin usar Round Robin para limitar el barrido a uno. Cada proyecto conserva FIFO remoto, un Run efectivo máximo y la autoridad durable de #753/#785. Cuotas y respaldo secuencial quedan fuera de este cambio.

#### Scenario: Three projects rotate one issue at a time
- **GIVEN** A, B y C están autorizados y cada uno tiene dos issues elegibles
- **WHEN** el scheduler evalúa el modo paralelo
- **THEN** cada proyecto conserva su primer issue delante del segundo

#### Scenario: Paused or blocked project is skipped without reordering its FIFO
- **GIVEN** B está pausado y A/C están autorizados
- **WHEN** el scheduler construye el barrido
- **THEN** no admite B y no altera su FIFO

#### Scenario: Two authorized projects admit their oldest issue
- **GIVEN** A y B están activos, preparados y autorizados, cada uno tiene dos issues abiertos ordenados por creación, y C no está autorizado
- **WHEN** el scheduler real ejecuta un barrido con capacidad para dos
- **THEN** persiste exactamente un Run `ADMITTED` para A1 y uno para B1
- **AND** A2, B2 y los issues de C permanecen pendientes
- **AND** ningún proyecto activo cambia por una rotación de turnos

#### Scenario: An active project does not block another authorized project
- **GIVEN** A1 tiene un Run activo o no puede continuar y B1 es el issue FIFO elegible de otro proyecto autorizado
- **WHEN** el scheduler repite la reconciliación
- **THEN** no admite A2 ni abandona A1
- **AND** puede admitir B1 sin esperar a A ni impedir el progreso de B

#### Scenario: Unauthorized projects are excluded
- **GIVEN** C está activo y preparado pero `execution_policy.is_executor=false`
- **WHEN** el scheduler construye los proyectos del barrido
- **THEN** C no se entrega al worker, no consulta su backlog para admisión y no crea un Run

#### Scenario: Repeated sweep is idempotent
- **GIVEN** A1 y B1 ya fueron admitidos por el primer barrido
- **WHEN** se repite el barrido o se recrea el consumidor
- **THEN** la autoridad durable adopta esos Runs existentes
- **AND** no crea Runs ADMITTED ni entregas duplicadas para A1 o B1
