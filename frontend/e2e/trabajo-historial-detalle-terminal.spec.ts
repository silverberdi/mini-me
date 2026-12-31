import { expect, test } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { resolve } from 'node:path';
import { setupAuthSession } from './helpers';

test.use({ screenshot: 'off', trace: 'off', video: 'off' });
const fixture = resolve(process.cwd(), '../tests/terminal_run_history_detail_e2e_fixture.py');

test.beforeAll(() => {
  execFileSync(process.env['PYTHON'] || 'python3', [fixture, 'create'], { stdio: 'inherit' });
});

test.afterAll(() => {
  execFileSync(process.env['PYTHON'] || 'python3', [fixture, 'cleanup'], { stdio: 'inherit' });
});

test('Trabajo opens a terminal Run detail with scoped evidence and omits an unreliable bar', async ({ context, page }) => {
  await setupAuthSession(context);
  await page.addInitScript(() => localStorage.setItem('minime_selected_project_id', 'req837-terminal-detail-project'));

  await page.goto('/trabajo');
  const historyRow = page.getByTestId('trabajo-runs-grid')
    .locator('.ag-center-cols-container .ag-row')
    .filter({ hasText: 'req-837-fixture' });
  await expect(historyRow).toHaveCount(1);
  const detailResponse = page.waitForResponse(response => response.url().includes('/history-detail'));
  await historyRow.click();
  expect((await detailResponse).status()).toBe(200);
  await expect(page.getByTestId('terminal-run-history-detail')).toBeVisible();
  await expect(page.getByTestId('terminal-summary')).toContainText('sin dato');
  await expect(page.getByTestId('terminal-stage-table')).toContainText('IMPLEMENTING');
  await expect(page.getByTestId('terminal-interventions')).toContainText('watchdog');
  await expect(page.getByTestId('terminal-usage')).toContainText('3.25');
  await expect(page.getByTestId('terminal-time-bar-omitted')).toBeVisible();
  await page.screenshot({ path: join(tmpdir(), `req-837-terminal-history-${process.pid}.png`), fullPage: true });
});
