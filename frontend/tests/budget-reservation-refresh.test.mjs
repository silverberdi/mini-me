import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const refresh = await readFile(new URL('../src/app/core/refresh.service.ts', import.meta.url), 'utf8');
const current = await readFile(new URL('../src/app/features/trabajo-actual/trabajo-actual.component.ts', import.meta.url), 'utf8');

test('budget invalidations fetch the authoritative selected-project usage snapshot', () => {
  assert.match(refresh, /async refreshBudgetUsage\(\)/);
  assert.match(refresh, /`\/budget\/usage\?project_id=\$\{encodeURIComponent\(projectId\)\}`/);
  assert.match(refresh, /data\.projection === 'budget'[\s\S]*?refreshBudgetUsage/);
});

test('Trabajo Actual filters reservations to the current Run and renders recorded values', () => {
  assert.match(current, /\['run_id'\] === runId/);
  assert.match(current, /data-testid="run-budget-reservations"/);
  assert.match(current, /reservation\['consumed_amount_usd'\]/);
});
