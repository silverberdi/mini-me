import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const refreshSource = await readFile(new URL('../src/app/core/refresh.service.ts', import.meta.url), 'utf8');
const continuousSource = await readFile(new URL('../src/app/features/mejora-continua/mejora-continua.component.ts', import.meta.url), 'utf8');
const currentWorkSource = await readFile(new URL('../src/app/features/trabajo-actual/trabajo-actual.component.ts', import.meta.url), 'utf8');

test('application state projections reconcile after SSE reconnect and scoped invalidation', () => {
  for (const event of ['run.transition', 'request.created', 'project.pause_changed', 'projection.changed', 'state.resync']) {
    assert.ok(refreshSource.includes(`'${event}'`), `missing ${event} mapping`);
  }
  assert.match(refreshSource, /this\.events\.onopen\s*=\s*\(\)\s*=>\s*\{[\s\S]*?this\.read\(true\)/);
  assert.match(refreshSource, /data\.projection === 'budget'[\s\S]*?refreshBudgetUsage/);
  assert.match(refreshSource, /data\.projection === 'improvement'[\s\S]*?improvementFeedChanged\.next\(\)/);
  assert.match(refreshSource, /state\.resync'[\s\S]*?reconcileVisibleProjections/);
  assert.match(refreshSource, /reconcileVisibleProjections\(\): Promise<void>[\s\S]*?improvementFeedChanged\.next\(\)/);
});

test('background invalidations update continuous improvement without replacing form/filter state', () => {
  assert.match(continuousSource, /improvementFeedChanges\.subscribe\(\(\) => void this\.load\(\)\)/);
  assert.match(continuousSource, /projectFilter = ''/);
  assert.match(continuousSource, /statusFilter: ''/);
});

test('Trabajo actual renders persisted reservation values only', () => {
  for (const field of ['status', 'reserved_amount_usd', 'consumed_amount_usd', 'consumed_input_tokens', 'consumed_output_tokens']) {
    assert.ok(currentWorkSource.includes(`reservation['${field}']`), `missing persisted ${field}`);
  }
  assert.match(currentWorkSource, /runReservations\(\)/);
  assert.doesNotMatch(currentWorkSource, /estimated_cost|estimatedCost|projected_cost/i);
});

test('RefreshService does not add blind interval polling for application data', () => {
  assert.doesNotMatch(refreshSource, /setInterval\s*\(/);
});
