import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';

const sourceRoot = new URL('../src/app/', import.meta.url);
const models = fs.readFileSync(new URL('core/models.ts', sourceRoot), 'utf8');
const component = fs.readFileSync(new URL('features/proyectos/proyectos.component.ts', sourceRoot), 'utf8');

test('project policy exposes optional execution pause flags', () => {
  assert.match(models, /export interface ProjectExecutionPolicy \{[\s\S]*?effective_pause\?: boolean;[\s\S]*?global_pause\?: boolean;/);
});

test('project pause state follows effective_pause and administrative status in AG Grid', () => {
  assert.match(component, /d\.execution_policy\?\.effective_pause === true \|\| d\.status === 'PAUSED'.*'Pausado'/);
  assert.match(component, /d\.status \|\| 'ACTIVE'/);
});

test('global pause indicator reads current refreshed projects and disappears when the flag clears', () => {
  assert.match(component, /\*ngIf="isGlobalPauseActive\(\)"[\s\S]*?Pausado globalmente/);
  assert.match(component, /isGlobalPauseActive\(\): boolean \{\s*return this\.refresh\.projects\(\)\.some\(project => project\.execution_policy\?\.global_pause === true\);\s*\}/);
});

test('existing project pause control remains based on administrative status', () => {
  assert.match(component, /\(click\)="toggleProjectPause\(\)"[\s\S]*?refresh\.activeProject\(\)\.status === 'PAUSED' \? '▶ Reanudar' : '⏸ Pausar'/);
});

test('projects expose only the unified Activo checkbox and no global rotation switch', () => {
  assert.doesNotMatch(component, /Rotación automática/);
  assert.doesNotMatch(component, /toggleRotation\(/);
  assert.doesNotMatch(component, /\/api\/v1\/system\/rotation/);
  assert.match(component, /ProjectActiveCellComponent/);
  assert.match(component, /toggleProjectActive\(/);
  assert.match(component, /isProjectActive\(/);
});

test('project detail is a keyboard-dismissible modal with internal scrolling', () => {
  assert.match(component, /role="dialog" aria-modal="true"/);
  assert.match(component, /\(keydown\.escape\)="closeProjectDetail\(\)"/);
  assert.match(component, /max-h-\[80vh\] overflow-y-auto/);
  assert.match(component, /closeProjectDetail\(\)/);
});
