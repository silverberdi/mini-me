import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const refreshSrc = fs.readFileSync(path.join(root, 'src/app/core/refresh.service.ts'), 'utf8');
const appSrc = fs.readFileSync(path.join(root, 'src/app/app.component.ts'), 'utf8');

test('SSE app.version and onopen reconcile data without triggering SW update checks', () => {
  const appVersionBlock = refreshSrc.match(
    /addEventListener\('app\.version',\s*\(event: MessageEvent\)\s*=>\s*\{([\s\S]*?)\n\s*\}\);/
  )?.[1];
  assert.ok(appVersionBlock, 'app.version listener exists');
  assert.match(appVersionBlock, /this\.apiVersion\.set\(data\)/);
  assert.doesNotMatch(appVersionBlock, /requestUpdateCheck|checkForUpdate/);

  const onOpenBlock = refreshSrc.match(/this\.events\.onopen\s*=\s*\(\)\s*=>\s*\{([\s\S]*?)\n\s*\};/)?.[1];
  assert.ok(onOpenBlock, 'events.onopen handler exists');
  assert.match(onOpenBlock, /reconcileVisibleProjections/);
  assert.doesNotMatch(onOpenBlock, /requestUpdateCheck|checkForUpdate/);
});

test('open PWA checks for UI updates on visibility/focus and 60s interval without silent reload', () => {
  assert.match(appSrc, /PWA_UPDATE_CHECK_INTERVAL_MS\s*=\s*60_000/);
  assert.match(appSrc, /setInterval\(\(\)\s*=>\s*\{[\s\S]*?this\.checkForUpdate\(\);[\s\S]*?\},\s*PWA_UPDATE_CHECK_INTERVAL_MS\)/);
  assert.match(appSrc, /@HostListener\('window:focus'\)[\s\S]*?this\.checkForUpdate\(\)/);
  assert.match(appSrc, /@HostListener\('document:visibilitychange'\)[\s\S]*?visibilityState === 'visible'[\s\S]*?this\.checkForUpdate\(\)/);
  const initBody = appSrc.match(/async ngOnInit\(\): Promise<void> \{([\s\S]*?)\n  \}/)?.[1] ?? '';
  assert.ok(initBody.length > 0, 'ngOnInit exists');
  assert.doesNotMatch(initBody, /location\.reload/);
});
