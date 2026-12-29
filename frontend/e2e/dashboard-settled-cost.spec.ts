import { execFileSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import { setupAuthSession, waitForAppMounted } from './helpers';

const repositoryRoot = resolve(process.cwd(), '..');
const fixtureScript = 'tests/realtime_run_e2e_fixture.py';
const python = process.env['PYTHON'] || (existsSync(resolve(repositoryRoot, '.venv/bin/python'))
  ? resolve(repositoryRoot, '.venv/bin/python')
  : 'python3');

function fixture(command: string, projectId: string, runId: string): string {
  return execFileSync(python, [fixtureScript, command, projectId, runId], {
    cwd: repositoryRoot,
    encoding: 'utf8',
    env: {
      ...process.env,
      PYTHONPATH: [resolve(repositoryRoot, 'src'), process.env['PYTHONPATH']].filter(Boolean).join(':'),
    },
  }).trim();
}

async function selectProject(context: BrowserContext, projectId: string): Promise<void> {
  await context.addInitScript((id) => localStorage.setItem('minime_selected_project_id', id), projectId);
}

test('Dashboard Costos renders Chart.js stacked bars, reconciles ledger, and preserves selection on live refresh', async ({ browser }) => {
  test.skip(!process.env['MINIME_DATABASE_URL'], 'Requires the disposable PostgreSQL browser E2E database');
  const projectId = `issue750-cost-${randomUUID()}`;
  const runId = randomUUID();
  const setup = JSON.parse(fixture('create', projectId, runId)) as { token: string };
  const context = await browser.newContext();
  let page: Page | null = null;
  try {
    await Promise.all([setupAuthSession(context, setup.token), selectProject(context, projectId)]);
    page = await context.newPage();
    await page.goto('/dashboard');
    await waitForAppMounted(page);
    await page.getByRole('tab', { name: 'Telemetría y cuota' }).click();

    await expect(page.getByTestId('settled-cost-chart-panel')).toBeVisible();

    // Create reservation and settled ledger charge from separate writer process
    fixture('budget-create', projectId, runId);
    fixture('ledger-create', projectId, runId);
    await expect(page.getByLabel('Filtrar costo por proyecto').locator(`option[value="${projectId}"]`)).toHaveCount(1);
    await page.getByLabel('Filtrar costo por proyecto').selectOption(projectId);
    await expect(page.getByTestId('settled-cost-total')).toContainText('0.42');
    await expect(page.getByTestId('settled-cost-chart-panel').locator('app-stacked-bar-chart canvas')).toBeVisible();

    // Select the active period bucket and verify toggle + live refresh preserve selection
    const todayBucket = new Date().toISOString().slice(0, 10);
    const bucketButton = page.getByTestId('settled-cost-chart-panel').getByRole('button', { name: todayBucket });
    await bucketButton.click();
    await expect(bucketButton).toHaveAttribute('aria-pressed', 'true');

    await page.getByRole('button', { name: 'Por proveedor / modelo' }).click();
    await expect(bucketButton).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByTestId('settled-cost-total')).toContainText('0.42');

    // Unmigrated Time dimension stays intact
    await expect(page.getByTestId('temporal-measure-definitions')).toBeVisible();

    // Reload and verify settledCost hydrates immediately on initial load (RefreshService.read())
    await page.reload();
    await waitForAppMounted(page);
    await page.getByRole('tab', { name: 'Telemetría y cuota' }).click();
    await page.getByLabel('Filtrar costo por proyecto').selectOption(projectId);
    await expect(page.getByTestId('settled-cost-total')).toContainText('0.42');
  } finally {
    if (page) await page.close();
    await context.close();
    fixture('cleanup', projectId, runId);
  }
});
