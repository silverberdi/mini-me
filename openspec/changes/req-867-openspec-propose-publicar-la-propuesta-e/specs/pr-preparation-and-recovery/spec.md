# Spec Delta

## ADDED Requirements

### Requirement: Reconciliación de cabecera propia antes de PR1
Durante PREPARING_PR el sistema SHALL distinguir la cabecera de propuesta propia verificada y SHALL permitir únicamente un fast-forward al candidato final auditado que descienda de ella.

#### Scenario: Cabecera propia permite fast-forward autorizado
- **GIVEN** la rama remota contiene la publicación propia verificada
- **AND** Apply y Verify terminaron con un candidato auditado
- **WHEN** se prepara PR1
- **THEN** el sistema verifica ascendencia, identidad de repositorio, rama y SHA durable
- **AND** avanza por fast-forward al candidato auditado descendiente
- **AND** conserva las garantías existentes de revisión, PR y cierre

#### Scenario: Cabecera ajena permanece bloqueada
- **GIVEN** la rama remota contiene una cabecera inesperada, ajena o no descendiente
- **WHEN** se prepara PR1
- **THEN** el sistema registra una divergencia estructurada y queda fail-closed
- **AND** no hace force push, no sustituye el candidato auditado y no abre PR1 con una identidad distinta

### Requirement: Publicación informativa no altera el ciclo de PR
La existencia de un commit de propuesta verificado SHALL ser informativa y SHALL NOT crear una aprobación humana adicional ni cambiar la política vigente de PR1.

#### Scenario: PR1 normal conserva su política
- **GIVEN** una propuesta propia fue publicada y verificada antes de Apply
- **WHEN** el candidato final llega a la preparación de PR1
- **THEN** se aplica la revisión y política de merge existentes
- **AND** no se exige una aprobación adicional por la publicación temprana
