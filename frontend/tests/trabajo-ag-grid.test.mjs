import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

const trabajoSource = fs.readFileSync(
  new URL('../src/app/features/trabajo/trabajo.component.ts', import.meta.url),
  'utf8'
);
const themeSource = fs.readFileSync(
  new URL('../src/app/shared/ag-grid-theme.ts', import.meta.url),
  'utf8'
);

test('Trabajo removes header project selector and feeds AG Grid from allRuns sorted newest-first', () => {
  assert.doesNotMatch(trabajoSource, /trabajoProjectSelector/);
  assert.match(trabajoSource, /this\.refresh\.allRuns\(\)/);
  assert.match(trabajoSource, /timestamp\(b\) - timestamp\(a\)/);
  assert.match(trabajoSource, /<ag-grid-angular/);
  assert.match(trabajoSource, /\[rowData\]="sortedAllRuns\(\)"/);
});

test('Trabajo AG Grid configures 10-row pagination, omits Run ID and Accion, and filters project/stage/status', () => {
  assert.match(trabajoSource, /\[pagination\]="true"/);
  assert.match(trabajoSource, /\[paginationPageSize\]="10"/);
  assert.doesNotMatch(trabajoSource, /headerName:\s*'Run ID'/);
  assert.doesNotMatch(trabajoSource, /headerName:\s*'Acción'/);
  assert.match(trabajoSource, /field:\s*'project_id'[\s\S]*?filter:\s*'agTextColumnFilter'/);
  assert.match(trabajoSource, /field:\s*'stage'[\s\S]*?filter:\s*'agTextColumnFilter'/);
  assert.match(trabajoSource, /field:\s*'status'[\s\S]*?filter:\s*'agTextColumnFilter'/);
  assert.match(trabajoSource, /onRowClicked\(/);
});

test('shared AG Grid theme defines mini me palette and Spanish localization', () => {
  assert.match(themeSource, /export const minimeAgGridTheme = themeQuartz/);
  assert.match(themeSource, /colorSchemeDarkBlue/);
  assert.match(themeSource, /MINIME_AG_GRID_LOCALE_ES/);
});

test('Trabajo summary cards omit internal run_id and backend eligibility filler, and grid cells use uniform typography', () => {
  const cardsSection = trabajoSource.match(/data-testid="trabajo-summary-cards"([\s\S]*?)<!-- Execution History Grid/)?.[1] ?? '';
  assert.ok(cardsSection.length > 0, 'summary cards section exists');
  assert.doesNotMatch(cardsSection, /activeRun\(\)\?\.run_id/);
  assert.doesNotMatch(cardsSection, /lastCompletedRun\(\)\?\.run_id/);
  assert.doesNotMatch(cardsSection, /La elegibilidad se determina estrictamente en el backend\./);
  assert.doesNotMatch(cardsSection, /Ver Evidencias/);
  assert.match(cardsSection, /data-testid="last-completed-run-link"/);
  const colDefsBlock = trabajoSource.match(/readonly columnDefs:[\s\S]*?\];/)?.[0] ?? '';
  assert.doesNotMatch(colDefsBlock, /text-xs|font-mono/);
});
