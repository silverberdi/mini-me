import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';

const lineChartSrc = fs.readFileSync(
  new URL('../src/app/shared/line-chart/line-chart.component.ts', import.meta.url),
  'utf8',
);
const dashboardSrc = fs.readFileSync(
  new URL('../src/app/features/dashboard/dashboard.component.ts', import.meta.url),
  'utf8',
);

test('LineChartComponent supports configurable unit and optional yMax while preserving null missing points', () => {
  assert.match(lineChartSrc, /@Input\(\) unit = '%'/);
  assert.match(lineChartSrc, /@Input\(\) yMax: number \| null = 100/);
  assert.match(lineChartSrc, /spanGaps:\s*false/);
  assert.match(lineChartSrc, /beginAtZero:\s*true/);
  assert.match(lineChartSrc, /ds\.data\[i\] === null \|\| ds\.data\[i\] === undefined \? 'Sin datos' : ds\.data\[i\] \+ unit/);
  assert.match(lineChartSrc, /this\.chart\.update\('none'\)/);
});

test('DashboardComponent renders Time dimension with LineChartComponent and retires obsolete SVG telemetry chart', () => {
  assert.match(dashboardSrc, /chart-card-time/);
  assert.match(dashboardSrc, /testId="time-line-chart-panel"/);
  assert.match(dashboardSrc, /unit=" min"/);
  assert.match(dashboardSrc, /\[yMax\]="null"/);
  assert.match(dashboardSrc, /effectiveSelectedTimeTimestamp = computed/);
  assert.match(dashboardSrc, /buildLineDatasets\(/);
  assert.doesNotMatch(dashboardSrc, /<svg/);
  assert.doesNotMatch(dashboardSrc, /seriesPoints\(/);
  assert.doesNotMatch(dashboardSrc, /temporalTimeAxisLabel\(/);
  assert.match(dashboardSrc, /rescate externo/);
  assert.match(dashboardSrc, /Espera por rescate externo/);
});
