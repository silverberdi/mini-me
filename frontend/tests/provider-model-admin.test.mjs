import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';

const root = new URL('../src/app/', import.meta.url);
const read = (path) => fs.readFileSync(new URL(path, root), 'utf8');
const component = read('features/admin-models/admin-models.component.ts');
const routes = read('app.routes.ts');
const shell = read('app.component.ts');

test('administration route reads the real catalogs and renders AG Grid models in the first tab', () => {
  assert.match(routes, /path: 'administracion\/modelos-proveedores'[\s\S]*?AdminModelsComponent/);
  assert.match(shell, /routerLink="\/administracion\/modelos-proveedores"[\s\S]*?Administración/);
  assert.match(component, /\/api\/v1\/admin\/providers\/catalog/);
  assert.match(component, /<ag-grid-angular/);
  assert.doesNotMatch(component, /Harnesses instalados/);
});

test('model toggle sends the row version and changes UI state only from server success', () => {
  assert.match(component, /\/api\/v1\/admin\/providers\/models\/\$\{encodeURIComponent\(model\.id\)\}\/enabled/);
  assert.match(component, /\{ is_enabled: requestedState, version: model\.version \}/);
  assert.match(component, /if \(response\.ok && response\.data\) \{[\s\S]*?models: \(this\.catalog\?\.models \|\| \[\]\)\.map/);
  assert.match(component, /No se pudo cambiar \$\{model\.canonical_model_id\}/);
  assert.match(component, /discovery_status/);
  assert.match(component, /is_enabled/);
});

test('role assignment is retired from AdminModelsComponent to enforce Proyectos as single source of truth', () => {
  assert.doesNotMatch(component, /Asignación por proyecto/);
  assert.doesNotMatch(component, /saveRoleAssignments/);
  assert.doesNotMatch(component, /roleProviders/);
  assert.doesNotMatch(component, /roleModels/);
  assert.doesNotMatch(component, /'\/api\/v1\/projects'/);
});

test('AdminModelsComponent omits artificial test connection controls in compliance with Contrato Rector 2.0', () => {
  assert.doesNotMatch(component, /Test Connection/);
  assert.doesNotMatch(component, /testConnection/);
  assert.doesNotMatch(component, /\/test/);
  assert.doesNotMatch(component, /diagnosticStatusLabel/);
  assert.doesNotMatch(component, /connectionDiagnostics/);
  assert.doesNotMatch(component, /testingProviders/);
});
