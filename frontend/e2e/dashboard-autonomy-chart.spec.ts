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

test('Dashboard Calidad / Autonomía renders with Chart.js 4 preserving parity and selection on refresh', async ({ context, page }) => {
  test.skip(!process.env['MINIME_TEST_DATABASE_URL'], 'Requires the disposable PostgreSQL browser E2E database');
  runFixture('seed');
  try {
    await setupAuthSession(context, process.env['MINIME_E2E_AUTH_TOKEN'] || E2E_SESSION_TOKEN);
    await page.goto('/dashboard');
    await waitForAppMounted(page);
    await page.getByRole('tab', { name: 'Telemetría y cuota' }).click();

    await expect(page.getByTestId('autonomy-line-chart-panel')).toBeVisible();
    await expect(page.getByTestId('autonomy-line-chart-panel').locator('canvas')).toBeVisible();
    await expect(page.getByTestId('chart-card-time').getByTestId('telemetry-coverage-limitation')).toBeVisible();
    await page.getByTestId('open-autonomy-modal-btn').click();
    await expect(page.getByTestId('autonomy-outcome-summary')).toContainText('Rescates externos:');
    await expect(page.getByTestId('autonomy-outcome-summary')).toContainText('sin rescate interno registrado:');
    await expect(page.getByTestId('autonomy-outcome-summary')).toContainText('autorización de gobernanza: 1');
    await expect(page.getByTestId('autonomy-outcome-summary')).toContainText('Runs incompletos o con evidencia ambigua excluidos:');
    await page.getByRole('dialog', { name: 'Desglose de Calidad / Autonomía' }).getByRole('button', { name: 'Cerrar' }).click();

    // Verify accessible textual table keeps missing periods as "Sin datos" instead of 0%
    await expect(page.getByTestId('autonomy-line-chart-panel').locator('table.sr-only')).toContainText('Sin datos');

    // Select a point via keyboard on the chart canvas and verify detail in modal + no flicker
    const canvas = page.getByTestId('autonomy-line-chart-panel').locator('canvas');
    await canvas.focus();
    await canvas.press('ArrowRight');
    await page.getByTestId('open-autonomy-modal-btn').click();
    await expect(page.getByTestId('autonomy-selected-point-detail')).toBeVisible();
    const selectedLabel = (await page.getByTestId('autonomy-selected-point-detail').textContent()) || '';
    await page.getByRole('dialog', { name: 'Desglose de Calidad / Autonomía' }).getByRole('button', { name: 'Cerrar' }).click();

    // Switch series isolation and restore, keeping parity
    const globalToggle = page.getByTestId('chart-card-autonomy').getByRole('button', { name: /Mostrar u ocultar Global/ });
    if (await globalToggle.count()) {
      await globalToggle.click();
      await page.getByTestId('chart-card-autonomy').getByRole('button', { name: /Restaurar/ }).click();
    }
    await page.getByTestId('open-autonomy-modal-btn').click();
    await expect(page.getByTestId('autonomy-selected-point-detail')).toHaveText(selectedLabel);
  } finally {
    runFixture('cleanup');
  }
});
