import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const componentSource = await readFile(
  new URL('../src/app/features/mejora-continua/mejora-continua.component.ts', import.meta.url),
  'utf8',
);
const routesSource = await readFile(new URL('../src/app/app.routes.ts', import.meta.url), 'utf8');

test('Mejora Continua uses lazy route, AG Grid paginated at 10, pattern grouping, tabs, and detail modal', () => {
  assert.match(routesSource, /path:\s*'mejora-continua',\s*\n\s*loadComponent:/);
  assert.match(componentSource, /<ag-grid-angular/);
  assert.match(componentSource, /data-testid="mejora-continua-grid"/);
  assert.match(componentSource, /\[pagination\]="true"/);
  assert.match(componentSource, /\[paginationPageSize\]="10"/);
  assert.match(componentSource, /export function groupSuggestions/);
  assert.match(componentSource, /data-testid="mejora-tab-pending"/);
  assert.match(componentSource, /data-testid="mejora-tab-handled"/);
  assert.match(componentSource, /<dialog/);
  assert.match(componentSource, /\(rowClicked\)="onRowClicked\(\$event\)"/);
  assert.doesNotMatch(componentSource, /<article\s+\*ngFor/);
  assert.doesNotMatch(componentSource, /Sugerencias observadas por Watchdog; no se crean Issues automáticamente\./);
});
