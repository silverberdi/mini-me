# Proposal

## Why

El Dashboard ya distingue rescates externos en la autonomía cuando existe evidencia vinculada al Run, pero no refleja de forma completa cuántos rescates ocurrieron ni cuánto tiempo de espera atribuyeron a cada etapa. Esto impide explicar la telemetría temporal y los cuellos de botella con los rescates reales registrados por el Change #836, y puede confundirlos con recuperaciones de Watchdog, autorizaciones de gobernanza o trabajo efectivo.

## What Changes

- Extender la proyección temporal de `TemporalMultiseriesTelemetryService` para exponer el conteo de rescates externos confirmado por Run y etapa, separado de recuperaciones Watchdog y gates humanos.
- Incorporar a la dimensión Tiempo únicamente la duración acumulada de rescates externos con marcas de inicio y fin autoritativas; conservar no-data cuando falte cualquiera de las marcas y no estimar duraciones.
- Extender `StageBottleneckService` y su contrato de Dashboard para separar la espera atribuida a rescate externo de la espera humana ordinaria, la ejecución activa, la espera de capacidad y los lapsos sin cobertura.
- Mantener la degradación fail-closed: consultar exclusivamente los registros autoritativos de #836, mostrar cero solo ante una medición explícita igual a cero y no inferir rescates desde logs, identidades, proximidad temporal o pull requests.
- Preservar la pausa `disabled` de la solicitud y no crear ni encolar trabajo sin autorización explícita.
- Cubrir con evidencia determinista los tres rescates de referencia del Run #837 (`3fbbb8af-026b-40ca-a802-c78916e0da95`): IMPLEMENTING con PR #866, CODE_REVIEW con PR #871 y autorización `a30c4fa7-9af1-4533-bccd-24b5f04aea25`, y PR1_PENDING/DOC_CLOSING con PR #874, sin convertir las referencias narrativas en nueva autoridad.

## Capabilities

### New Capabilities

<!-- None. The change extends existing Dashboard telemetry contracts. -->

### Modified Capabilities

- `temporal-multiseries-telemetry`: la autonomía y el tiempo temporal deben proyectar conteos y duración medida de rescates externos, manteniendo separadas las categorías y el no-data.
- `execution-operations-dashboard`: las gráficas temporales y el desglose de cuellos de botella deben mostrar el rescate externo como categoría identificable sin mezclarlo con trabajo activo ni espera humana ordinaria.

## Impact

- Backend: proyecciones `TemporalMultiseriesTelemetryService` y `StageBottleneckService`, DTOs/API del Dashboard y sus lecturas por lote de la evidencia de #836.
- Persistencia y autoridad: reutilización de los eventos/registros inmutables de rescate externo ya enlazados a Run y etapa; no se crea una fuente paralela ni se infieren datos históricos.
- Frontend: presentación de las nuevas series/categorías conservando las dimensiones, escalas, estados no-data y controles existentes del Dashboard.
- Verificación: pruebas unitarias enfocadas a los servicios/DTOs y E2E de navegador acotada a los specs del Dashboard que demuestre la proyección de los tres casos de referencia, la separación de categorías y la degradación sin registros.
