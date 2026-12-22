import { expect, test } from '@playwright/test';
import { setupAuthSession } from './helpers';

test('Proyectos renders AG Grid paginated at 10, unifies Activo checkbox without opening modal, and opens detail modal on row click', async ({
  context,
  page,
}) => {
  let projects = Array.from({ length: 12 }, (_, idx) => {
    const n = idx + 1;
    const isActive = n % 2 === 1;
    return {
      project_id: `proj-${String(n).padStart(2, '0')}`,
      display_name: `Proyecto ${String(n).padStart(2, '0')}`,
      repository: `silverberdi/repo-${n}`,
      github_repo: `silverberdi/repo-${n}`,
      base_branch: 'main',
      status: isActive ? 'ACTIVE' : 'PAUSED',
      execution_policy: { is_executor: isActive, effective_pause: !isActive },
      active_run: null,
      deferred_transitions: [],
    };
  });

  const apiCalls: string[] = [];

  await setupAuthSession(context);
  await page.route('**/api/v1/**', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: '[]' });
  });
  await page.route('**/api/v1/auth/me*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ authenticated: true, email: 'op@mini-me.local', name: 'Operator' }),
    });
  });
  await page.route(/\/api\/v1\/projects(\/|$)/, async (route) => {
    const url = new URL(route.request().url());
    if (route.request().method() === 'GET' && url.pathname === '/api/v1/projects') {
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(projects) });
    }
    if (route.request().method() === 'POST' && url.pathname === '/api/v1/projects/proj-01/pause') {
      apiCalls.push('pause:proj-01');
      projects[0] = { ...projects[0], status: 'PAUSED' };
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(projects[0]) });
    }
    if (route.request().method() === 'POST' && url.pathname === '/api/v1/projects/proj-01/participation') {
      apiCalls.push(`participation:proj-01:${url.searchParams.get('enabled')}`);
      projects[0] = {
        ...projects[0],
        execution_policy: { is_executor: url.searchParams.get('enabled') === 'true', effective_pause: true },
      };
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(projects[0]) });
    }
    if (route.request().method() === 'POST' && url.pathname === '/api/v1/projects/proj-02/resume') {
      // Simulate backend failure on proj-02 to verify honest rollback
      return route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ detail: 'Simulated resume failure' }) });
    }
    return route.fulfill({ status: 200, contentType: 'application/json', body: '{}' });
  });
  await page.route('**/api/v1/catalogs/agents*', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ agents: [] }) });
  });
  await page.route('**/api/v1/events*', async (route) => {
    await route.fulfill({ status: 200, contentType: 'text/event-stream', body: ': connected\n\n' });
  });

  await page.goto('/proyectos');

  // 1. AG Grid renders 10 rows on page 1 without Autorizar participación button
  await expect(page.getByText('Autorizar participación')).toHaveCount(0);
  const grid = page.getByTestId('proyectos-grid');
  await expect(grid).toBeVisible();
  const rows = grid.locator('.ag-center-cols-container .ag-row');
  await expect(rows).toHaveCount(10);

  // 2. Uncheck Activo on proj-01 -> pauses + disables participation without opening detail modal
  const proj1Checkbox = rows.nth(0).getByTestId('project-active-checkbox');
  await expect(proj1Checkbox).toBeChecked();
  await proj1Checkbox.click();
  await expect(page.getByRole('status')).toContainText('Proyecto proj-01 pausado');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  expect(apiCalls).toEqual(['pause:proj-01', 'participation:proj-01:false']);

  // 3. Backend rejection on proj-02 retains confirmed unchecked state and displays error
  const proj2Checkbox = rows.nth(1).getByTestId('project-active-checkbox');
  await expect(proj2Checkbox).not.toBeChecked();
  await proj2Checkbox.click();
  await expect(page.getByRole('status')).toContainText('Error:');
  await expect(proj2Checkbox).not.toBeChecked();

  // 4. Filter by Proyecto and click row -> opens detail modal
  const floatingInputs = grid.locator('.ag-floating-filter-input input');
  await floatingInputs.nth(0).fill('Proyecto 12');
  await expect(rows).toHaveCount(1);
  await rows.first().click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await expect(page.getByRole('dialog')).toContainText('Gestión: Proyecto 12');
});
