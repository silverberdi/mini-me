import { test, expect } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { resolve } from 'node:path';
import {
  E2E_SESSION_TOKEN,
  HUMAN_GATE_PROJECT_ID,
  setupAuthSession,
  waitForAppMounted,
} from './helpers';

test.use({ serviceWorkers: 'block' });

const fixture = resolve(process.cwd(), '../tests/human_gate_ui_fixture.py');

function prepareFixture(action: 'create' | 'create-recovery' | 'cleanup'): void {
  execFileSync(process.env['PYTHON'] || 'python3', [fixture, action], {
    cwd: resolve(process.cwd(), '..'),
    env: { ...process.env, MINIME_TEST_DATABASE_URL: process.env['MINIME_TEST_DATABASE_URL'] },
    stdio: 'inherit',
  });
}

for (const [name, viewport] of Object.entries({
  desktop: { width: 1440, height: 900 },
  mobile: { width: 390, height: 844 },
})) {
  test(`${name} presents one compact Run summary and keeps the Human Gate available`, async ({ context, page }) => {
    prepareFixture('create');
    try {
      await page.setViewportSize(viewport);
      await setupAuthSession(context, E2E_SESSION_TOKEN, HUMAN_GATE_PROJECT_ID);
      const runsLoaded = page.waitForResponse(response =>
        response.url().includes(`/api/v1/orchestration/runs?project_id=${HUMAN_GATE_PROJECT_ID}`) &&
        response.status() === 200);
      await page.goto(`/trabajo-actual?run=${encodeURIComponent('e2e-human-gate-run')}`);
      await runsLoaded;
      await waitForAppMounted(page);

      const summary = page.getByTestId('run-summary-pipeline');
      await expect(summary).toBeVisible();
      await expect(summary.getByTestId('selected-run-id')).toHaveText('e2e-human-gate-run');
      await expect(summary.getByTestId('current-run-stage')).toHaveText('PROPOSING');
      await expect(summary.getByTestId('assigned-complexity-summary')).toContainText('Complejidad');
      await expect(page.getByText('e2e-human-gate-run', { exact: true })).toHaveCount(1);
      await expect(page.getByText('Etapa actual', { exact: true })).toHaveCount(1);
      await expect(page.getByText('Etapa actual observada:', { exact: false })).toHaveCount(0);
      await expect(page.getByRole('heading', { name: 'Identidad & Control de Versiones' })).toHaveCount(0);

      await expect(page.getByTestId('human-gate-summary')).toBeVisible();
      await expect(page.getByText('Choose CONTINUE_CANDIDATE or preserve the candidate.')).toBeVisible();
      await expect(page.locator('textarea#clarificationInput')).toBeVisible();
      await expect(page.getByRole('button', { name: /Enviar respuesta y continuar/i })).toBeVisible();
      expect(await page.locator('body').evaluate(element => element.scrollWidth)).toBeLessThanOrEqual(viewport.width);
    } finally {
      prepareFixture('cleanup');
    }
  });
}

test('mobile summary keeps the existing native-stage recovery action available', async ({ context, page }) => {
  prepareFixture('create-recovery');
  try {
    await page.setViewportSize({ width: 390, height: 844 });
    await setupAuthSession(context, E2E_SESSION_TOKEN, HUMAN_GATE_PROJECT_ID);
    const runsLoaded = page.waitForResponse(response =>
      response.url().includes(`/api/v1/orchestration/runs?project_id=${HUMAN_GATE_PROJECT_ID}`) &&
      response.status() === 200);
    await page.goto(`/trabajo-actual?run=${encodeURIComponent('e2e-summary-layout-recovery-run')}`);
    await runsLoaded;
    await waitForAppMounted(page);

    await expect(page.getByTestId('run-summary-pipeline')).toBeVisible();
    await expect(page.getByTestId('native-stage-recovery')).toBeVisible();
    await expect(page.getByTestId('native-stage-recovery')).toContainText('El proveedor terminó el intento de propuesta con un error recuperable.');
    await expect(page.getByRole('button', { name: 'Autorizar y reanudar este Run' })).toBeVisible();
    expect(await page.locator('body').evaluate(element => element.scrollWidth)).toBeLessThanOrEqual(390);
  } finally {
    prepareFixture('cleanup');
  }
});
