import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';

const packageJson = JSON.parse(fs.readFileSync(new URL('../package.json', import.meta.url), 'utf8'));
const lineChartSrc = fs.readFileSync(
  new URL('../src/app/shared/line-chart/line-chart.component.ts', import.meta.url),
  'utf8',
);
const dashboardSrc = fs.readFileSync(
  new URL('../src/app/features/dashboard/dashboard.component.ts', import.meta.url),
  'utf8',
);

test('LineChartComponent uses Chart.js 4 directly without wrappers and leaves missing points as null', () => {
  assert.match(packageJson.dependencies['@angular/core'], /^\^?18\.2\./);
  assert.match(packageJson.dependencies['chart.js'], /^\^?4\./);
  assert.equal(packageJson.dependencies['ng2-charts'], undefined);
  assert.match(lineChartSrc, /from 'chart\.js'/);
  assert.match(lineChartSrc, /LineController/);
  assert.match(lineChartSrc, /spanGaps:\s*false/);
  assert.match(lineChartSrc, /min:\s*0/);
  assert.match(lineChartSrc, /yMax:\s*number \| null = 100/);
  assert.match(lineChartSrc, /ngAfterViewInit\(\): void[\s\S]*?new Chart\(ctx, config\)/);
  assert.match(lineChartSrc, /ngOnChanges\(changes: SimpleChanges\): void[\s\S]*?this\.chart\.update\('none'\)/);
  assert.match(lineChartSrc, /ngOnDestroy\(\): void[\s\S]*?this\.chart\?\.destroy\(\)/);
  assert.match(lineChartSrc, /onCanvasKeydown\(event: KeyboardEvent\): void/);
  assert.match(lineChartSrc, /<table class="sr-only"/);
});

test('DashboardComponent renders autonomy with LineChartComponent while preserving Time and Cost views', () => {
  assert.match(dashboardSrc, /chart-card-autonomy/);
  assert.match(dashboardSrc, /<app-line-chart/);
  assert.match(dashboardSrc, /byBucket\.has\(bucket\) \? byBucket\.get\(bucket\)! : null/);
  assert.match(dashboardSrc, /effectiveSelectedAutonomyTimestamp = computed/);
  assert.match(dashboardSrc, /autonomy-outcome-summary/);
  assert.match(dashboardSrc, /telemetry-coverage-limitation/);
  assert.match(dashboardSrc, /chart-card-time/);
  assert.match(dashboardSrc, /<app-stacked-bar-chart/);
  assert.match(dashboardSrc, /Rescates externos/);
});
