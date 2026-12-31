# Proposal

## Why

Trabajo → Historial ya permite localizar ejecuciones, pero no ofrece una lectura compacta y confiable de lo ocurrido dentro de un Run terminal. El operador necesita distinguir trabajo, espera, intervención y consumo liquidado por Run sin convertir ausencias de telemetría, precios teóricos o señales históricas incompletas en hechos.

## What Changes

- Añadir un detalle de solo lectura para un Run terminal seleccionado desde Trabajo → Historial, limitado al proyecto y Run identificados.
- Mostrar un resumen compacto con duración total, trabajo efectivo, espera observada, intervención comprobada y consumo confirmado, con estados explícitos `sin dato` o `parcial` cuando la cobertura no sea suficiente.
- Mostrar el desglose de tokens y coste liquidado por proveedor y modelo efectivos, reutilizando el ledger confirmado y deduplicando por identidad de uso; no derivar precios, usar saldo global ni mostrar cero sin medición.
- Mostrar una tabla de etapas con resultado, duraciones registradas, esperas, reintentos, evento relevante y enlaces a evidencia existente; distinguir espera humana, aprobación normal, diagnóstico, recuperación Watchdog y rescate externo confirmado.
- Leer rescates externos únicamente desde la fuente autorizada por el Change #836 cuando esté disponible; no implementar #836 ni inferir rescates por ausencia de datos.
- Mostrar opcionalmente una única barra apilada trabajo/espera/no clasificado solo cuando los intervalos sean fiables y conciliables; omitirla en cualquier otro caso.
- Mantener sin cambios la tabla base de Historial, Trabajo actual, Dashboard, scheduler, runs activos, producción y las autoridades de persistencia existentes.
- Añadir fixtures locales o privados y verificaciones enfocadas de API, presentación y navegador real para los casos terminales y de telemetría parcial.

## Capabilities

### New Capabilities

- `terminal-run-history-detail`: Detalle de solo lectura de un Run terminal en Trabajo → Historial, con resumen temporal, intervención, consumo confirmado, etapas y evidencia.

### Modified Capabilities

- Ninguna. La tabla y navegación existentes permanecen intactas; el nuevo contrato se limita al detalle terminal abierto desde Historial.

## Impact

- Frontend Angular: navegación y componente/panel de detalle dentro de Trabajo → Historial, presentación de estados de evidencia y barra opcional.
- API FastAPI y servicios de lectura: proyección acotada por `project_id` y `run_id`, compuesta desde Run/eventos/telemetría/intervenciones/ledger existentes, sin nuevas escrituras durante la consulta.
- PostgreSQL: lectura de las autoridades existentes; no se autoriza una nueva tabla ni migración salvo que el censo de Apply demuestre que una fuente existente ya carece de un campo imprescindible.
- Integración de rescate externo: adaptador de lectura tolerante a la fuente del #836, sin crear su comportamiento ni duplicar eventos.
- Pruebas: nuevos archivos acotados para contrato/proyección y un spec Playwright del detalle de Historial; no se ejecutarán suites completas como verificación inicial del Change.
