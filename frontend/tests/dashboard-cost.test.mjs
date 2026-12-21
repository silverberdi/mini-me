import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import ts from 'typescript';

const dashboard = await readFile(new URL('../src/app/features/dashboard/dashboard.component.ts', import.meta.url), 'utf8');
const refresh = await readFile(new URL('../src/app/core/refresh.service.ts', import.meta.url), 'utf8');

test('dashboard renders ledger costs by provider/model and has an explicit no-data state', () => {
  assert.match(refresh, /\/api\/v1\/dashboard\/overview/);
  assert.match(refresh, /readonly cost = signal<DashboardCost>/);
  assert.match(dashboard, /Por proveedor \/ modelo/);
  assert.match(dashboard, /Sin datos de costo liquidado/);
  assert.match(dashboard, /Sin datos verificables para esta dimensión/);
  assert.doesNotMatch(dashboard, /\(r as any\)\.tokens/);
  assert.doesNotMatch(dashboard, /displayVal = 'CLI'/);
});

test('provider quota labels preserve observation source and timestamp', () => {
  assert.match(dashboard, /fuente \$\{quota\.source\}; observado \$\{quota\.observed_at\}/);
  assert.match(dashboard, /this\.observationDetails\(quota\)/);
});

test('the dashboard cost chart maps API series to the SVG view model', async () => {
  const source = await readFile(
    new URL('../src/app/features/dashboard/dashboard-cost-chart.ts', import.meta.url),
    'utf8',
  );
  const compiled = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const chart = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`);
  const points = chart.toDashboardCostChartPoints([
    { day: '2026-08-01', provider: 'deepseek_direct', model: 'deepseek/deepseek-flash', amount_usd: '0.123456' },
    { day: '2026-08-01', provider: 'openrouter', model: 'openrouter/deepseek/deepseek-r1-0528', amount_usd: '1.200000' },
    { day: '2026-08-01', provider: 'openrouter', model: 'Modelo no identificado', amount_usd: '0.020000' },
  ]);

  assert.deepEqual(points.map(({ label, displayVal }) => [label, displayVal]), [
    ['deepseek_direct · deepseek/deepseek-flash', '$0.123456'],
    ['openrouter · openrouter/deepseek/deepseek-r1-0528', '$1.200000'],
    ['openrouter · Modelo no identificado', '$0.020000'],
  ]);
  assert.equal(points.length, 3);
});

test('dashboard exposes temporal range chips (7d, 14d, 30d, 90d) and queries telemetry with window_days', () => {
  assert.match(dashboard, /telemetry-window-/);
  assert.match(dashboard, /availableWindowDays/);
  assert.match(dashboard, /setWindowDays/);
  assert.match(refresh, /readonly telemetryWindowDays = signal/);
  assert.match(refresh, /setTelemetryWindowDays/);
  assert.match(refresh, /\/api\/v1\/dashboard\/telemetry\?window_days=/);
});
