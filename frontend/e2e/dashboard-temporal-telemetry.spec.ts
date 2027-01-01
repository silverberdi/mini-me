import { expect, test } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { resolve } from 'node:path';
import { setupAuthSession, waitForAppMounted, E2E_SESSION_TOKEN } from './helpers';

const fixtureSuffix = `${Date.now()}-${process.pid}`;
const fixtureScript = resolve(process.cwd(), '../tests/telemetry_dashboard_fixture.py');

function runFixture(action: 'seed' | 'cleanup'): void {
  execFileSync(process.env['PYTHON'] || 'python3', [fixtureScript, action, fixtureSuffix], {
    cwd: resolve(process.cwd(), '..'), env: process.env, stdio: 'pipe',
  });
}

test.use({
  serviceWorkers: 'block',
  extraHTTPHeaders: {
    Authorization: 'Bearer ' + (process.env['MINIME_E2E_AUTH_TOKEN'] || E2E_SESSION_TOKEN),
  },
});

test('renders the real temporal projection and preserves active work', async ({ context, page }) => {
  runFixture('seed');
  try {
  await setupAuthSession(context, process.env['MINIME_E2E_AUTH_TOKEN'] || E2E_SESSION_TOKEN);
  const projectsResponse = await page.request.get('/api/v1/projects');
  expect(projectsResponse.ok()).toBe(true);
  const projects = await projectsResponse.json() as Array<{ project_id: string }>;
  expect(projects.length).toBeGreaterThan(0);
  const selectedProject = projects.find(project => project.project_id === 'e2e-project') || projects[0];
  await page.addInitScript((id: string) => localStorage.setItem('minime_selected_project_id', id), selectedProject.project_id);

  const response = await page.request.get(`/api/v1/dashboard/overview?project_id=${encodeURIComponent(selectedProject.project_id)}&window_days=30`);
  expect(response.status()).toBe(200);
  const payload = await response.json() as { temporal_telemetry: Record<string, { axis: string[]; coverage_limitations?: string[]; series: Array<{ series_id: string; measure_id?: string; project_id?: string | null; points?: Array<{ value: number; source_coverage?: string; autonomy_outcomes?: Record<string, number>; external_rescue_count?: number }> }> }> };
  expect(payload.temporal_telemetry.time.series.length).toBeGreaterThan(0);
  await page.route('**/api/v1/dashboard/overview**', async route => {
    await route.fulfill({ status: response.status(), contentType: 'application/json', body: JSON.stringify(payload) });
  });
  await page.goto('/dashboard');
  await waitForAppMounted(page);
  await page.getByRole('tab', { name: 'Telemetría y cuota' }).click();
  await expect(page.getByTestId('telemetry-panel')).toBeVisible();
  expect(Object.keys(payload.temporal_telemetry)).toEqual(expect.arrayContaining(['autonomy', 'time', 'cost']));
  expect(payload.temporal_telemetry.autonomy.coverage_limitations?.[0]).toContain('ayuda externa no registrada');
  expect(payload.temporal_telemetry.autonomy.series[0].series_id).toBe('global');
  expect(payload.temporal_telemetry.autonomy.axis.length).toBeGreaterThan(0);
  expect(payload.temporal_telemetry.autonomy.series.flatMap(series => series.points || []).every(point => point.autonomy_outcomes !== undefined)).toBe(true);
  const points = payload.temporal_telemetry.autonomy.series.flatMap(series => series.points || []);
  expect(points.some(point => (point.autonomy_outcomes?.['governance_authorization'] || 0) > 0)).toBe(true);
  expect(points.some(point => point.autonomy_outcomes && Object.values(point.autonomy_outcomes).some(value => value > 0))).toBe(true);
  expect(points.some(point => (point.autonomy_outcomes?.['external_rescue'] || 0) > 0)).toBe(true);
  expect(points.some(point => (point.autonomy_outcomes?.['external_rescue'] || 0) >= 3)).toBe(true);

  await expect(page.getByTestId('temporal-telemetry-chart')).toBeVisible();
  await page.getByTestId('open-autonomy-modal-btn').click();
  await expect(page.getByTestId('autonomy-outcome-summary')).toBeVisible();
  await page.getByRole('dialog', { name: 'Desglose de Calidad / Autonomía' }).getByRole('button', { name: 'Cerrar' }).click();
  const timeSeries = payload.temporal_telemetry.time.series.filter(series => series.project_id === selectedProject.project_id);
  expect(payload.temporal_telemetry.time.coverage_limitations?.[0]).toContain('ayudas externas no registradas');
  expect(new Set(timeSeries.map(series => series.measure_id))).toEqual(new Set(['effective_work', 'total_elapsed', 'observed_wait', 'external_rescue_wait']));
  expect(timeSeries.every(series => series.points?.every(point => point.source_coverage === 'internal_run_linked_only'))).toBe(true);
  await expect(page.getByTestId('temporal-measure-definitions')).toContainText(/trabajo efectivo/i);
  await expect(page.getByTestId('chart-card-time').getByTestId('telemetry-coverage-limitation')).toContainText('internas vinculadas al Run');
  const effectiveWorkToggle = page.getByRole('button', { name: /Mostrar u ocultar Global.*Trabajo efectivo/ });
  const elapsedToggle = page.getByRole('button', { name: /Mostrar u ocultar Global.*Tiempo total transcurrido/ });
  await expect(effectiveWorkToggle).toBeVisible({ timeout: 20000 });
  await expect(effectiveWorkToggle).toHaveAttribute('aria-pressed', 'true');
  await effectiveWorkToggle.click();
  await expect(effectiveWorkToggle).toHaveAttribute('aria-pressed', 'false');
  await effectiveWorkToggle.click();
  await expect(effectiveWorkToggle).toHaveAttribute('aria-pressed', 'true');

  await effectiveWorkToggle.locator('..').hover();
  await expect(elapsedToggle.locator('..')).toHaveClass(/opacity-40/);
  await page.mouse.move(0, 0);
  await expect(elapsedToggle.locator('..')).not.toHaveClass(/opacity-40/);
  await expect(effectiveWorkToggle).toHaveAttribute('aria-pressed', 'true');

  await expect(page.getByTestId('settled-cost-chart-panel')).toBeVisible();
  await page.getByRole('tab', { name: 'Trabajo activo' }).click();
  await expect(page.getByTestId('active-project-cards')).toBeVisible();
  } finally {
    runFixture('cleanup');
  }
});

test('renders the no-data UI state for a projection with no eligible stage evidence', async ({ context, page }) => {
  runFixture('seed');
  try {
    await setupAuthSession(context, process.env['MINIME_E2E_AUTH_TOKEN'] || E2E_SESSION_TOKEN);
    const projectsResponse = await page.request.get('/api/v1/projects');
    expect(projectsResponse.ok()).toBe(true);
    const projects = await projectsResponse.json() as Array<{ project_id: string }>;
    const emptyProject = projects.find(project => project.project_id.startsWith('telemetry-empty-'));
    expect(emptyProject).toBeDefined();
    await page.addInitScript((id: string) => localStorage.setItem('minime_selected_project_id', id), emptyProject!.project_id);
    // The shared test database contains unrelated project observations; isolate this UI state at the API boundary.
    await page.route('**/api/v1/dashboard/overview', async route => {
      const response = await route.fetch();
      const payload = await response.json();
      payload.temporal_telemetry.autonomy = {
        ...payload.temporal_telemetry.autonomy,
        no_data: true,
        series: payload.temporal_telemetry.autonomy.series.map((series: Record<string, unknown>) => ({ ...series, points: [], no_data: true })),
      };
      await route.fulfill({ response, json: payload });
    });
    await page.goto('/dashboard');
    await waitForAppMounted(page);
    await page.getByRole('tab', { name: 'Telemetría y cuota' }).click();
    await expect(page.getByTestId('chart-card-autonomy').getByText('Sin datos verificables para esta dimensión', { exact: true })).toBeVisible();
  } finally {
    runFixture('cleanup');
  }
});
