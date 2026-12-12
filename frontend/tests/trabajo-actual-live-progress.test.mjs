import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const component = fs.readFileSync(
  path.join(root, 'src/app/features/trabajo-actual/trabajo-actual.component.ts'),
  'utf8',
);

test('active invocation displays only observed identity and its persisted start', () => {
  assert.match(component, /active_invocation: \{/);
  assert.match(component, /invocation\.execution_role \|\| 'No disponible'/);
  assert.match(component, /invocation\.provider_id \|\| 'No disponible'/);
  assert.match(component, /invocation\.model_id \|\| 'No disponible'/);
  assert.match(component, /Date\.parse\(invocation\.started_at\)/);
  assert.match(component, /data-testid="invocation-elapsed"/);
});

test('recovery history is presented separately and gate state does not synthesize invocation', () => {
  assert.match(component, /data-testid="worktree-recovery-history"/);
  assert.match(component, /\*ngIf="supervision\.active_invocation as invocation"/);
  assert.doesNotMatch(component, /active_invocation.*\|\|.*targetRun\(\).*stage/);
});

test('watchdog refresh follows run refreshes and the elapsed timer is cleaned up', () => {
  assert.match(component, /this\.refresh\.lastUpdated\(\)/);
  assert.match(component, /setInterval\(\(\) => this\.invocationClock\.set\(Date\.now\(\)\), 1000\)/);
  assert.match(component, /onCleanup\(\(\) => \{\s*clearInterval\(timer\)/);
  assert.match(component, /ngOnDestroy\(\): void/);
  assert.match(component, /clearInterval\(this\.invocationTimer\)/);
});
