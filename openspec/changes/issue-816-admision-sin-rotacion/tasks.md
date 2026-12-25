## 1. Selección paralela

- [x] 1.1 Cambiar `_select_active_scheduler_projects` para filtrar autorización con el selector existente y devolver todos los proyectos autorizados del modo paralelo, sin usar la rueda para escoger uno.
- [x] 1.2 Añadir pruebas enfocadas en `tests/test_project_rotation_selector.py` para dos autorizados, un no autorizado y la combinación de proyectos ociosos/activos.

## 2. Admisión y repetición

- [x] 2.1 Añadir una prueba de scheduler acotada a #816 que entre por `scheduler_run_cmd`, use PostgreSQL aislado y backlog remoto de dos repositorios privados autorizados, controle solo la frontera posterior a la admisión y demuestre A1/B1, A2/B2 pendientes y C excluido.
- [x] 2.2 En la misma prueba, repetir el barrido y recrear el consumidor; comprobar desde una sesión PostgreSQL nueva que no hay Runs ni entregas duplicadas y que un A1 bloqueado no impide B1.
- [x] 2.3 Ejecutar las pruebas enfocadas de selección y scheduler del Change y conservar SHA, comando y salida; no ejecutar una suite completa ni agentes/proveedores.
