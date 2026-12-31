# proyectos-modal-layout Specification

## Purpose

Present project configuration controls clearly across desktop and narrow viewports, while keeping model selection usable and fully visible within the viewport.

## Requirements

### Requirement: Wide responsive Proyectos modals
Los modales de creación y edición de proyectos MUST aprovechar el ancho disponible en escritorio (hasta `min(64rem, calc(100vw - 2rem))`) y mantener título, controles de formulario, las cuatro tarjetas de rol (`Thinking`, `Execution`, `Review`, `Fallback`) y botones de acción accesibles sin desplazamiento vertical innecesario en escritorio ni desbordamiento horizontal en viewports estrechos.

#### Scenario: Desktop modal fits without clipping or unnecessary vertical scroll
- **WHEN** un operador abre `Proyectos > Editar modelos` o `+ Nuevo Proyecto` en un viewport de escritorio (por ejemplo `1280x800` o `1440x900`)
- **THEN** el modal muestra los campos generales y los cuatro selectores de rol con sus controles de esfuerzo en una disposición horizontal legible, con el título y las acciones visibles dentro del viewport.

#### Scenario: Narrow viewport adapts without horizontal overflow
- **WHEN** el modal se abre en un viewport estrecho (por ejemplo `390x844`)
- **THEN** los campos se apilan en una columna dentro de los márgenes del viewport sin desbordamiento horizontal y manteniendo accesibles título, búsqueda y botones de acción.

### Requirement: Viewport-aware model combobox dropdowns
Los menús desplegables de `ModelComboboxComponent` MUST renderizarse sobre el modal sin recorte por `overflow`, contenedor o footer, posicionándose dentro de los límites del viewport.

#### Scenario: Bottom role dropdown opens without clipping
- **WHEN** el operador abre cualquiera de los cuatro selectores (incluyendo `Review` o `Fallback` en la fila inferior) y el espacio inferior en el viewport es insuficiente
- **THEN** el menú se posiciona hacia arriba sobre el disparador (o con `max-height` acotado al espacio disponible), permanece completamente visible con scroll interno de lista, y permite buscar y seleccionar un modelo con ratón o teclado.
