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
    const desktopSidebarStart = appSource.indexOf('<!-- Sidebar Navigation -->');
    assert.ok(desktopSidebarStart > -1 && desktopSidebarStart < mobileDrawerStart);
    const desktopSidebar = appSource.slice(desktopSidebarStart, mobileDrawerStart);
    // #869 allows only the viewport-bounded navigation links to scroll independently.
    const desktopLinksScroll = /<div id="desktop-navigation-content"[^>]*class="[^"]*overflow-y-auto[^"]*"[^>]*>/;
    assert.match(desktopSidebar, desktopLinksScroll);
    assert.equal(desktopSidebar.replace(desktopLinksScroll, '').includes('overflow-y-auto'), false);
    const outsideNavigation = appSource.slice(0, desktopSidebarStart) + appSource.slice(mainContentStart);
    assert.equal(outsideNavigation.includes('overflow-y-auto'), false);
    assert.ok(appSource.slice(mobileDrawerStart, mainContentStart).includes('overflow-y-auto'));
    assert.equal(appSource.includes('overflow-x-hidden'), false);
    assert.ok(appSource.includes('overflow-x-clip'));
    assert.ok(backlogSource.includes('id="backlogProjectSelector"'));
    assert.ok(backlogSource.includes('data-testid="backlog-project-selector"'));
    assert.ok(!trabajoSource.includes('id="trabajoProjectSelector"'));
    assert.ok(!trabajoSource.includes('data-testid="trabajo-project-selector"'));
  });

  it('renders the multi-project card grid and tabbed telemetry surface', () => {
    const cardsIdx = dashboardSource.indexOf('data-testid="active-project-cards"');
    const chartIdx = dashboardSource.indexOf('data-testid="telemetry-panel"');
    const gaugesIdx = dashboardSource.indexOf('data-testid="capacity-gauges-section"');

    assert.ok(cardsIdx > -1);
    assert.ok(chartIdx > cardsIdx);
    assert.ok(gaugesIdx > chartIdx);
    assert.ok(dashboardSource.includes('role="tablist"'));
    assert.ok(dashboardSource.includes('Trabajo activo'));
    assert.ok(dashboardSource.includes('Telemetría y cuota'));
    assert.ok(dashboardSource.includes('aria-selected'));
  });

  it('joins each project active_run to its own active Run and never selects a global first Run', () => {
    assert.ok(dashboardSource.includes('project.active_run?.run_id || project.active_run_id || null'));
    assert.ok(dashboardSource.includes('candidate.run_id === activeRunId && candidate.project_id === project.project_id'));
    assert.doesNotMatch(dashboardSource, /allRuns\(\)\.find\(run => run\.is_active\)/);
    assert.ok(dashboardSource.includes("class=\"font-mono text-slate-500\">—</span>"));
    assert.ok(dashboardSource.includes('isHumanRequired(card.run)'));
    assert.ok(dashboardSource.includes('workCurrentQuery(card.run)'));
    assert.ok(dashboardSource.includes('Esperando capacidad'));
    assert.doesNotMatch(dashboardSource, /Atención Humana Requerida \(HUMAN_REQUIRED\)/);
    assert.ok(refreshSource.includes("'/api/v1/orchestration/runs'") || refreshSource.includes('`/api/v1/orchestration/runs`'));
    assert.ok(refreshSource.includes('projectProgressMap'));
  });
});
