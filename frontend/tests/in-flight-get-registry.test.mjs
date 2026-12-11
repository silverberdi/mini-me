import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';
import ts from 'typescript';

const source = fs.readFileSync(
  new URL('../src/app/core/in-flight-get-registry.ts', import.meta.url),
  'utf8',
);
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
}).outputText;
const { InFlightGetRegistry } = await import(
  `data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`
);

test('aborting one refresh keeps a shared GET alive for its other subscribers', async () => {
  const registry = new InFlightGetRegistry();
  const obsoleteRefresh = new AbortController();
  let networkSignal;
  let resolveRequest;
  const request = signal => {
    networkSignal = signal;
    return new Promise(resolve => { resolveRequest = resolve; });
  };

  const obsoleteResult = registry.get('/api/v1/projects/p1/requests', request, obsoleteRefresh.signal);
  const eventRefreshResult = registry.get('/api/v1/projects/p1/requests', request);
  obsoleteRefresh.abort();

  assert.equal(networkSignal.aborted, false);
  assert.equal((await obsoleteResult).aborted, true);
  resolveRequest({ ok: true, status: 200, data: [{ issue_number: 657 }] });
  assert.deepEqual((await eventRefreshResult).data, [{ issue_number: 657 }]);
});

test('the shared GET is cancelled after its last subscriber leaves', async () => {
  const registry = new InFlightGetRegistry();
  const refresh = new AbortController();
  let networkSignal;
  const result = registry.get('/api/v1/projects/p1/requests', signal => {
    networkSignal = signal;
    return new Promise(() => {});
  }, refresh.signal);

  refresh.abort();

  assert.equal(networkSignal.aborted, true);
  assert.equal((await result).aborted, true);
});
