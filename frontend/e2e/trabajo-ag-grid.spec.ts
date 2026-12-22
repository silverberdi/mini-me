import { expect, test } from '@playwright/test';
import { setupAuthSession } from './helpers';

test('Trabajo renders themed multiproject AG Grid sorted newest-first, paginated at 10, without Run ID/Acción, and filterable by Proyecto/Etapa/Estado', async ({
  context,
  page,
}) => {
  const runs = Array.from({ length: 12 }, (_, idx) => {
    const n = idx + 1;
    const project = n % 3 === 0 ? 'proj-gamma' : n % 2 === 0 ? 'proj-beta' : 'proj-alpha';
    const stage = n % 2 === 0 ? 'IMPLEMENTING' : 'VERIFYING';
    const status = n === 12 ? 'RUNNING' : n % 3 === 0 ? 'FAILED' : 'COMPLETED';
    // Intentionally unsorted order in payload; newest is n=12 (Dec 22 12:00)
    const day = String(10 + n).padStart(2, '0');
    return {
      run_id: `run-hist-${n}`,
      project_id: project,
      change_name: `chg-issue-${n}`,
      stage,
      status,
      is_active: n === 12,
      updated_at: `2026-12-${day}T12:00:00Z`,
    };
  });

  await setupAuthSession(context);
  await page.route('**/api/v1/auth/me*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ authenticated: true, email: 'op@mini-me.local', name: 'Operator' }),
    });
  });
  await page.route('**/api/v1/projects*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([
        { project_id: 'proj-alpha', name: 'Alpha', status: 'ACTIVE', local_path: '/tmp/a', github_repo: 'o/a' },
        { project_id: 'proj-beta', name: 'Beta', status: 'ACTIVE', local_path: '/tmp/b', github_repo: 'o/b' },
        { project_id: 'proj-gamma', name: 'Gamma', status: 'ACTIVE', local_path: '/tmp/c', github_repo: 'o/c' },
      ]),
    });
  });
  await page.route('**/api/v1/orchestration/runs*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(runs),
    });
  });
  await page.route('**/api/v1/requests*', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: '[]' });
  });
  await page.route('**/api/v1/providers/quotas*', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: '{"providers":[]}' });
  });
  await page.route('**/api/v1/events*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'text/event-stream',
      body: ': connected\n\n',
    });
  });

  await page.goto('/trabajo');

  // 1. No header project selector
  await expect(page.getByTestId('trabajo-project-selector')).toHaveCount(0);
  await expect(page.getByTestId('trabajo-total-runs')).toContainText('12 ejecuciones registradas');

  const grid = page.getByTestId('trabajo-runs-grid');
  await expect(grid).toBeVisible();

  // 2. Column headers: Proyecto, Cambio OpenSpec, Etapa (Stage), Estado, Última Actualización (no Run ID / Acción)
  await expect(grid.locator('.ag-header-cell-text')).toHaveText([
    'Proyecto',
    'Cambio OpenSpec',
    'Etapa (Stage)',
    'Estado',
    'Última Actualización',
  ]);

  // 3. Sorted newest-first & 10 rows on page 1
  const rows = grid.locator('.ag-center-cols-container .ag-row');
  await expect(rows).toHaveCount(10);
  await expect(rows.first()).toContainText('chg-issue-12');
  await expect(rows.first()).toContainText('proj-gamma');
  await expect(grid.locator('.ag-paging-panel')).toContainText('10');

  // 4. Filter by Proyecto, Etapa, and Estado using floating filters
  const floatingInputs = grid.locator('.ag-floating-filter-input input');
  await floatingInputs.nth(0).fill('proj-beta');
  await expect(rows).toHaveCount(4); // n = 2, 4, 8, 10 (6 & 12 are proj-gamma)

  await floatingInputs.nth(0).fill('');
  await floatingInputs.nth(1).fill('VERIFYING');
  await floatingInputs.nth(2).fill('COMPLETED');
  await expect(rows.first()).toContainText('VERIFYING');
  await expect(rows.first()).toContainText('COMPLETED');

  // Clear filters and click newest row -> navigates to /trabajo-actual
  await floatingInputs.nth(1).fill('');
  await floatingInputs.nth(2).fill('');
  await expect(rows.first()).toContainText('chg-issue-12');
  await rows.first().click();
  await expect(page).toHaveURL(/\/trabajo-actual\?run=run-hist-12&project=proj-gamma/);
});
