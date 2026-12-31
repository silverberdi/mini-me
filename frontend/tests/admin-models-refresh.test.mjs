import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';

const component = fs.readFileSync(
  new URL('../src/app/features/admin-models/admin-models.component.ts', import.meta.url),
  'utf8'
);

test('catalog refresh is a single guarded POST with visible progress and retry state', () => {
  assert.match(component, /data-testid="refresh-provider-catalog"/);
  assert.match(component, /aria-label="Refrescar catálogo"/);
  assert.match(component, /\[disabled\]="refreshingCatalog"/);
  assert.match(component, /if \(this\.refreshingCatalog\) return;/);
  assert.match(component, /this\.api\.post<ProviderRefreshResponse>\('\/api\/v1\/admin\/providers\/refresh', \{\}\)/);
  assert.match(component, /this\.refreshingCatalog = false;/);
  assert.doesNotMatch(component, /setInterval|setTimeout|Test Connection|testConnection|createRun|\/runs/);
});

test('catalog refresh applies only the server catalog and reports partial or safe errors', () => {
  assert.match(component, /this\.catalog = response\.data\.catalog;/);
  assert.match(component, /result\.status !== 'available'/);
  assert.match(component, /Catálogo actualizado con disponibilidad parcial/);
  assert.match(component, /safeRefreshError/);
  assert.match(component, /HTTP \$\{status\}/);
  assert.doesNotMatch(component, /is_enabled\s*:\s*true|enabled:\s*true/);
});

test('existing initial catalog, AG Grid pagination, filters and model toggle remain present', () => {
  assert.match(component, /this\.api\.get<ProviderCatalog>\('\/api\/v1\/admin\/providers\/catalog'\)/);
  assert.match(component, /\[pagination\]="true"/);
  assert.match(component, /\[paginationPageSize\]="10"/);
  assert.match(component, /field: 'is_enabled'/);
  assert.match(component, /toggleModel\(model: RegistryModel/);
  assert.match(component, /\/api\/v1\/admin\/providers\/models\//);
});
