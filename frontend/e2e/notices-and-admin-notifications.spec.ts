import { test, expect } from '@playwright/test';

test.describe('Operational notices bell inbox & Admin notifications preferences (#704)', () => {
  test('bell opens inbox without requesting browser notification permission and admin persists external delivery preference', async ({ page }) => {
    let notices = [
      {
        id: 'notice-1',
        notice_type: 'promotion_publish_failed',
        project_id: 'multiplo',
        issue_number: 152,
        run_id: 'run-152',
        title: 'Publicación fallida en GitHub Pages — multiplo',
        message: 'La promoción de Issue #152 en multiplo terminó sin publicar en GitHub Pages (estado: failure).',
        status: 'failure',
        failure_url: 'https://github.com/Pilopia/multiplo/actions/runs/12345',
        candidate_version: 'abc1234',
        published_version: null,
        read_at: null,
        is_read: false,
        created_at: '2026-12-15T18:00:00Z'
      }
    ];
    let preferences = {
      operator_id: 'e2e@example.com',
      external_delivery_enabled: true,
      human_required: true,
      terminal_outcomes: true,
      stage_transitions: true
    };

    await page.addInitScript(() => {
      (window as any).__notificationPermissionCalls = 0;
      if ('Notification' in window) {
        (window as any).Notification.requestPermission = async () => {
          (window as any).__notificationPermissionCalls += 1;
          return 'denied';
        };
      }
    });

    await page.route('**/api/**', async route => {
      const url = new URL(route.request().url());
      const path = url.pathname;
      const method = route.request().method();

      if (path === '/api/v1/auth/me') {
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ authenticated: true, user: { email: 'e2e@example.com', name: 'E2E' } }) });
      }
      if (path === '/api/v1/notices' && method === 'GET') {
        const unread_count = notices.filter(n => !n.is_read).length;
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ items: notices, unread_count }) });
      }
      if (path.match(/^\/api\/v1\/notices\/[^/]+\/read$/) && method === 'POST') {
        const id = path.split('/')[4];
        notices = notices.map(n => (n.id === id ? { ...n, is_read: true, read_at: '2026-12-15T18:05:00Z' } : n));
        const item = notices.find(n => n.id === id);
        const unread_count = notices.filter(n => !n.is_read).length;
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ item, unread_count }) });
      }
      if (path === '/api/v1/notifications/preferences' && method === 'GET') {
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(preferences) });
      }
      if (path === '/api/v1/notifications/preferences' && method === 'PUT') {
        const body = route.request().postDataJSON();
        preferences = { ...preferences, ...body };
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(preferences) });
      }
      if (path === '/api/v1/admin/providers/catalog') {
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ providers: [], harnesses: [], models: [] }) });
      }
      if (path === '/api/v1/admin/watchdog/settings') {
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ provider_id: null, harness_id: null, canonical_model_id: null, inactivity_threshold_minutes: 3, mode: 'diagnostic_only' }) });
      }
      if (path === '/api/v1/catalogs/agents') {
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ agents: [] }) });
      }
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify([]) });
    });

    await page.goto('/dashboard');
    await expect(page.getByTestId('notices-bell-button')).toBeVisible();
    await expect(page.getByTestId('notices-unread-badge')).toHaveText('1');

    // Opening bell opens inbox without requesting browser notification permission
    await page.getByTestId('notices-bell-button').click();
    await expect(page.getByTestId('notices-inbox-panel')).toBeVisible();
    await expect(page.getByText('Publicación fallida en GitHub Pages — multiplo')).toBeVisible();
    const permCalls = await page.evaluate(() => (window as any).__notificationPermissionCalls);
    expect(permCalls).toBe(0);

    // Mark as read
    await page.getByTestId('notice-mark-read').click();
    await expect(page.getByTestId('notices-unread-badge')).toHaveCount(0);
    await expect(page.getByText('Leído')).toBeVisible();

    // Navigate to Administración -> Watchdog & Notificaciones and disable external delivery
    await page.goto('/administracion/modelos-proveedores');
    await page.getByTestId('admin-tab-settings').click();
    await expect(page.getByTestId('admin-notifications-section')).toBeVisible();
    const toggle = page.getByTestId('admin-external-delivery-toggle');
    await expect(toggle).toBeChecked();
    await toggle.click();
    await expect(toggle).not.toBeChecked();

    // Re-open bell: inbox history is preserved
    await page.getByTestId('notices-bell-button').click();
    await expect(page.getByText('Publicación fallida en GitHub Pages — multiplo')).toBeVisible();
  });

  test('bell shows clear empty state when there are no notices', async ({ page }) => {
    await page.route('**/api/**', async route => {
      const path = new URL(route.request().url()).pathname;
      if (path === '/api/v1/auth/me') {
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ authenticated: true, user: { email: 'e2e@example.com', name: 'E2E' } }) });
      }
      if (path === '/api/v1/notices') {
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ items: [], unread_count: 0 }) });
      }
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify([]) });
    });

    await page.goto('/dashboard');
    await page.getByTestId('notices-bell-button').click();
    await expect(page.getByTestId('notices-empty-state')).toBeVisible();
  });
});
