import { expect, test } from '@playwright/test';

test.use({ serviceWorkers: 'block' });

const projects = [
  { project_id: 'alpha', display_name: 'Alpha', status: 'ACTIVE', active_run: { run_id: 'run-alpha', stage: 'IMPLEMENTING', is_active: true } },
  { project_id: 'beta', display_name: 'Beta', status: 'ACTIVE', active_run: { run_id: 'run-beta', stage: 'WAITING_CAPACITY', is_active: true } },
  { project_id: 'gamma', display_name: 'Gamma', status: 'ACTIVE', active_run: null },
  { project_id: 'delta', display_name: 'Delta', status: 'ACTIVE', active_run: { run_id: 'run-delta', stage: 'VERIFYING', is_active: true } },
  { project_id: 'inactive', display_name: 'Inactive', status: 'PAUSED', active_run: null },
];

let betaStage = 'WAITING_CAPACITY';

function runs() {
  return [
    { run_id: 'run-alpha', project_id: 'alpha', request_id: 'request-alpha', change_name: 'alpha-change', stage: 'IMPLEMENTING', status: 'RUNNING', is_active: true },
    { run_id: 'run-beta', project_id: 'beta', request_id: 'request-beta', change_name: 'beta-change', stage: betaStage, status: betaStage === 'WAITING_CAPACITY' ? 'WAITING_CAPACITY' : 'RUNNING', is_active: true },
    { run_id: 'run-delta', project_id: 'delta', request_id: 'request-delta', change_name: 'delta-change', stage: 'VERIFYING', status: 'HUMAN_REQUIRED', human_gate: 'HUMAN_REQUIRED', is_active: true },
  ];
}

async function stubDashboardApi(page: import('@playwright/test').Page): Promise<void> {
  await page.addInitScript(() => localStorage.setItem('minime_selected_project_id', 'alpha'));
  await page.route('**/api/**', async route => {
    const url = new URL(route.request().url());
    let body: unknown = [];
    if (url.pathname === '/api/v1/auth/me') body = { authenticated: true, user: { email: 'e2e@example.com', name: 'E2E' } };
    else if (url.pathname === '/api/v1/projects') body = projects;
    else if (url.pathname === '/api/v1/orchestration/runs') body = runs();
    else if (url.pathname.endsWith('/requests')) {
      const projectId = url.pathname.split('/')[4];
      body = projectId && ['alpha', 'beta', 'delta'].includes(projectId)
        ? [{ request_id: `request-${projectId}`, project_id: projectId, issue_number: projectId === 'alpha' ? 101 : projectId === 'beta' ? 102 : 104, title: `${projectId} issue`, status: 'IN_PROGRESS' }]
        : [];
    } else if (url.pathname === '/api/v1/dashboard/overview') body = { cost: { status: 'no_data', providers: [], series: [] } };
    else if (url.pathname === '/api/v1/providers/quotas') body = { providers: [] };
    else if (url.pathname === '/api/v1/events') return route.abort();
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  });
}

test.describe('Dashboard multi-project work cards', () => {
  for (const [viewportName, viewport, expectedColumns] of [
    ['desktop', { width: 1440, height: 900 }, 3],
    ['tablet', { width: 768, height: 1024 }, 2],
    ['mobile', { width: 360, height: 800 }, 1],
  ] as const) {
    test(`${viewportName} renders active projects with its own run`, async ({ page }, testInfo) => {
      await page.setViewportSize(viewport);
      await stubDashboardApi(page);
      await page.goto('/dashboard');

      await expect(page.getByTestId('active-project-cards')).toBeVisible();
      await expect(page.getByTestId('project-work-card-alpha')).toContainText('Alpha');
      await expect(page.getByTestId('project-work-card-alpha')).toContainText('alpha-change');
      await expect(page.getByTestId('project-work-card-beta')).toContainText('Beta');
      await expect(page.getByTestId('project-work-card-delta')).toContainText('Delta');
      await expect(page.getByTestId('project-work-card-gamma')).toContainText('Sin ejecución en curso');
      await expect(page.getByTestId('project-work-card-inactive')).toHaveCount(0);
      await expect(page.getByTestId('project-work-card-delta').getByTestId('project-attention')).toHaveText('Requiere atención');
      await expect(page.getByTestId('project-work-card-beta').getByTestId('project-attention')).toHaveCount(0);

      const columns = await page.getByTestId('project-work-grid').evaluate(element => getComputedStyle(element).gridTemplateColumns.split(' ').length);
      expect(columns).toBe(expectedColumns);
      expect(await page.locator('html').evaluate(element => element.scrollWidth)).toBeLessThanOrEqual(viewport.width);
      await page.screenshot({ path: testInfo.outputPath(`dashboard-${viewportName}.png`), fullPage: true });
    });
  }

  test('does not invent progress when the project has no measured requests', async ({ page }) => {
    await stubDashboardApi(page);
    await page.goto('/dashboard');
    const gamma = page.getByTestId('project-work-card-gamma');
    await expect(gamma).toContainText('Sin evidencia de avance');
    await expect(gamma.getByText(/%/)).toHaveCount(0);
  });

  test('reconnect refresh keeps project/run identity isolated', async ({ page }) => {
    await stubDashboardApi(page);
    await page.goto('/dashboard');
    await expect(page.getByTestId('project-work-card-beta')).toContainText('WAITING_CAPACITY');
    betaStage = 'VERIFYING';
    await page.evaluate(() => window.dispatchEvent(new Event('online')));
    await expect(page.getByTestId('project-work-card-beta')).toContainText('Verificación');
    await expect(page.getByTestId('project-work-card-alpha')).toContainText('alpha-change');
    await expect(page.getByTestId('project-work-card-delta')).toContainText('delta-change');
  });
});
