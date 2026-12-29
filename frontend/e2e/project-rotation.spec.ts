import { test, expect } from '@playwright/test';
import { resetProjectState, setupAuthSession, waitForAppMounted, TEST_PROJECT_ID, E2E_SESSION_TOKEN } from './helpers';

test.describe('Project rotation controls', () => {
  test.beforeEach(async ({ context, request }) => {
    await setupAuthSession(context);
    await resetProjectState(request, TEST_PROJECT_ID);
    await request.post('/api/v1/system/rotation?enabled=false', {
      headers: { Authorization: `Bearer ${E2E_SESSION_TOKEN}` },
    });
  });

  test.afterEach(async ({ request }) => {
    await request.post('/api/v1/system/rotation?enabled=false', {
      headers: { Authorization: `Bearer ${E2E_SESSION_TOKEN}` },
    });
    await resetProjectState(request, TEST_PROJECT_ID);
  });

  test('switch, authorization, reload, rejected mutation and modal are observable', async ({ page }) => {
    await page.goto('/proyectos');
    await waitForAppMounted(page);

    const rotation = page.getByRole('checkbox', { name: 'Rotación automática' });
    await expect(rotation).toBeVisible();
    const enabledResponse = page.waitForResponse(response =>
      response.url().includes('/api/v1/system/rotation?enabled=true') && response.request().method() === 'POST',
    );
    await rotation.check();
    expect((await enabledResponse).ok()).toBe(true);
    await expect(rotation).toBeChecked();
    await page.reload({ waitUntil: 'networkidle' });
    await waitForAppMounted(page);
    const card = page.getByTestId('proyectos-grid').getByRole('gridcell', { name: 'E2E Test Project', exact: true });
    await expect(card).toBeVisible({ timeout: 15000 });
    await expect(page.getByRole('checkbox', { name: 'Rotación automática' })).toBeChecked();

    await card.click();
    await expect(page.getByRole('dialog')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.getByRole('dialog')).toBeHidden();

    await page.route(/\/api\/v1\/system\/rotation/, async route => {
      if (new URL(route.request().url()).searchParams.get('enabled') === 'false') {
        await route.fulfill({ status: 409, contentType: 'application/json', body: JSON.stringify({ detail: 'rotation rejected' }) });
        return;
      }
      await route.continue();
    });
    const rejectedResponse = page.waitForResponse(response =>
      response.url().includes('/api/v1/system/rotation?enabled=false') && response.request().method() === 'POST',
    );
    const currentRotation = page.getByRole('checkbox', { name: 'Rotación automática' });
    await expect(currentRotation).toBeChecked();
    await currentRotation.uncheck();
    expect((await rejectedResponse).status()).toBe(409);
    await expect(page.getByRole('status')).toContainText('Error');
  });
});
