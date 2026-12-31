import { expect, test } from '@playwright/test';
import { setupAuthSession, waitForAppMounted } from './helpers';

test.use({ serviceWorkers: 'block' });

const labels = ['Dashboard', 'Backlog', 'Trabajo', 'Trabajo Actual',
  'Mejora Continua', 'Proyectos', 'Administración', 'Conexiones MCP'];

test.beforeEach(async ({ context }) => {
  await setupAuthSession(context);
});

test('desktop rail collapses and expands, preserves accessible routes and preference', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto('/dashboard');
  await waitForAppMounted(page);
  const sidebar = page.getByTestId('desktop-navigation-sidebar');
  const toggle = page.getByTestId('desktop-navigation-toggle');
  const nav = sidebar.getByRole('navigation');
  await expect(toggle).toHaveAttribute('aria-expanded', 'true');
  const expanded = (await sidebar.boundingBox())!.width;
  const main = page.locator('main:has(router-outlet)');
  const expandedMain = (await main.boundingBox())!.width;

  await toggle.focus();
  await page.keyboard.press('Enter');
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  await expect(toggle).toHaveAccessibleName('Expandir menú lateral');
  expect((await sidebar.boundingBox())!.width).toBeLessThan(expanded / 2);
  expect((await main.boundingBox())!.width).toBeGreaterThan(expandedMain);
  await expect(nav.getByRole('link')).toHaveCount(labels.length);
  for (const label of labels) {
    await expect(nav.getByRole('link', { name: label, exact: true })).toBeVisible();
  }
  const dashboard = nav.getByRole('link', { name: 'Dashboard', exact: true });
  await expect(dashboard).toHaveClass(/bg-sky-500\/10/);
  await page.keyboard.press('Tab');
  await expect(dashboard).toBeFocused();
  await expect(dashboard.locator('span')).toHaveCSS('opacity', '1');
  const projects = nav.getByRole('link', { name: 'Proyectos', exact: true });
  await projects.hover();
  await expect(projects.locator('span')).toHaveCSS('opacity', '1');
  await projects.click();
  await expect(page).toHaveURL(/\/proyectos$/);
  await expect(projects).toHaveClass(/bg-sky-500\/10/);
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');

  await page.reload();
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  await toggle.click();
  await expect(toggle).toHaveAccessibleName('Colapsar menú lateral');
  await expect(toggle).toHaveAttribute('aria-expanded', 'true');
  expect((await sidebar.boundingBox())!.width).toBeCloseTo(expanded, 0);
  await expect(page.getByTestId('desktop-navigation-version')).toBeVisible();
  expect(await page.locator('body').evaluate(el => el.scrollWidth)).toBeLessThanOrEqual(1280);
});

test('long content scrolls independently of the sidebar and the low viewport keeps its controls', async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 768 });
  await page.goto('/dashboard');
  await waitForAppMounted(page);
  const sidebar = page.getByTestId('desktop-navigation-sidebar');
  const toggle = page.getByTestId('desktop-navigation-toggle');
  const version = page.getByTestId('desktop-navigation-version');
  await expect(version).toBeVisible();

  // Force long main content without relying on how many runs exist in the test DB.
  await page.locator('main:has(router-outlet)').evaluate(main => {
    const spacer = document.createElement('div');
    spacer.style.height = '1800px';
    spacer.setAttribute('aria-hidden', 'true');
    main.appendChild(spacer);
  });
  const before = (await sidebar.boundingBox())!;
  const footerBefore = (await version.boundingBox())!;
  expect(before.height).toBeLessThanOrEqual(768 - 64 + 1);
  expect(footerBefore.y + footerBefore.height).toBeLessThanOrEqual(768);
  await page.evaluate(() => window.scrollTo(0, 700));
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(500);
  const after = (await sidebar.boundingBox())!;
  const footerAfter = (await version.boundingBox())!;
  expect(Math.abs(after.height - before.height)).toBeLessThanOrEqual(1);
  expect(after.y).toBeCloseTo(64, 0);
  expect(footerAfter.y + footerAfter.height).toBeLessThanOrEqual(768);
  await expect(toggle).toBeInViewport();
  await toggle.click();
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  await expect(toggle).toBeInViewport();
  await toggle.click();
  await expect(version).toBeInViewport();

  await page.setViewportSize({ width: 1024, height: 360 });
  const links = page.getByTestId('desktop-navigation-content');
  expect(await links.evaluate(el => el.scrollHeight)).toBeGreaterThan(await links.evaluate(el => el.clientHeight));
  await links.evaluate(el => { el.scrollTop = el.scrollHeight; });
  await expect(links.getByRole('link', { name: 'Conexiones MCP' })).toBeInViewport();
  await expect(toggle).toBeInViewport();
  await expect(version).toBeInViewport();
});

test('mobile drawer retains its full labels after desktop collapse', async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 768 });
  await page.goto('/dashboard');
  await waitForAppMounted(page);
  await page.getByTestId('desktop-navigation-toggle').click();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByTestId('desktop-navigation-sidebar')).toBeHidden();
  const mobile = page.getByTestId('mobile-navigation-toggle');
  await mobile.click();
  const drawer = page.getByTestId('mobile-navigation-layer');
  for (const label of labels) {
    const link = drawer.getByRole('link', { name: label, exact: true });
    await expect(link).toBeVisible();
    await expect(link.locator('span')).toHaveCSS('opacity', '1');
  }
  expect(await page.locator('body').evaluate(el => el.scrollWidth)).toBeLessThanOrEqual(390);
  await page.keyboard.press('Escape');
  await expect(drawer).toHaveCount(0);
  await page.setViewportSize({ width: 1024, height: 768 });
  await expect(page.getByTestId('desktop-navigation-toggle')).toHaveAttribute('aria-expanded', 'false');
});
