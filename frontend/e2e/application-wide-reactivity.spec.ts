import { execFileSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { resolve } from 'node:path';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import { setupAuthSession, waitForAppMounted } from './helpers';

const repositoryRoot = resolve(process.cwd(), '..');
const fixtureScript = 'tests/realtime_run_e2e_fixture.py';

function fixture(command: string, projectId: string, runId: string): string {
  return execFileSync(process.env['PYTHON'] || 'python3', [fixtureScript, command, projectId, runId], {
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

test('separate PostgreSQL writers update reservation and Mejora Continua views over SSE', async ({ browser }) => {
  test.skip(!process.env['MINIME_DATABASE_URL'], 'Requires the disposable PostgreSQL browser E2E database');
  const projectId = `issue731-reactive-${randomUUID()}`;
  const runId = randomUUID();
  const setup = JSON.parse(fixture('create', projectId, runId)) as { token: string };
  const context = await browser.newContext();
  let page: Page | null = null;
  try {
    await Promise.all([setupAuthSession(context, setup.token), selectProject(context, projectId)]);
    page = await context.newPage();
    let eventStreamConnected = false;
    page.on('response', (response) => {
      if (new URL(response.url()).pathname === '/api/v1/events' && response.ok()) eventStreamConnected = true;
    });

    await page.goto(`/trabajo-actual?run=${encodeURIComponent(runId)}`);
    await waitForAppMounted(page);
    await expect.poll(() => eventStreamConnected).toBe(true);
    fixture('budget-create', projectId, runId);
    await expect(page.getByTestId('run-budget-reservations')).toBeVisible();
    await expect(page.getByTestId('run-budget-reservations')).toContainText('1.25');
    fixture('budget-consume', projectId, runId);
    await expect(page.getByTestId('run-budget-reservations')).toContainText('0.42');
    await expect(page.getByTestId('run-budget-reservations')).toContainText('170 entrada');

    await page.goto('/mejora-continua');
    await waitForAppMounted(page);
    fixture('diagnosis-create', projectId, runId);
    await expect(page.getByText('Diagnosis delivered by the independent writer process')).toBeVisible();
  } finally {
    if (page) await page.close();
    await context.close();
    fixture('cleanup', projectId, runId);
  }
});
