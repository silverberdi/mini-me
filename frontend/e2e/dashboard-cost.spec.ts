import { expect, test } from '@playwright/test';
import { setupAuthSession, waitForAppMounted, E2E_SESSION_TOKEN } from './helpers';

test.use({
  serviceWorkers: 'block',
  extraHTTPHeaders: {
    Authorization: "Bearer " + (process.env['MINIME_E2E_AUTH_TOKEN'] || E2E_SESSION_TOKEN),
  },
});

type Project = { project_id: string; name: string; status: string };

async function selectRealProject(page: import('@playwright/test').Page, projectId?: string) {
  const response = await page.request.get('/api/v1/projects');
  expect(response.ok()).toBe(true);
  const projects = (await response.json()) as Project[];
  const project = projects.find(candidate => candidate.project_id === projectId) ?? projects[0];
  expect(project, 'the isolated PostgreSQL fixture must contain a project').toBeTruthy();
  await page.addInitScript((id: string) => localStorage.setItem('minime_selected_project_id', id), project!.project_id);
  return project!;
}

test('renders the committed ledger projection and preserves provider/model attribution', async ({ context, page }) => {
  await setupAuthSession(context, process.env['MINIME_E2E_AUTH_TOKEN'] || E2E_SESSION_TOKEN);
  await page.route('**/requests', route => route.fulfill({ status: 200, contentType: 'application/json', body: '[]' }));
  await page.route('**/api/v1/providers/quotas', route => route.fulfill({ status: 200, contentType: 'application/json', body: '{"providers":[]}' }));
  const project = await selectRealProject(page, process.env['MINIME_E2E_PROJECT_ID'] || 'e2e-project');
  const response = page.waitForResponse(response => response.url().includes('/api/v1/dashboard/overview'));
  await page.goto('/dashboard');
  await waitForAppMounted(page);
  await page.getByRole('tab', { name: 'Telemetría y cuota' }).click();
  const dashboardResponse = await response;
  expect(dashboardResponse.status()).toBe(200);
  const payload = (await dashboardResponse.json()) as { cost: { status: string; providers: Array<{ provider: string; models: Array<{ model: string }> }> } };
  expect(payload.cost.status).toBe('available');
  const expectedAmount = process.env['MINIME_E2E_EXPECTED_AMOUNT_USD'];
  if (expectedAmount) {
    expect(payload.cost.providers.map(provider => provider.provider)).toContain('openrouter');
  } else {
    expect(payload.cost.providers.map(provider => provider.provider)).toEqual(expect.arrayContaining(['deepseek_direct', 'openrouter']));
  }
  expect(project.project_id).toBeTruthy();
  const costPanel = page.getByTestId('settled-cost-chart-panel');
  await expect(costPanel).toBeVisible();
  await expect(costPanel.locator('app-stacked-bar-chart canvas')).toBeVisible();
  if (expectedAmount) {
    await expect(page.getByTestId('settled-cost-total')).toContainText(expectedAmount);
  }
});

test('renders an explicit no-data state without synthetic attribution', async ({ context, page }) => {
  await setupAuthSession(context, process.env['MINIME_E2E_AUTH_TOKEN'] || E2E_SESSION_TOKEN);
  const emptyProjectId = 'dashboard-cost-empty-' + Date.now();
  await page.addInitScript((projectId: string) => localStorage.setItem('minime_selected_project_id', projectId), emptyProjectId);
  await page.goto('/dashboard');
  await waitForAppMounted(page);
  await page.getByRole('tab', { name: 'Telemetría y cuota' }).click();
  await expect(page.getByText('Sin datos de costo liquidado', { exact: true })).toBeVisible();
  await expect(page.getByText('No existe un importe verificable en el ledger.', { exact: true })).toBeVisible();
  await expect(page.getByText('CLI', { exact: true })).toHaveCount(0);
});
