import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const appSource = fs.readFileSync(path.resolve('src/app/app.component.ts'), 'utf8');
const backlogSource = fs.readFileSync(path.resolve('src/app/features/backlog/backlog.component.ts'), 'utf8');
const trabajoSource = fs.readFileSync(path.resolve('src/app/features/trabajo/trabajo.component.ts'), 'utf8');
const dashboardSource = fs.readFileSync(path.resolve('src/app/features/dashboard/dashboard.component.ts'), 'utf8');
const refreshSource = fs.readFileSync(path.resolve('src/app/core/refresh.service.ts'), 'utf8');

describe('Dashboard multi-project layout and header cleanup', () => {
  it('removes project selector, progress bar and nested scroll from global shell and places selector in Backlog and Trabajo', () => {
    assert.equal(appSource.includes('id="projectSelector"'), false);
    assert.equal(appSource.includes('Avance:'), false);
    const mobileDrawerStart = appSource.indexOf('<!-- Mobile Navigation Drawer -->');
    const mainContentStart = appSource.indexOf('<!-- Main Content Area -->');
    assert.ok(mobileDrawerStart > -1);
    assert.ok(mainContentStart > mobileDrawerStart);
    const outsideMobileDrawer = appSource.slice(0, mobileDrawerStart) + appSource.slice(mainContentStart);
    assert.equal(outsideMobileDrawer.includes('overflow-y-auto'), false);
    assert.ok(appSource.slice(mobileDrawerStart, mainContentStart).includes('overflow-y-auto'));
    assert.equal(appSource.includes('overflow-x-hidden'), false);
    assert.ok(appSource.includes('overflow-x-clip'));
    assert.ok(backlogSource.includes('id="backlogProjectSelector"'));
    assert.ok(backlogSource.includes('data-testid="backlog-project-selector"'));
    assert.ok(!trabajoSource.includes('id="trabajoProjectSelector"'));
    assert.ok(!trabajoSource.includes('data-testid="trabajo-project-selector"'));
  });

  it('orders Dashboard sections as active change, active project progress, charts, and quota gauges', () => {
    const activeChangeIdx = dashboardSource.indexOf('data-testid="active-change-card"');
    const progressIdx = dashboardSource.indexOf('data-testid="active-projects-progress"');
    const chartIdx = dashboardSource.indexOf('data-testid="temporal-telemetry-chart"');
    const gaugesIdx = dashboardSource.indexOf('data-testid="capacity-gauges-section"');

    assert.ok(activeChangeIdx > -1);
    assert.ok(progressIdx > activeChangeIdx);
    assert.ok(chartIdx > progressIdx);
    assert.ok(gaugesIdx > chartIdx);
  });

  it('resolves activeRun independently of selected project and tracks per-project progress', () => {
    assert.ok(dashboardSource.includes('this.refresh.allRuns().find(run => run.is_active) ?? null'));
    assert.ok(refreshSource.includes("'/api/v1/orchestration/runs'") || refreshSource.includes('`/api/v1/orchestration/runs`'));
    assert.ok(refreshSource.includes('projectProgressMap'));
  });
});
