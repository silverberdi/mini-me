## Why

La telemetría actual mezcla autorizaciones humanas obligatorias con intervenciones que destraban al agente y calcula el tiempo desde fuentes distintas según la evidencia disponible. Esto impide comparar con confianza la autonomía, el tiempo efectivo, la duración total y las esperas; hace falta una clasificación explícita y evidencia temporal comparable, conservando el historial sin reinterpretar lo que no se puede demostrar.

## What Changes

- Separar autorizaciones humanas exigidas por el contrato de rescates que resuelven un bloqueo; preservar actor, motivo, etapa, resultado y vínculo al Run cuando exista evidencia autorizada.
- Definir métricas distintas para tiempo efectivo, tiempo total transcurrido, esperas y espera de gate humano, con fuente y cobertura identificables.
- Excluir del agregado comparable los Runs cuya intervención o duración sea ambigua, incompleta o derivada de fuentes incompatibles; no inferir espera como residuo temporal.
- Fijar el comienzo de la serie confiable en la primera evidencia que satisfaga el contrato de medición y conservar el histórico; reclasificarlo solo cuando sus registros lo permitan.

## Capabilities

### New Capabilities

Ninguna.

### Modified Capabilities

- `temporal-multiseries-telemetry`: precisar la clasificación de autonomía y sus resultados de intervención, así como las fuentes, cobertura, comparabilidad y definición de las dimensiones temporales.

## Impact

Lecturas y proyecciones de `TemporalMultiseriesTelemetryService`, `EfficiencyTelemetryService` y `ProjectionService`; eventos de etapas, acciones de operador y evidencia de Watchdog/SRE ya persistidos; proyección API y vista Dashboard que muestran autonomía y tiempos; pruebas enfocadas de telemetría. No se asume que una ausencia de evento demuestre que no hubo rescate fuera de una fuente registrada/autorizada.
