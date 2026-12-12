import { test, expect, BrowserContext, Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { resolve } from 'node:path';
import { E2E_SESSION_TOKEN, setupAuthSession, waitForAppMounted } from './helpers';

test.use({ serviceWorkers: 'block' });

const fixture = resolve(process.cwd(), '../tests/live_invocation_progress_ui_fixture.py');
const projectId = 'e2e-live-invocation-project';

function prepareFixture(action: 'create' | 'cleanup'): void {
  execFileSync(process.env['PYTHON'] || 'python3', [fixture, action], {
    cwd: resolve(process.cwd(), '..'),
    env: { ...process.env, MINIME_TEST_DATABASE_URL: process.env['MINIME_TEST_DATABASE_URL'] },
    stdio: 'inherit',
  });
}

async function openRun(context: BrowserContext, page: Page, runId: string): Promise<void> {
  await setupAuthSession(context, E2E_SESSION_TOKEN, projectId);
  const runsResponse = await page.request.get(`/api/v1/orchestration/runs?project_id=${encodeURIComponent(projectId)}`);
  expect(runsResponse.ok()).toBeTruthy();
  const runs = await runsResponse.json() as Array<{ run_id: string }>;
  expect(runs.some(run => run.run_id === runId)).toBeTruthy();
  const watchdogResponse = await page.request.get(
    `/api/v1/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/watchdog`,
  );
  expect(watchdogResponse.status()).toBe(200);
  if (runId === 'e2e-live-invocation-run') {
    const watchdog = await watchdogResponse.json();
    expect(watchdog.active_invocation?.provider_id).toBe('openai');
  }
  const runsLoaded = page.waitForResponse(item =>
    item.url().includes(`/api/v1/orchestration/runs?project_id=${encodeURIComponent(projectId)}`) && item.status() === 200);
  const pageWatchdogLoaded = page.waitForResponse(item =>
    item.url().includes(`/api/v1/projects/${projectId}/runs/${runId}/watchdog`));
  await page.goto(`/trabajo-actual?run=${encodeURIComponent(runId)}`);
  await runsLoaded;
  await expect(page.getByTestId('selected-run-id')).toHaveText(runId);
  const watchdogPageResponse = await pageWatchdogLoaded;
  expect(watchdogPageResponse.status()).toBe(200);
  await waitForAppMounted(page);
}

test('persisted active invocation renders actual identity, elapsed time, and separate recovery history', async ({ context, page }) => {
  prepareFixture('create');
  try {
    await openRun(context, page, 'e2e-live-invocation-run');
    const progress = page.getByTestId('active-invocation-progress');
    await expect(progress).toBeVisible();
    await expect(progress.getByTestId('invocation-role')).toHaveText('execution');
    await expect(progress.getByTestId('invocation-provider')).toHaveText('openai');
    await expect(progress.getByTestId('invocation-model')).toHaveText('gpt-5.6-luna');
    await expect(progress.getByTestId('invocation-elapsed')).toContainText('9');
    await expect(page.getByTestId('worktree-recovery-history')).toContainText('WATCHDOG_WORKTREE_REMEDIATED');
    await expect(page.getByTestId('worktree-recovery-history')).toContainText('Remediado: Sí');
  } finally {
    prepareFixture('cleanup');
  }
});

test('persisted human gate and terminal Run do not display fictitious invocation timers', async ({ context, page }) => {
  prepareFixture('create');
  try {
    await openRun(context, page, 'e2e-live-invocation-gate-run');
    await expect(page.getByTestId('active-invocation-progress')).toHaveCount(0);
    await expect(page.getByTestId('human-gate-summary')).toBeVisible();

    await openRun(context, page, 'e2e-live-invocation-terminal-run');
    await expect(page.getByTestId('active-invocation-progress')).toHaveCount(0);
    await expect(page.getByTestId('invocation-elapsed')).toHaveCount(0);
  } finally {
    prepareFixture('cleanup');
  }
});
