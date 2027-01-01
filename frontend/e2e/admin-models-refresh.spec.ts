import { expect, Page, test } from '@playwright/test';
import { setupAuthSession } from './helpers';

const initialModel = {
  id: 'refresh-model',
  provider_id: 'deepseek',
  harness_id: 'deepseek',
  canonical_model_id: 'deepseek-chat',
  origin: 'discovered',
  capabilities: {},
  discovery_status: 'available',
  is_enabled: true,
  version: 1,
  diagnostic: null,
};

async function mockAdministration(page: Page, refreshHandler: (route: any) => Promise<void>) {
  await page.route('**/api/v1/auth/me*', async (route: any) => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({ authenticated: true, email: 'op@mini-me.local', name: 'Operator' }),
  }));
  await page.route('**/api/v1/admin/providers/catalog*', async (route: any) => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({ providers: [], harnesses: [], models: [initialModel] }),
  }));
  await page.route('**/api/v1/admin/providers/refresh', refreshHandler);
  await page.route('**/api/v1/admin/watchdog/settings*', async (route: any) => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({ provider_id: null, harness_id: null, canonical_model_id: null, inactivity_threshold_minutes: 15, mode: 'diagnostic_only' }),
  }));
  await page.route('**/api/v1/catalogs/agents*', async (route: any) => route.fulfill({
    status: 200, contentType: 'application/json', body: JSON.stringify({ agents: [] }),
  }));
  await page.route('**/api/v1/push/preferences*', async (route: any) => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({ external_delivery_enabled: false, categories: { human_required: true, terminal_outcomes: true, stage_transitions: false } }),
  }));
  await page.route('**/api/v1/events*', async (route: any) => route.fulfill({
    status: 200, contentType: 'text/event-stream', body: ': connected\n\n',
  }));
}

test.describe('administrative provider catalog refresh', () => {
  test.beforeEach(async ({ context }) => setupAuthSession(context));

  test('shows the real successful catalog result and preserves the grid', async ({ page }) => {
    let refreshCount = 0;
    await mockAdministration(page, async (route) => {
      refreshCount += 1;
      await route.fulfill({
        status: 200, contentType: 'application/json',
        body: JSON.stringify({
          results: [{ harness_id: 'deepseek', status: 'available', code: 'ok', summary: 'observed' }],
          catalog: { providers: [], harnesses: [], models: [{ ...initialModel, canonical_model_id: 'deepseek-refreshed' }] },
        }),
      });
    });
    await page.goto('/administracion/modelos-proveedores');
    const refresh = page.getByTestId('refresh-provider-catalog');
    await expect(refresh).toBeEnabled();
    await refresh.click();
    await expect(page.getByRole('status')).toContainText('Catálogo actualizado: 1 proveedor(es) verificado(s).');
    await expect(refresh).toBeEnabled();
    await expect(page.getByTestId('admin-models-grid')).toContainText('deepseek-refreshed');
    expect(refreshCount).toBe(1);
    await expect(page.getByTestId('admin-models-grid').locator('.ag-row')).toHaveCount(1);
  });

  test('shows partial availability without exposing raw server text', async ({ page }) => {
    await mockAdministration(page, async (route) => route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify({ results: [{ harness_id: 'ollama', status: 'unavailable', code: 'missing', summary: 'secret-token-must-not-render' }] }),
    }));
    await page.goto('/administracion/modelos-proveedores');
    await page.getByTestId('refresh-provider-catalog').click();
    await expect(page.getByRole('status')).toContainText('disponibilidad parcial: ollama');
    await expect(page.getByText('secret-token-must-not-render')).toHaveCount(0);
  });

  test('shows a safe HTTP error and re-enables the action for retry', async ({ page }) => {
    let refreshCount = 0;
    await mockAdministration(page, async (route) => {
      refreshCount += 1;
      await route.fulfill({
        status: 503, contentType: 'application/json',
        body: JSON.stringify({ detail: 'provider-secret-must-not-render' }),
      });
    });
    await page.goto('/administracion/modelos-proveedores');
    const refresh = page.getByTestId('refresh-provider-catalog');
    await refresh.click();
    await expect(page.getByRole('alert')).toContainText('HTTP 503');
    await expect(page.getByText('provider-secret-must-not-render')).toHaveCount(0);
    await expect(refresh).toBeEnabled();
    expect(refreshCount).toBe(1);
  });

  test('counts one POST on double click and keeps progress disabled while pending', async ({ page }) => {
    let refreshCount = 0;
    let release!: () => void;
    const pending = new Promise<void>((resolve) => { release = resolve; });
    await mockAdministration(page, async (route) => {
      refreshCount += 1;
      await pending;
      await route.fulfill({
        status: 200, contentType: 'application/json',
        body: JSON.stringify({ results: [], catalog: { providers: [], harnesses: [], models: [initialModel] } }),
      });
    });
    await page.goto('/administracion/modelos-proveedores');
    const refresh = page.getByTestId('refresh-provider-catalog');
    await refresh.click();
    await expect(refresh).toBeDisabled();
    await refresh.click({ force: true });
    expect(refreshCount).toBe(1);
    release();
    await expect(refresh).toBeEnabled();
    await expect(page.getByTestId('admin-models-grid')).toContainText('deepseek-chat');
  });
});
