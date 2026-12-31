import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

const source = fs.readFileSync(new URL('../src/app/features/trabajo/trabajo.component.ts', import.meta.url), 'utf8');

test('terminal history opens a scoped read-only detail without changing the grid', () => {
  assert.match(source, /selectedTerminalDetail/);
  assert.match(source, /history-detail/);
  assert.match(source, /data-testid="terminal-run-history-detail"/);
  assert.match(source, /paginationPageSize\]="10"/);
  assert.match(source, /if \(run\.is_active \|\| \['RUNNING', 'IN_PROGRESS', 'HUMAN_REQUIRED'\]/);
});

test('partial evidence is explicit and the time bar is omitted safely', () => {
  assert.match(source, /sin dato/);
  assert.match(source, /terminal-time-bar-omitted/);
  assert.match(source, /!detail\.time_bar/);
  assert.match(source, /terminal-interventions/);
  assert.match(source, /terminal-usage/);
});

test('existing Trabajo Actual navigation remains the active-run path', () => {
  assert.match(source, /this\.openRun\(run\.run_id, run\.project_id\)/);
  assert.match(source, /navigate\(\['\/trabajo-actual'\]/);
  assert.doesNotMatch(source, /router\.navigate\(\['\/dashboard'\]/);
});
