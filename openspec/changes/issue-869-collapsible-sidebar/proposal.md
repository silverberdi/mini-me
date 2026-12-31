# Proposal

## Why

El menú lateral de la PWA reserva 256 px aun cuando el operador solo necesita consultar el contenido principal. El Issue #869 solicita poder recuperar ese espacio sin perder acceso a los destinos existentes.

## What Changes

- El menú de escritorio se expande o colapsa a una columna de iconos mediante un control accesible.
- Se preservan navegación, iconos, rutas, destino activo, temas y la preferencia local al navegar y recargar.
- El área principal aprovecha el espacio liberado; el menú de escritorio ocupa la altura visible disponible debajo del encabezado y permanece independiente de la altura y el scroll del contenido principal. La versión permanece al pie del menú expandido. El drawer móvil conserva su comportamiento actual.

## Capabilities

### New Capabilities

Ninguna.

### Modified Capabilities

- `pwa-responsive-and-offline-pwa`: navegación lateral de escritorio expandible y colapsable, independiente del drawer móvil.

## Impact

Solo el shell Angular (`frontend/src/app/app.component.ts`) y pruebas Playwright focalizadas. Sin cambios en API, PostgreSQL, scheduler, modelos, autenticación, eventos, dependencias ni despliegues. Issue #869, rama independiente de #837.
