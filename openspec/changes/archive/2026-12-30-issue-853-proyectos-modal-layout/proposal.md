# Proposal: Wide Responsive Proyectos Modals & Viewport-Aware Model Combobox

## Context
En `Proyectos > Editar modelos` (y su modal equivalente de creación en `ProyectosComponent`), el diálogo actual usa `max-w-lg` (`512px`) y `overflow-y-auto`, lo que apila los controles en escritorio, provoca scroll vertical innecesario y recorta los menús desplegables de `ModelComboboxComponent` (especialmente en los roles inferiores `Review` y `Fallback`) contra los bordes/footer del modal o el borde del viewport.

## Goals
1. Ampliar los modales de creación y edición en `ProyectosComponent` para aprovechar el espacio horizontal en escritorio (`max-w-[min(64rem,calc(100vw-2rem))]`) con disposición compacta de campos y las cuatro tarjetas de rol legibles sin scroll vertical en resoluciones de escritorio estándar, manteniendo adaptabilidad en pantallas estrechas sin desbordamiento horizontal.
2. Hacer que los menús desplegables de `ModelComboboxComponent` se posicionen respecto al viewport (`position: fixed` / top-layer), abran hacia arriba cuando no quepan abajo, ajusten su altura y ancho al espacio real del viewport con scroll interno en la lista, y no queden recortados por el contenedor o footer del modal.
3. Mantener intacta toda la lógica de selección, búsqueda, navegación por teclado y reglas de modelos/proveedores.

## Non-Goals
- No modificar endpoints backend, consultas PostgreSQL ni el frente de separación lectura/refresco (propiedad de Codex).
- No cambiar perfiles de producción ni reactivar proyectos.
