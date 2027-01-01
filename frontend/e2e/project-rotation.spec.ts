import { test, expect } from '@playwright/test';
import { resetProjectState, setupAuthSession, waitForAppMounted, TEST_PROJECT_ID } from './helpers';

test.describe('Project participation without global rotation control', () => {
  test.beforeEach(async ({ context, request }) => {
    await setupAuthSession(context);
    await resetProjectState(request, TEST_PROJECT_ID);
  });

  test.afterEach(async ({ request }) => {
    await resetProjectState(request, TEST_PROJECT_ID);
  });

  test('renders without obsolete selector or request and keeps individual controls', async ({ page }) => {
    const retiredRequests: string[] = [];
    page.on('request', request => {
      if (request.url().includes('/api/v1/system/rotation')) retiredRequests.push(request.url());
    });
    await page.goto('/proyectos');
    await waitForAppMounted(page);

    await expect(page.getByRole('checkbox', { name: 'Rotación automática' })).toHaveCount(0);
    await expect(page.getByRole('button', { name: /Nuevo Proyecto/ })).toBeVisible();
    const row = page.getByTestId('proyectos-grid').locator('.ag-center-cols-container .ag-row').first();
    await expect(row).toBeVisible({ timeout: 15000 });
    const rowCount = await page.getByTestId('proyectos-grid').locator('.ag-center-cols-container .ag-row').count();
    expect(rowCount).toBeGreaterThan(0);
    await expect(page.getByTestId('project-active-checkbox')).toHaveCount(rowCount);
    expect(retiredRequests).toEqual([]);

    await row.click();
    await expect(page.getByRole('dialog')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.getByRole('dialog')).toBeHidden();
  });
});
