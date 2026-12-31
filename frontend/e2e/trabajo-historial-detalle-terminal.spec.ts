import { expect, test } from '@playwright/test';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { setupAuthSession } from './helpers';

test('Trabajo opens a terminal Run detail with scoped evidence and omits an unreliable bar', async ({ context, page }) => {
  const run = {
    run_id: 'terminal-detail-run', project_id: 'detail-project', change_name: 'req-837-fixture',
    stage: 'COMPLETED', status: 'COMPLETED', is_active: false, updated_at: '2026-12-31T15:00:00Z',
  };
  const detail = {
    project_id: 'detail-project', run_id: run.run_id, change_name: run.change_name, status: 'COMPLETED',
    data_quality: { time: 'parcial' },
    summary: { total_duration_ms: 10000, effective_duration_ms: null, wait_duration_ms: null, unclassified_duration_ms: null, quality: 'parcial' },
    stages: [{ stage: 'IMPLEMENTING', result: 'completed', effective_duration_ms: null, wait_duration_ms: null, retries: 1, event: 'STAGE_INVOCATION_COMPLETED', evidence: [{ reference: 'https://example.invalid/evidence/attempt-1' }] }],
    interventions: [{ category: 'watchdog_recovery', source: 'watchdog', stage: 'IMPLEMENTING' }],
    usage: { quality: 'complete', total_tokens: 200, total_cost_usd: '3.25', by_provider_model: [{ provider: 'provider', model: 'model-a', tokens: 200, cost_usd: '3.25' }] },
    time_bar: null,
  };

  await setupAuthSession(context);
  await page.route('**/api/v1/auth/me*', route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ authenticated: true, email: 'op@mini-me.local', name: 'Operator' }) }));
  await page.route('**/api/v1/projects*', route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify([{ project_id: run.project_id, name: 'Detail Project', status: 'ACTIVE' }]) }));
  await page.route('**/api/v1/orchestration/runs*', route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify([run]) }));
  await page.route(`**/api/v1/projects/${run.project_id}/runs/${run.run_id}/history-detail`, route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(detail) }));
  await page.route('**/api/v1/requests*', route => route.fulfill({ status: 200, contentType: 'application/json', body: '[]' }));
  await page.route('**/api/v1/providers/quotas*', route => route.fulfill({ status: 200, contentType: 'application/json', body: '{"providers":[]}' }));
  await page.route('**/api/v1/events*', route => route.fulfill({ status: 200, contentType: 'text/event-stream', body: ': connected\n\n' }));

  await page.goto('/trabajo');
  const historyRow = page.getByTestId('trabajo-runs-grid')
    .locator('.ag-center-cols-container .ag-row')
    .filter({ hasText: run.change_name });
  await expect(historyRow).toHaveCount(1);
  await historyRow.click();
  await expect(page.getByTestId('terminal-run-history-detail')).toBeVisible();
  await expect(page.getByTestId('terminal-summary')).toContainText('sin dato');
  await expect(page.getByTestId('terminal-stage-table')).toContainText('IMPLEMENTING');
  await expect(page.getByTestId('terminal-interventions')).toContainText('watchdog');
  await expect(page.getByTestId('terminal-usage')).toContainText('3.25');
  await expect(page.getByTestId('terminal-time-bar-omitted')).toBeVisible();
  await page.screenshot({ path: join(tmpdir(), `req-837-terminal-history-${process.pid}.png`), fullPage: true });
});
