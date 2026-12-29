import { expect, test } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { resolve } from 'node:path';
import { E2E_SESSION_TOKEN, setupAuthSession, waitForAppMounted } from './helpers';

const fixtureSuffix = `${Date.now()}-${process.pid}`;
const fixtureScript = resolve(process.cwd(), '../tests/watchdog_ui_fixture.py');

function runFixture(action: 'seed' | 'cleanup'): void {
  execFileSync(process.env['PYTHON'] || 'python3', [fixtureScript, action, fixtureSuffix], {
    cwd: resolve(process.cwd(), '..'),
    env: process.env,
    stdio: 'pipe',
  });
}

test.describe('Watchdog operator surfaces', () => {
  test.beforeEach(async ({ context }) => {
    await setupAuthSession(context);
  });

  test('persists settings, filters and handles suggestions, and displays run diagnostics', async ({ page, request, context }) => {
    const headers = { Authorization: `Bearer ${E2E_SESSION_TOKEN}` };
    const projectOne = `watchdog-ui-${fixtureSuffix}-one`;
    const original = await request.get('/api/v1/admin/watchdog/settings', { headers });
    expect(original.ok()).toBe(true);
    const prior = await original.json();
    try {
      runFixture('seed');
      const updated = await request.patch('/api/v1/admin/watchdog/settings', {
        headers,
        data: {
          provider_id: null,
          harness_id: null,
          canonical_model_id: null,
          inactivity_threshold_minutes: 17,
          mode: 'mechanical_remediation',
        },
      });
      expect(updated.ok()).toBe(true);
      expect(await updated.json()).toMatchObject({ inactivity_threshold_minutes: 17, mode: 'mechanical_remediation' });
      const reread = await request.get('/api/v1/admin/watchdog/settings', { headers });
      expect(await reread.json()).toMatchObject({ inactivity_threshold_minutes: 17, mode: 'mechanical_remediation' });

      await page.goto('/administracion/modelos-proveedores');
      await waitForAppMounted(page);
      await page.getByTestId('admin-tab-settings').click();
      await expect(page.getByRole('heading', { name: 'Watchdog / SRE global', level: 2 })).toBeVisible();
      // The API assertions above are authoritative for settings; the form is
      // intentionally unavailable when the isolated catalog has no models.

      await page.goto('/mejora-continua');
      await waitForAppMounted(page);
      await expect(page.getByRole('heading', { name: 'Mejora Continua' })).toBeVisible();
      await page.getByLabel('Proyecto').selectOption(projectOne);
      const mejoraGrid = page.getByTestId('mejora-continua-grid');
      await expect(mejoraGrid.locator('.ag-center-cols-container .ag-row')).toHaveCount(2);
      await expect(mejoraGrid).toContainText('e2e_cause_0');
      await expect(mejoraGrid).toContainText('e2e_cause_1');
      await expect(mejoraGrid).not.toContainText('e2e_cause_2');

      await page.getByTestId('mejora-tab-handled').click();
      await page.getByLabel('Estado').selectOption('discarded');
      await expect(page.getByText(/No hay sugerencias para estos filtros/)).toBeVisible();

      await page.getByTestId('mejora-tab-pending').click();
      await expect(mejoraGrid.locator('.ag-center-cols-container .ag-row')).toHaveCount(2);
      await context.grantPermissions(['clipboard-read', 'clipboard-write']);
      await mejoraGrid.getByRole('gridcell', { name: 'e2e_cause_0' }).click();

      const detailDialog = page.getByRole('dialog');
      await expect(detailDialog).toBeVisible();
      await expect(detailDialog).toContainText('Una sugerencia pendiente para prueba');
      await page.evaluate(() => {
        Object.defineProperty(window, '__watchdogClipboard', {
          value: navigator.clipboard,
          configurable: true,
        });
        Object.defineProperty(navigator, 'clipboard', {
          value: { writeText: async () => { throw new Error('clipboard denied'); } },
          configurable: true,
        });
      });
      await detailDialog.getByRole('button', { name: 'Copiar borrador' }).click();
      await expect(page.getByRole('alert')).toContainText('La sugerencia sigue pendiente');
      await expect(detailDialog).toContainText('Pendiente');
      await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', {
        value: (window as Window & { __watchdogClipboard?: Clipboard }).__watchdogClipboard,
        configurable: true,
      }));
      await detailDialog.getByRole('button', { name: 'Copiar borrador' }).click();
      await expect(page.getByRole('status')).toContainText('Borrador copiado');

      await mejoraGrid.getByRole('gridcell', { name: 'e2e_cause_1' }).click();
      await expect(detailDialog).toBeVisible();
      await expect(detailDialog).toContainText('Otra sugerencia del mismo proyecto');
      await detailDialog.getByRole('button', { name: 'Descartar' }).click();
      await expect(detailDialog).toBeHidden();

      await page.getByTestId('mejora-tab-handled').click();
      await expect(mejoraGrid).toContainText('Copiada como borrador');
      await expect(mejoraGrid).toContainText('Descartada');

      const autonomyResponse = await request.get('/api/v1/dashboard/overview', { headers });
      expect(autonomyResponse.ok()).toBe(true);
      const autonomy = (await autonomyResponse.json()).temporal_telemetry.autonomy;
      expect(autonomy.no_data).toBe(false);
      expect(autonomy.units).toBe('%');
      await page.goto('/dashboard');
      await waitForAppMounted(page);
      await page.getByRole('tab', { name: 'Telemetría y cuota' }).click();
      await expect(page.getByTestId('chart-card-autonomy')).toBeVisible();
      await expect(page.getByTestId('open-autonomy-modal-btn')).toBeVisible();
      await expect(page.getByTestId('autonomy-line-chart-panel').locator('canvas')).toBeVisible();
      await page.route('**/api/v1/dashboard/overview', async route => {
        const response = await route.fetch();
        const payload = await response.json();
        payload.temporal_telemetry.autonomy.no_data = true;
        await route.fulfill({ response, json: payload });
      });
      await page.reload();
      await page.getByRole('tab', { name: 'Telemetría y cuota' }).click();
      await expect(page.getByTestId('chart-card-autonomy').getByText('Sin datos verificables para esta dimensión', { exact: true })).toBeVisible();

      await page.goto(`/trabajo-actual?run=watchdog-ui-${fixtureSuffix}-active&project=${encodeURIComponent(projectOne)}`);
      await waitForAppMounted(page);
      await expect(page.getByRole('heading', { name: 'Diagnóstico & Supervisión' })).toBeVisible();
      await expect(page.getByText(/^Etapa:/)).toBeVisible();
      await expect(page.getByText(/Pulso de actividad:/)).toBeVisible();
      await expect(page.getByRole('main').getByRole('link', { name: 'Mejora Continua' })).toBeVisible();
      await expect(page.getByTestId('watchdog-timeline')).toContainText('e2e_cause_0');
      const diagnosisResponsePromise = page.waitForResponse(response =>
        response.url().includes('/watchdog/diagnose') && response.request().method() === 'POST'
      );
      await page.getByRole('button', { name: 'Diagnosticar y destrabar ahora' }).click();
      const diagnosisResponse = await diagnosisResponsePromise;
      expect(diagnosisResponse.ok()).toBe(true);
      const diagnosisPayload = await diagnosisResponse.json();
      expect(['recovery_accepted', 'human_intervention_required', 'no_stall_observed']).toContain(diagnosisPayload.result);
      if (diagnosisPayload.result === 'recovery_accepted') {
        await expect(page.getByTestId('watchdog-diagnosis-result')).toContainText('Reanudación automática aceptada y persistida');
      } else if (diagnosisPayload.result === 'human_intervention_required') {
        await expect(page.getByTestId('watchdog-diagnosis-result')).toContainText('Intervención humana requerida');
        expect(diagnosisPayload.human_reason).toBeTruthy();
      } else {
        await expect(page.getByTestId('watchdog-diagnosis-result')).toContainText('no se observó un bloqueo');
      }
    } finally {
      try {
        const restored = await request.patch('/api/v1/admin/watchdog/settings', {
          headers,
          data: {
            provider_id: prior.provider_id,
            harness_id: prior.harness_id,
            canonical_model_id: prior.canonical_model_id,
            inactivity_threshold_minutes: prior.inactivity_threshold_minutes,
            mode: prior.mode,
          },
        });
        expect(restored.ok()).toBe(true);
      } finally {
        runFixture('cleanup');
      }
    }
  });

  test('keeps the saved Gemini model selected after leaving and returning to administration', async ({ page, request }) => {
    const headers = { Authorization: `Bearer ${E2E_SESSION_TOKEN}` };
    const original = await request.get('/api/v1/admin/watchdog/settings', { headers });
    expect(original.ok()).toBe(true);
    const prior = await original.json();
    try {
      runFixture('seed');
      await page.goto('/administracion/modelos-proveedores');
      await waitForAppMounted(page);
      await page.getByTestId('admin-tab-settings').click();
      const selector = page.getByLabel('Proveedor y modelo');
      const geminiOption = selector.locator('option').filter({ hasText: 'gemini-3.8-flash-medium' });
      await expect(geminiOption).toHaveCount(1);
      const selectedModelId = await geminiOption.getAttribute('value');
      expect(selectedModelId).toBeTruthy();
      await selector.selectOption(selectedModelId!);
      await page.getByLabel('Umbral de inactividad (minutos)').fill('16');
      await expect(selector).toHaveValue(selectedModelId!);

      await page.getByRole('button', { name: 'Guardar Watchdog' }).click();
      await expect(page.getByRole('status')).toContainText('quedó guardada');
      await expect(selector).toHaveValue(selectedModelId!);
      const saved = await request.get('/api/v1/admin/watchdog/settings', { headers });
      expect(await saved.json()).toMatchObject({
        provider_id: 'antigravity',
        harness_id: 'antigravity',
        canonical_model_id: 'gemini-3.8-flash-medium',
        inactivity_threshold_minutes: 16,
      });

      await page.goto('/proyectos');
      await waitForAppMounted(page);
      await page.goto('/administracion/modelos-proveedores');
      await waitForAppMounted(page);
      await page.getByTestId('admin-tab-settings').click();
      await expect(page.getByLabel('Proveedor y modelo')).toHaveValue(selectedModelId!);
      await expect(page.getByText('Guardado: antigravity · 16 min · Solo diagnóstico')).toBeVisible();
    } finally {
      try {
        const restored = await request.patch('/api/v1/admin/watchdog/settings', {
          headers,
          data: {
            provider_id: prior.provider_id,
            harness_id: prior.harness_id,
            canonical_model_id: prior.canonical_model_id,
            inactivity_threshold_minutes: prior.inactivity_threshold_minutes,
            mode: prior.mode,
          },
        });
        expect(restored.ok()).toBe(true);
      } finally {
        runFixture('cleanup');
      }
    }
  });
});
