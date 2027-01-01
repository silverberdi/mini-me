# Design

## Context

See `proposal.md` and the modified capability deltas. El runtime actual separa coordinación, ejecutores, adaptadores y reservas, pero no une de forma durable cada solicitud externa con su ronda/partición ni distingue sistemáticamente reserva de liquidación observada.

## Goals / Non-Goals

**Goals:**

- Hacer reconciliable cada solicitud de revisión sin repetir efectos externos ambiguos.
- Medir contexto y consumo sin guardar contenido sensible.
- Reducir reenvíos demostrablemente redundantes en correcciones preservando cobertura.
- Aplicar el contrato común a Codex, Antigravity, OpenCode y sus proveedores.

**Non-Goals:**

- Cambiar proveedores, modelos, perfiles, presupuestos, límites de tokens o tamaño del pool.
- Introducir una política de calidad basada en ahorro, ni sustituir un revisor.
- Invocar modelos pagados, modificar producción, reiniciar servicios o cambiar el despliegue.

## Decisions

1. **Identidad de solicitud durable.** Reutilizar las identidades existentes de run/claim/fence y extenderlas con ronda, partición y una clave estable de solicitud. Se descarta identificar llamadas por timestamp o por texto del prompt porque no permite reconciliación ni protege contra duplicados.

2. **Telemetría por metadatos.** Registrar categorías, bytes, hashes, contadores, uso observado, coste y origen; no registrar prompts ni resultados de herramientas. Se descarta capturar payloads completos por privacidad y porque impediría medir de forma segura en todos los ejecutores.

3. **Liquidación separada de reservas.** Mantener la reserva fail-closed antes del envío, y liquidar únicamente con uso/coste observado e identidad de generación. Se descarta convertir `len(body)` o `max_tokens` en tokens reales.

4. **Contexto incremental con fallback completo.** Reusar hallazgos, decisiones y diferencias solo cuando exista cobertura verificable; invalidar la incrementalidad ante cualquier cambio de alcance o evidencia insuficiente. Se descarta imponer un recorte fijo de tokens o lecturas.

5. **Contrato común, transporte específico.** La coordinación define el paquete mínimo y cada ejecutor conserva su transporte nativo; OpenCode mantiene su confinamiento y los ejecutores nativos no reciben una capa de prompt sustituta.

## Risks / Trade-offs

- [Identidad o sesión externa no disponible] → conservar el resultado como ambiguo y mostrar el faltante; no inventar ni repetir automáticamente.
- [Telemetría incompleta de un CLI/proveedor] → registrar cobertura parcial y mantener separación entre observado y no disponible.
- [Contexto incremental insuficiente] → exigir revisión completa cuando falle cualquier precondición de cobertura.
- [Migración incompatible] → usar columnas/tablas opcionales con valores desconocidos para históricos y probar compatibilidad antes de cualquier despliegue.
- [Particiones con hallazgos transversales] → conservar cobertura del diff y transportar un resumen verificable de hallazgos/particiones, sin aprobar si alguna queda incompleta.

## Migration Plan

1. Añadir persistencia compatible y backfill únicamente de metadatos disponibles; dejar históricos como no disponibles cuando no exista evidencia.
2. Activar escritura de identidad y telemetría para solicitudes nuevas, manteniendo lectura compatible de registros anteriores.
3. Ejecutar pruebas focalizadas con PostgreSQL real y adaptadores deterministas antes de publicar el candidato.
4. Desplegar solo mediante el CI/CD autorizado, con pausa segura entre invocaciones y rollback al esquema/código anterior si falla la verificación.
