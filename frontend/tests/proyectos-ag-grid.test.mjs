import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';

const proyectosSrc = fs.readFileSync(
  new URL('../src/app/features/proyectos/proyectos.component.ts', import.meta.url),
  'utf8'
);

test('ProyectosComponent replaces cards with themed AG Grid paginated at 10 rows and removes Autorizar participación', () => {
  assert.match(proyectosSrc, /data-testid="proyectos-grid"/);
  assert.match(proyectosSrc, /\[theme\]="gridTheme"/);
  assert.match(proyectosSrc, /\[pagination\]="true"/);
  assert.match(proyectosSrc, /\[paginationPageSize\]="10"/);
  assert.doesNotMatch(proyectosSrc, /Autorizar participación/);
  assert.doesNotMatch(proyectosSrc, /Retirar de rotación/);
  assert.doesNotMatch(proyectosSrc, /toggleParticipation\(/);
});

test('ProyectosComponent provides unified Activo checkbox cell and opens detail modal on row click', () => {
  assert.match(proyectosSrc, /ProjectActiveCellComponent/);
  assert.match(proyectosSrc, /data-testid="project-active-checkbox"/);
  assert.match(proyectosSrc, /toggleProjectActive\(/);
  assert.match(proyectosSrc, /\/resume/);
  assert.match(proyectosSrc, /\/pause/);
  assert.match(proyectosSrc, /\/participation\?enabled=/);
  assert.match(proyectosSrc, /\(rowClicked\)="onRowClicked\(\$event\)"/);
  assert.match(proyectosSrc, /this\.openProjectDetail\(event\.data\.project_id\)/);
});
