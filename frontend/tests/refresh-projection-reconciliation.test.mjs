import test from 'node:test';
import assert from 'node:assert/strict';

import { reconcileScopedSnapshot, reconcileSnapshot } from './support/projection-reconciliation.mjs';

const projectId = value => value.project_id;
const runId = value => value.run_id;

test('authoritative project snapshots remove absent entities and retain changed fields', () => {
  const current = [
    { project_id: 'p1', status: 'ACTIVE', agent_profiles: { execution: 'codex' }, updated_at: '2026-12-31T10:00:00Z' },
    { project_id: 'p2', status: 'ACTIVE', updated_at: '2026-12-31T10:01:00Z' },
  ];
  const incoming = [
    { project_id: 'p1', status: 'PAUSED', agent_profiles: { execution: 'opencode' }, updated_at: '2026-12-31T10:02:00Z' },
  ];

  assert.deepEqual(reconcileSnapshot(current, incoming, projectId), incoming);
});

test('older entity observations cannot roll back a profile or active-run change', () => {
  const current = [{ project_id: 'p1', status: 'ACTIVE', active_run_id: 'run-2', updated_at: '2026-12-31T10:02:00Z' }];
  const incoming = [{ project_id: 'p1', status: 'ACTIVE', active_run_id: 'run-1', updated_at: '2026-12-31T10:01:00Z' }];

  assert.deepEqual(reconcileSnapshot(current, incoming, projectId), current);
});

test('a current-generation snapshot without a version is accepted rather than hiding a legitimate change', () => {
  const current = [{ project_id: 'p1', status: 'ACTIVE', active_run_id: 'run-1', updated_at: '2026-12-31T10:02:00Z' }];
  const incoming = [{ project_id: 'p1', status: 'PAUSED', active_run_id: null }];

  assert.deepEqual(reconcileSnapshot(current, incoming, projectId), incoming);
});

test('scoped run snapshots replace only the selected project and remove its absent runs', () => {
  const current = [
    { run_id: 'p1-run-1', project_id: 'p1', status: 'RUNNING', updated_at: '2026-12-31T10:00:00Z' },
    { run_id: 'p1-run-2', project_id: 'p1', status: 'DONE', updated_at: '2026-12-31T10:01:00Z' },
    { run_id: 'p2-run-1', project_id: 'p2', status: 'RUNNING', updated_at: '2026-12-31T10:00:00Z' },
  ];
  const incoming = [{ run_id: 'p1-run-1', project_id: 'p1', status: 'DONE', updated_at: '2026-12-31T10:02:00Z' }];

  assert.deepEqual(
    reconcileScopedSnapshot(current, incoming, 'p1', run => run.project_id, runId),
    [current[2], incoming[0]],
  );
});
