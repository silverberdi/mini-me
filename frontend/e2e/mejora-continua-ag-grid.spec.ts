import { expect, test } from '@playwright/test';
import { E2E_SESSION_TOKEN, setupAuthSession, waitForAppMounted } from './helpers';

const ITEMS = [
  {
    id: 'sug-1',
    project_id: 'mini-me',
    run_id: 'run-001',
    change_name: 'chg-1',
    stage: 'IMPLEMENTING',
    candidate_sha: 'abc123',
    status: 'DIAGNOSED',
    root_cause: 'TIMEOUT_APPLY',
    affected_component: 'agent_runner',
    summary: 'Timeout repetido en Apply (caso 1)',
    evidence: { attempt: 1 },
    improvement_suggestion: 'Aumentar timeout o dividir tareas.',
    suggestion_status: 'pending',
    created_at: '2026-12-26T10:00:00Z',
  },
  {
    id: 'sug-2',
    project_id: 'mini-me',
    run_id: 'run-002',
    change_name: 'chg-2',
    stage: 'IMPLEMENTING',
    candidate_sha: 'def456',
    status: 'DIAGNOSED',
    root_cause: 'TIMEOUT_APPLY',
    affected_component: 'agent_runner',
    summary: 'Timeout repetido en Apply (caso 2)',
    evidence: { attempt: 2 },
    improvement_suggestion: 'Aumentar timeout o dividir tareas.',
    suggestion_status: 'pending',
    created_at: '2026-12-26T12:00:00Z',
  },
  {
    id: 'sug-3',
    project_id: 'mini-me',
    run_id: 'run-003',
    change_name: 'chg-3',
    stage: 'VERIFYING',
    candidate_sha: 'ghi789',
    status: 'DIAGNOSED',
    root_cause: 'FLAKY_E2E',
    affected_component: 'playwright',
    summary: 'Fallo intermitente resuelto antes',
    evidence: { spec: 'dashboard.spec.ts' },
    improvement_suggestion: 'Esperar respuesta SSE.',
    suggestion_status: 'converted',
    created_at: '2026-12-25T15:00:00Z',
  },
];

test('Mejora Continua consolidates repeated patterns into AG Grid, separates Pendientes/Gestionadas, and handles group actions in modal', async ({ context, page }) => {
  await setupAuthSession(context, E2E_SESSION_TOKEN);

  let currentItems = ITEMS.map((item) => ({ ...item }));

  await page.route('**/api/v1/**', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: '[]' });
  });

  await page.route('**/api/v1/auth/me*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ authenticated: true, email: 'op@mini-me.local', name: 'Operator' }),
    });
  });

  await page.route('**/api/v1/projects*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([{ project_id: 'mini-me', display_name: 'Mini Me', repository: 'silverberdi/mini-me' }]),
    });
  });

  await page.route(/\/api\/v1\/admin\/watchdog\/diagnoses\/[^/]+\/suggestion$/, async (route) => {
    const id = route.request().url().split('/').slice(-2, -1)[0];
    const body = route.request().postDataJSON() as { status: 'converted' | 'discarded' };
    currentItems = currentItems.map((item) =>
      item.id === id ? { ...item, suggestion_status: body.status } : item,
    );
    const updated = currentItems.find((item) => item.id === id);
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(updated),
    });
  });

  await page.route(/\/api\/v1\/admin\/watchdog\/diagnoses(\?.*)?$/, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ items: currentItems, recurrences: {} }),
    });
  });

  await page.goto('/mejora-continua');
  await waitForAppMounted(page);

  await expect(page.getByTestId('mejora-tab-pending')).toContainText('Pendientes');
  await expect(page.getByTestId('mejora-tab-pending')).toContainText('1');
  await expect(page.getByTestId('mejora-tab-handled')).toContainText('Gestionadas');
  await expect(page.getByTestId('mejora-tab-handled')).toContainText('1');

  const grid = page.getByTestId('mejora-continua-grid');
  await expect(grid).toBeVisible();
  await expect(grid.locator('.ag-center-cols-container .ag-row')).toHaveCount(1);
  await expect(grid).toContainText('TIMEOUT_APPLY');
  await expect(grid).toContainText('2 casos');

  // Switch to Gestionadas tab -> shows previously converted item
  await page.getByTestId('mejora-tab-handled').click();
  await expect(grid.locator('.ag-center-cols-container .ag-row')).toHaveCount(1);
  await expect(grid).toContainText('FLAKY_E2E');
  await expect(grid).toContainText('Copiada como borrador');

  // Back to Pendientes, open detail modal, verify 2 occurrences, discard group
  await page.getByTestId('mejora-tab-pending').click();
  await grid.getByRole('gridcell', { name: 'TIMEOUT_APPLY' }).click();

  const dialog = page.getByRole('dialog');
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText('Ocurrencias registradas (2)');
  await expect(dialog).toContainText('run-001');
  await expect(dialog).toContainText('run-002');

  await dialog.getByRole('button', { name: 'Descartar' }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByTestId('mejora-tab-pending')).toContainText('0');
  await expect(page.getByTestId('mejora-tab-handled')).toContainText('2');
});
