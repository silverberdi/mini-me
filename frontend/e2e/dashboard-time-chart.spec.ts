import { execFileSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, test } from '@playwright/test';
import { E2E_SESSION_TOKEN, setupAuthSession, waitForAppMounted } from './helpers';

const repositoryRoot = resolve(process.cwd(), '..');
const fixtureSuffix = `${Date.now()}-${process.pid}`;
const python = process.env['PYTHON'] || (existsSync(resolve(repositoryRoot, '.venv/bin/python'))
  ? resolve(repositoryRoot, '.venv/bin/python')
  : 'python3');

function runFixture(command: 'seed' | 'cleanup'): void {
  execFileSync(python, ['tests/telemetry_dashboard_fixture.py', command, fixtureSuffix], {
    cwd: repositoryRoot,
    encoding: 'utf8',
    env: {
      ...process.env,
      PYTHONPATH: [resolve(repositoryRoot, 'src'), process.env['PYTHONPATH']].filter(Boolean).join(':'),
    },
  });
}

test('Dashboard Tiempos de Entrega renders with Chart.js 4 preserving parity and selection on refresh', async ({ context, page }) => {
  test.skip(!process.env['MINIME_DATABASE_URL'], 'Requires the disposable PostgreSQL browser E2E database');
  runFixture('seed');
  try {
    await setupAuthSession(context, process.env['MINIME_E2E_AUTH_TOKEN'] || E2E_SESSION_TOKEN);
    await page.goto('/dashboard');
    await waitForAppMounted(page);

    await page.getByRole('button', { name: '2. Tiempos de Entrega' }).click();
    await expect(page.getByTestId('time-line-chart-panel')).toBeVisible();
    await expect(page.locator('app-line-chart canvas')).toBeVisible();
    await expect(page.getByTestId('temporal-measure-definitions')).toContainText('trabajo efectivo');
    await expect(page.getByTestId('telemetry-coverage-limitation')).toContainText('ayudas externas no registradas');

    // Verify accessible textual table keeps missing periods as "Sin datos" and measured values in min
    await expect(page.locator('app-line-chart table.sr-only')).toContainText('Sin datos');
    await expect(page.locator('app-line-chart table.sr-only')).toContainText(' min');

    // Select a point via keyboard on the chart canvas and verify detail + no flicker across series toggle/restore
    const canvas = page.locator('app-line-chart canvas');
    await canvas.focus();
    await canvas.press('ArrowRight');
    await expect(page.getByTestId('time-selected-point-detail')).toBeVisible();
    const selectedLabel = (await page.getByTestId('time-selected-point-detail').textContent()) || '';

    const effectiveWorkToggle = page.getByRole('button', { name: /Mostrar u ocultar Global.*Trabajo efectivo/ });
    if (await effectiveWorkToggle.count()) {
      await effectiveWorkToggle.click();
      await page.getByRole('button', { name: /Restaurar/ }).click();
    }
    await expect(page.getByTestId('time-selected-point-detail')).toHaveText(selectedLabel);
  } finally {
    runFixture('cleanup');
  }
});
