# Design: Proyectos Modal Layout & Viewport-Aware Model Combobox

## Architecture
- **`ProyectosComponent` (`frontend/src/app/features/proyectos/proyectos.component.ts`)**:
  - Modales `showCreateModal` y `showEditModal`: usar `max-w-[min(64rem,calc(100vw-2rem))]` y estructura `flex flex-col max-h-[calc(100dvh-2rem)]` con encabezado fijo, cuerpo adaptable (`overflow-y-auto` solo si el viewport es bajo, `overflow-x-hidden`), campos superiores en grid de 2 columnas en `md:` y los 4 roles en grid 2x2 (`grid-cols-1 md:grid-cols-2 gap-3.5`), y pie con acciones fijo/accesible.
- **`ModelComboboxComponent` (`frontend/src/app/shared/model-combobox.component.ts`)**:
  - Mantener intacta la API de inputs/outputs (`modelValue`, `modelValueChange`, `models`, `disabled`, `label`), búsqueda, resaltado y teclado.
  - Posicionar el panel desplegable con `position: fixed` y `z-[70]` calculando `rect = triggerBtn.getBoundingClientRect()` al abrir y ante `resize`/`scroll` (en fase de captura):
    - Evaluar espacio disponible debajo (`viewportHeight - rect.bottom - 12`) y arriba (`rect.top - 12`).
    - Abrir debajo si hay al menos `220px` o más espacio debajo que arriba; en caso contrario abrir arriba (`bottom: viewportHeight - rect.top + 4`).
    - Acotar `max-height` al espacio disponible (`Math.max(160, Math.min(320, availableSpace))`) y `left`/`width` a los márgenes del viewport (`Math.max(12, ...)` y `Math.min(..., viewportWidth - 24)`).
