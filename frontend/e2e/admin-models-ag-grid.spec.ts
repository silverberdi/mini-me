import { expect, test } from '@playwright/test';
import { setupAuthSession } from './helpers';

test('Administración renders 2 tabs, AG Grid models paginated at 10 with filters and toggle, no Harnesses, and uniform Watchdog controls', async ({
  context,
  page,
}) => {
  const models = Array.from({ length: 12 }, (_, idx) => {
    const n = idx + 1;
    const provider = n % 2 === 0 ? 'codex' : 'deepseek';
    return {
      id: `model-${n}`,
      provider_id: provider,
      harness_id: provider,
      canonical_model_id: `${provider}-model-${n}`,
      origin: 'discovered',
      capabilities: {},
      discovery_status: n % 3 === 0 ? 'unavailable' : 'available',
      is_enabled: n % 2 === 1,
      version: 1,
      diagnostic: null,
    };
  });

  await setupAuthSession(context);
  await page.route('**/api/v1/auth/me*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ authenticated: true, email: 'op@mini-me.local', name: 'Operator' }),
    });
  });
  await page.route('**/api/v1/admin/providers/catalog*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ providers: [], harnesses: [{ id: 'codex', providers: ['codex'] }], models }),
    });
  });
  await page.route('**/api/v1/admin/providers/models/*/enabled*', async (route) => {
    const body = route.request().postDataJSON() as { is_enabled: boolean; version: number };
    const updated = { ...models[0], is_enabled: body.is_enabled, version: body.version + 1 };
    models[0] = updated;
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(updated) });
  });
  await page.route('**/api/v1/admin/watchdog/settings*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        provider_id: 'deepseek',
        harness_id: 'deepseek',
        canonical_model_id: 'deepseek-model-1',
        inactivity_threshold_minutes: 15,
        mode: 'diagnostic_only',
      }),
    });
  });
  await page.route('**/api/v1/catalogs/agents*', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ agents: [] }) });
  });
  await page.route('**/api/v1/push/preferences*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        external_delivery_enabled: true,
        categories: { human_required: true, terminal_outcomes: true, stage_transitions: false },
      }),
    });
  });
  await page.route('**/api/v1/events*', async (route) => {
    await route.fulfill({ status: 200, contentType: 'text/event-stream', body: ': connected\n\n' });
  });
  await page.route('**/api/v1/*', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: '[]' });
  });

  await page.goto('/administracion/modelos-proveedores');

  // 1. 2 tabs, no Harnesses instalados section
  await expect(page.getByTestId('admin-tab-models')).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByTestId('admin-tab-settings')).toHaveAttribute('aria-selected', 'false');
  await expect(page.getByText('Harnesses instalados')).toHaveCount(0);

  // 2. AG Grid shows 10 rows on page 1 with filters and toggle
  const grid = page.getByTestId('admin-models-grid');
  await expect(grid).toBeVisible();
  const rows = grid.locator('.ag-center-cols-container .ag-row');
  await expect(rows).toHaveCount(10);

  const firstCheckbox = rows.first().locator('input[type="checkbox"]');
  await expect(firstCheckbox).toBeChecked();
  await firstCheckbox.click();
  await expect(firstCheckbox).not.toBeChecked();
  await expect(page.getByRole('status')).toContainText('estado guardado en el servidor');

  // Filter by Proveedor / Modelo
  const floatingInputs = grid.locator('.ag-floating-filter-input input');
  await floatingInputs.nth(0).fill('codex-model-12');
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText('codex-model-12');

  // 3. Switch to Watchdog & Notificaciones tab and verify uniform control heights
  await page.getByTestId('admin-tab-settings').click();
  await expect(page.getByTestId('admin-settings-tab-panel')).toBeVisible();
  await expect(page.getByTestId('admin-notifications-section')).toBeVisible();

  const h1 = (await page.getByTestId('watchdog-model-select').boundingBox())?.height;
  const h2 = (await page.getByTestId('watchdog-threshold-input').boundingBox())?.height;
  const h3 = (await page.getByTestId('watchdog-mode-select').boundingBox())?.height;
  expect(h1).toBeTruthy();
  expect(h1).toBe(h2);
  expect(h2).toBe(h3);
});
