import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';

const adminSource = fs.readFileSync(
  new URL('../src/app/features/admin-models/admin-models.component.ts', import.meta.url),
  'utf8'
);

test('AdminModelsComponent organizes content into 2 tabs and removes Harnesses instalados', () => {
  assert.match(adminSource, /readonly activeTab = signal<'models' \| 'settings'>\('models'\);/);
  assert.match(adminSource, /data-testid="admin-tab-models"/);
  assert.match(adminSource, /data-testid="admin-tab-settings"/);
  assert.doesNotMatch(adminSource, /Harnesses instalados/);
  assert.doesNotMatch(adminSource, /refreshHarnesses/);
});

test('AdminModelsComponent uses themed AG Grid paginated at 10 rows with filters and toggle cell', () => {
  assert.match(adminSource, /\[theme\]="gridTheme"/);
  assert.match(adminSource, /\[pagination\]="true"/);
  assert.match(adminSource, /\[paginationPageSize\]="10"/);
  assert.match(adminSource, /AdminModelToggleCellComponent/);
  assert.match(adminSource, /colId:\s*'provider_model'[\s\S]*?filter:\s*'agTextColumnFilter'/);
  assert.match(adminSource, /field:\s*'harness_id'[\s\S]*?filter:\s*'agTextColumnFilter'/);
  assert.match(adminSource, /colId:\s*'discovery_status'[\s\S]*?filter:\s*'agTextColumnFilter'/);
  assert.match(adminSource, /field:\s*'is_enabled'[\s\S]*?filter:\s*'agTextColumnFilter'/);
});

test('Watchdog controls use uniform height and styling classes', () => {
  const selectModel = adminSource.match(/data-testid="watchdog-model-select"[\s\S]*?class="([^"]+)"/)?.[1];
  const inputThreshold = adminSource.match(/data-testid="watchdog-threshold-input"[\s\S]*?class="([^"]+)"/)?.[1];
  const selectMode = adminSource.match(/data-testid="watchdog-mode-select"[\s\S]*?class="([^"]+)"/)?.[1];
  assert.ok(selectModel && inputThreshold && selectMode);
  assert.equal(selectModel, inputThreshold);
  assert.equal(inputThreshold, selectMode);
  assert.match(selectModel, /\bh-10\b/);
});
