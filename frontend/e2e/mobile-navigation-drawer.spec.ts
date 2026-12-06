import { expect, test } from '@playwright/test';
import { setupAuthSession, waitForAppMounted } from './helpers';

test.use({ serviceWorkers: 'block' });

const destinations = [
  { label: 'Dashboard', href: '/dashboard' },
  { label: 'Backlog', href: '/backlog' },
  { label: 'Trabajo', href: '/trabajo' },
  { label: 'Trabajo Actual', href: '/trabajo-actual' },
  { label: 'Mejora Continua', href: '/mejora-continua' },
  { label: 'Proyectos', href: '/proyectos' },
  { label: 'Administración', href: '/administracion/modelos-proveedores' },
  { label: 'Conexiones MCP', href: '/conexiones-mcp' },
] as const;

test.beforeEach(async ({ context }) => {
  await setupAuthSession(context);
});

async function openMobileDrawer(page: import('@playwright/test').Page) {
  const toggle = page.getByTestId('mobile-navigation-toggle');
  await expect(toggle).toBeVisible();
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  await expect(toggle).toHaveAttribute('aria-label', 'Abrir menú de navegación');
  await toggle.click();
  await expect(toggle).toHaveAttribute('aria-expanded', 'true');
  return page.getByRole('navigation', { name: 'Navegación principal' });
}

test('mobile drawer exposes the existing eight destinations and navigates with the same routes', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/dashboard');
  await waitForAppMounted(page);

  const navigation = await openMobileDrawer(page);
  await expect(navigation.getByRole('link')).toHaveCount(destinations.length);
  for (const destination of destinations) {
    await expect(navigation.getByRole('link', { name: destination.label, exact: true })).toHaveAttribute('href', destination.href);
  }

  await navigation.getByRole('link', { name: 'Administración', exact: true }).click();
  await expect(page).toHaveURL(/\/administracion\/modelos-proveedores$/);
  await expect(page.getByTestId('mobile-navigation-toggle')).toHaveAttribute('aria-expanded', 'false');
  await expect(page.getByTestId('mobile-navigation-layer')).toHaveCount(0);
});

test('Escape closes the mobile drawer and updates the trigger state', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/dashboard');
  await waitForAppMounted(page);
  await openMobileDrawer(page);

  await page.keyboard.press('Escape');

  await expect(page.getByTestId('mobile-navigation-toggle')).toHaveAttribute('aria-expanded', 'false');
  await expect(page.getByTestId('mobile-navigation-layer')).toHaveCount(0);
});

test('activating the backdrop closes the mobile drawer', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/dashboard');
  await waitForAppMounted(page);
  await openMobileDrawer(page);

  await page.getByTestId('mobile-navigation-backdrop').click({ position: { x: 380, y: 700 } });

  await expect(page.getByTestId('mobile-navigation-toggle')).toHaveAttribute('aria-expanded', 'false');
  await expect(page.getByTestId('mobile-navigation-layer')).toHaveCount(0);
});

test('desktop keeps the sidebar and hides the mobile control', async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 768 });
  await page.goto('/dashboard');
  await waitForAppMounted(page);

  await expect(page.getByTestId('mobile-navigation-toggle')).toBeHidden();
  await expect(page.getByRole('navigation', { name: 'Navegación principal' })).toBeVisible();
});

for (const width of [360, 390]) {
  test(`mobile shell has no horizontal overflow at ${width}px with drawer closed or open`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    await page.goto('/dashboard');
    await waitForAppMounted(page);

    expect(await page.locator('body').evaluate(element => element.scrollWidth)).toBeLessThanOrEqual(width);
    await openMobileDrawer(page);
    expect(await page.locator('body').evaluate(element => element.scrollWidth)).toBeLessThanOrEqual(width);
  });
}
