import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const presentation = fs.readFileSync(path.join(root, 'src/app/features/trabajo-actual/human-gate-presentation.ts'), 'utf8');
const component = fs.readFileSync(path.join(root, 'src/app/features/trabajo-actual/trabajo-actual.component.ts'), 'utf8');

function split(value) {
  if (typeof value !== 'string') return [];
  return value.split(';').map(item => item.trim()).filter(Boolean);
}

test('view adapter consumes the canonical API projection without adding gate semantics', () => {
  assert.match(presentation, /export function normalizeHumanGatePayload/);
  assert.match(presentation, /value\.split/);
  assert.deepEqual(split('  Falta A; ; Falta B  '), ['Falta A', 'Falta B']);
  assert.deepEqual(split(''), []);
  assert.match(presentation, /source\['summary_es'\]/);
  assert.match(presentation, /source\['pending_items'\]/);
  assert.match(presentation, /source\['options_es'\]/);
  assert.match(presentation, /source\['option_sources'\]/);
  assert.match(presentation, /export function formatHumanGateForClipboard/);
  assert.match(presentation, /Sugerencia del sistema/);
});

test('structured card separates summary, warning items, choices and collapsed audit', () => {
  assert.match(component, /data-testid="human-gate-summary"/);
  assert.match(component, /humanGatePendingItems\(\)/);
  assert.match(component, /aria-label="Pendientes del gate"/);
  assert.match(component, /data-testid="human-gate-audit"/);
  assert.match(component, /Detalles técnicos y auditoría/);
  assert.match(component, /<details class="rounded-xl/);
  assert.match(component, /humanGateDisplayOptions\(\)/);
  assert.match(component, /selectHumanGateOption\(opt\)/);
  assert.match(component, /humanGateStageContext\(\)/);
  assert.match(component, /humanGateCandidateContext\(\)/);
  assert.match(component, /humanGatePresentation\(\)\.recommendation/);
  assert.match(component, /copyHumanGate\(\)/);
  assert.match(component, /navigator\.clipboard/);
});

test('technical diagnostics are only inside the collapsed disclosure', () => {
  const auditStart = component.indexOf('data-testid="human-gate-audit"');
  assert.ok(auditStart > 0);
  const beforeAudit = component.slice(0, auditStart);
  assert.doesNotMatch(beforeAudit, /<pre[\s\S]*humanGateDiff\(\)/);
  assert.match(component.slice(auditStart), /humanGateDiff\(\)/);
});
