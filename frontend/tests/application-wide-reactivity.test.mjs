import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const refreshSource = await readFile(new URL('../src/app/core/refresh.service.ts', import.meta.url), 'utf8');
const continuousSource = await readFile(new URL('../src/app/features/mejora-continua/mejora-continua.component.ts', import.meta.url), 'utf8');
const currentWorkSource = await readFile(new URL('../src/app/features/trabajo-actual/trabajo-actual.component.ts', import.meta.url), 'utf8');
const adminSource = await readFile(new URL('../src/app/features/admin-models/admin-models.component.ts', import.meta.url), 'utf8');
const mcpSource = await readFile(new URL('../src/app/features/mcp-connections/mcp-connections.component.ts', import.meta.url), 'utf8');
const appSource = await readFile(new URL('../src/app/app.component.ts', import.meta.url), 'utf8');
const dashboardSource = await readFile(new URL('../src/app/features/dashboard/dashboard.component.ts', import.meta.url), 'utf8');
const trabajoSource = await readFile(new URL('../src/app/features/trabajo/trabajo.component.ts', import.meta.url), 'utf8');
const backlogSource = await readFile(new URL('../src/app/features/backlog/backlog.component.ts', import.meta.url), 'utf8');

test('application state projections reconcile after SSE reconnect and scoped invalidation', () => {
  for (const event of ['run.transition', 'request.created', 'project.pause_changed', 'projection.changed', 'state.resync']) {
    assert.ok(refreshSource.includes(`'${event}'`), `missing ${event} mapping`);
  }
  assert.match(refreshSource, /this\.events\.onopen\s*=\s*\(\)\s*=>\s*\{[\s\S]*?this\.read\(true\)/);
  assert.match(refreshSource, /data\.projection === 'budget'[\s\S]*?refreshBudgetUsage/);
  assert.match(refreshSource, /data\.projection === 'improvement'[\s\S]*?improvementFeedChanged\.next\(\)/);
  for (const projection of ['providers', 'mcp_connections', 'notices', 'operator_notifications']) {
    assert.match(refreshSource, new RegExp(`data\\.projection === '${projection}'`), `missing ${projection} projection`);
  }
  assert.match(refreshSource, /state\.resync'[\s\S]*?reconcileVisibleProjections/);
  assert.match(refreshSource, /reconcileVisibleProjections\(\): Promise<void>[\s\S]*?improvementFeedChanged\.next\(\)/);
  assert.match(refreshSource, /mergeMonotonic<[\s\S]*?updated_at/);
  assert.match(refreshSource, /mergeMonotonic\(this\.runs\(\), runsRes\.data, run => run\.run_id\)/);
  assert.match(refreshSource, /mergeMonotonic\(this\.projects\(\), projRes\.data, project => project\.project_id\)/);
  assert.match(refreshSource, /value\.updated_at && \(!previous\.updated_at \|\| value\.updated_at >= previous\.updated_at\)/);
});

test('global admin, MCP, and notice views subscribe to their persisted invalidation projections', () => {
  assert.match(adminSource, /providerAdminChanges\.subscribe/);
  assert.match(adminSource, /operatorNotificationsChanges\.subscribe/);
  assert.match(adminSource, /watchdogFormDirty\(\)/);
  assert.match(mcpSource, /mcpConnectionsChanges\.subscribe\(\(\) => void this\.load\(\)\)/);
  assert.match(mcpSource, /ngOnDestroy\(\): void[\s\S]*?eventSubscription\?\.unsubscribe\(\)/);
  assert.match(appSource, /noticesChanges\.subscribe\(\(\) => void this\.notices\.load\(\)\)/);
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

test('Dashboard, Trabajo, and Backlog rely on RefreshService without blind polling or form resets', () => {
  for (const [name, src] of [
    ['DashboardComponent', dashboardSource],
    ['TrabajoComponent', trabajoSource],
    ['BacklogComponent', backlogSource],
  ]) {
    assert.doesNotMatch(src, /setInterval\s*\(/, `${name} must not use blind interval polling`);
  }
  assert.match(backlogSource, /refresh\.requests\(\)/);
  assert.match(backlogSource, /newTitle\s*=\s*''/);
  assert.match(backlogSource, /newDescription\s*=\s*''/);
  assert.match(backlogSource, /newCriteria\s*=\s*''/);
});
