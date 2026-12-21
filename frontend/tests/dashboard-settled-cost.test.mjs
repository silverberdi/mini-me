import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';

const packageJson = JSON.parse(fs.readFileSync(new URL('../package.json', import.meta.url), 'utf8'));
const chartSrc = fs.readFileSync(
  new URL('../src/app/shared/stacked-bar-chart/stacked-bar-chart.component.ts', import.meta.url),
  'utf8',
);
const dashboardSrc = fs.readFileSync(
  new URL('../src/app/features/dashboard/dashboard.component.ts', import.meta.url),
  'utf8',
);
const refreshSrc = fs.readFileSync(
  new URL('../src/app/core/refresh.service.ts', import.meta.url),
  'utf8',
);

test('frontend uses chart.js v4 directly on Angular 18.2 without wrappers', () => {
  assert.match(packageJson.dependencies['@angular/core'], /^\^?18\.2\./);
  assert.match(packageJson.dependencies['chart.js'], /^\^?4\./);
  assert.equal(packageJson.dependencies['ng2-charts'], undefined);
  assert.match(chartSrc, /from 'chart\.js'/);
});

test('StackedBarChartComponent keeps single Chart instance and updates in-place with keyboard and text fallback', () => {
  assert.match(chartSrc, /ngAfterViewInit\(\): void[\s\S]*?new Chart\(ctx, config\)/);
  assert.match(chartSrc, /ngOnChanges\(changes: SimpleChanges\): void[\s\S]*?this\.chart\.update\('none'\)/);
  assert.match(chartSrc, /ngOnDestroy\(\): void[\s\S]*?this\.chart\?\.destroy\(\)/);
  assert.match(chartSrc, /onCanvasKeydown\(event: KeyboardEvent\): void/);
  assert.match(chartSrc, /<table class="sr-only"/);
});

test('DashboardComponent integrates settled-cost Chart.js view and preserves Time and Quality views', () => {
  assert.match(dashboardSrc, /selectedDimension\(\) === 'cost'/);
  assert.match(dashboardSrc, /<app-stacked-bar-chart/);
  assert.match(dashboardSrc, /costBreakdownMode = signal<'by_project' \| 'by_model'>\('by_project'\)/);
  assert.match(dashboardSrc, /effectiveSelectedCostBucket = computed/);
  assert.match(dashboardSrc, /Sin atribuir/);
  assert.match(dashboardSrc, /\*ngIf="selectedDimension\(\) === 'autonomy' \|\| selectedDimension\(\) === 'time'"/);
  const settledSets = refreshSrc.match(/if \(res\.data\.settled_cost\) this\.settledCost\.set\(res\.data\.settled_cost\)/g) ?? [];
  assert.equal(settledSets.length, 2, 'both read() and refreshDashboard() must hydrate settledCost');
});
