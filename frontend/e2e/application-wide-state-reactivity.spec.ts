import { execFileSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, test, type Page } from '@playwright/test';
import { setupAuthSession, waitForAppMounted } from './helpers';

const repositoryRoot = resolve(process.cwd(), '..');
const fixturePath = 'tests/application_wide_reactivity_fixture.py';
const python = process.env['PYTHON'] || (existsSync(resolve(repositoryRoot, '.venv/bin/python'))
  ? resolve(repositoryRoot, '.venv/bin/python')
  : 'python3');

function writeFixture(command: string, projectId: string): string {
  return execFileSync(python, [fixturePath, command, projectId], {
    cwd: repositoryRoot,
    encoding: 'utf8',
    env: {
      ...process.env,
      PYTHONPATH: [resolve(repositoryRoot, 'src'), process.env['PYTHONPATH']].filter(Boolean).join(':'),
    },
  }).trim();
}

async function waitForEvents(page: Page): Promise<void> {
  await expect.poll(async () => page.evaluate(() => (window as any).__minimeEventStreamOpen === true)).toBeTruthy();
}

test('committed provider, MCP, notice, and operator preference changes reach their views without reload', async ({ browser }) => {
  test.skip(!process.env['MINIME_DATABASE_URL'], 'Requires the disposable PostgreSQL E2E database');
  const projectId = `reactivity-${randomUUID()}`;
  const identity = JSON.parse(writeFixture('create', projectId)) as { token: string };
  const context = await browser.newContext();
  try {
    await setupAuthSession(context, identity.token, projectId);
    const page = await context.newPage();
    await page.addInitScript(() => {
      const original = window.EventSource;
      (window as any).EventSource = class extends original {
        constructor(url: string | URL, init?: EventSourceInit) {
          super(url, init);
          this.addEventListener('open', () => { (window as any).__minimeEventStreamOpen = true; });
        }
      };
    });
    await page.goto('/administracion/modelos-proveedores');
    await waitForAppMounted(page);
    await waitForEvents(page);
    await page.getByTestId('admin-tab-settings').click();

    const watchdogThresholdInput = page.getByLabel('Umbral de inactividad (minutos)');
    await expect(watchdogThresholdInput).toBeVisible();
    await watchdogThresholdInput.fill('42');

    const catalogResponses: unknown[] = [];
    page.on('response', async response => {
      if (response.request().method() !== 'GET' || new URL(response.url()).pathname !== '/api/v1/admin/providers/catalog') return;
      if (response.ok()) catalogResponses.push(await response.json());
    });
    writeFixture('provider', projectId);
    await page.getByTestId('admin-tab-models').click();
    await expect(page.getByText(`e2e-${projectId} / realtime-model`)).toBeVisible();
    await expect.poll(() => catalogResponses.some((value: any) =>
      value?.models?.some((model: any) => model.provider_id === `e2e-${projectId}` && model.canonical_model_id === 'realtime-model')
    )).toBeTruthy();
    await page.getByTestId('admin-tab-settings').click();
    await expect(watchdogThresholdInput).toHaveValue('42');

    await page.goto('/conexiones-mcp');
    await waitForAppMounted(page);
    writeFixture('mcp', projectId);
    await expect(page.getByText('Realtime MCP')).toBeVisible();

    await page.goto('/dashboard');
    await waitForAppMounted(page);
    writeFixture('notice', projectId);
    await expect(page.getByTestId('notices-unread-badge')).toBeVisible();
    await page.getByTestId('notices-bell-button').click();
    await expect(page.getByTestId('notices-inbox-panel')).toContainText('Reactividad E2E');

    const preferenceResponses: Array<{ external_delivery_enabled: boolean }> = [];
    page.on('response', async response => {
      if (response.request().method() !== 'GET' || new URL(response.url()).pathname !== '/api/v1/notifications/preferences' || !response.ok()) return;
      preferenceResponses.push(await response.json());
    });
    await page.goto('/administracion/modelos-proveedores');
    await waitForAppMounted(page);
    await waitForEvents(page);
    await page.getByTestId('admin-tab-settings').click();
    await expect.poll(() => preferenceResponses.length).toBeGreaterThan(0);
    await expect(page.getByTestId('admin-external-delivery-toggle')).toBeChecked();
    writeFixture('preferences', projectId);
    await expect.poll(() => preferenceResponses.some(value => value.external_delivery_enabled === false)).toBeTruthy();
    await expect(page.getByTestId('admin-external-delivery-toggle')).not.toBeChecked();
  } finally {
    await context.close();
  }
});
