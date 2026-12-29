import { execFileSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import { setupAuthSession, waitForAppMounted } from './helpers';

const repositoryRoot = resolve(process.cwd(), '..');
const fixtureScript = 'tests/realtime_run_e2e_fixture.py';
const python = process.env['PYTHON'] || (existsSync(resolve(repositoryRoot, '.venv/bin/python'))
  ? resolve(repositoryRoot, '.venv/bin/python')
  : 'python3');

function fixture(command: string, projectId: string, runId: string): string {
  return execFileSync(python, [fixtureScript, command, projectId, runId], {
    cwd: repositoryRoot,
    encoding: 'utf8',
    env: {
      ...process.env,
      PYTHONPATH: [resolve(repositoryRoot, 'src'), process.env['PYTHONPATH']].filter(Boolean).join(':'),
    },
  }).trim();
}

async function selectProject(context: BrowserContext, projectId: string): Promise<void> {
  await context.addInitScript((id) => localStorage.setItem('minime_selected_project_id', id), projectId);
}

test('separate PostgreSQL writers update reservation and Mejora Continua views over SSE', async ({ browser }) => {
  test.skip(!process.env['MINIME_DATABASE_URL'], 'Requires the disposable PostgreSQL browser E2E database');
  const projectId = `issue731-reactive-${randomUUID()}`;
  const runId = randomUUID();
  const setup = JSON.parse(fixture('create', projectId, runId)) as { token: string };
  const context = await browser.newContext();
  let page: Page | null = null;
  try {
    await Promise.all([setupAuthSession(context, setup.token), selectProject(context, projectId)]);
    page = await context.newPage();
    let eventStreamConnected = false;
    const budgetUsageStatuses: number[] = [];
    const diagnosisResponseStatuses: number[] = [];
    page.on('response', (response) => {
      if (new URL(response.url()).pathname === '/api/v1/events' && response.ok()) eventStreamConnected = true;
      if (new URL(response.url()).pathname === '/budget/usage') budgetUsageStatuses.push(response.status());
      if (new URL(response.url()).pathname === '/api/v1/admin/watchdog/diagnoses') diagnosisResponseStatuses.push(response.status());
    });

    await page.goto(`/trabajo-actual?run=${encodeURIComponent(runId)}`);
    await waitForAppMounted(page);
    await expect.poll(() => eventStreamConnected).toBe(true);
    await expect.poll(() => budgetUsageStatuses.length).toBeGreaterThan(0);
    await page.evaluate(() => {
      document.documentElement.dataset.budgetProjectionEvents = '[]';
      const observer = new EventSource('/api/v1/events');
      observer.addEventListener('projection.changed', (event) => {
        const entries = JSON.parse(document.documentElement.dataset.budgetProjectionEvents || '[]');
        entries.push(JSON.parse((event as MessageEvent).data));
        document.documentElement.dataset.budgetProjectionEvents = JSON.stringify(entries);
      });
      observer.onopen = () => { document.documentElement.dataset.budgetObserverConnected = 'true'; };
    });
    await expect.poll(() => page!.evaluate(() => document.documentElement.dataset.budgetObserverConnected)).toBe('true');
    const readsBeforeReservation = budgetUsageStatuses.length;
    const reservationId = fixture('budget-create', projectId, runId);
    await expect.poll(() => page!.evaluate(() => document.documentElement.dataset.budgetProjectionEvents || '[]'))
      .toContain(reservationId);
    const reservationEvent = await page.evaluate((id) => {
      const events = JSON.parse(document.documentElement.dataset.budgetProjectionEvents || '[]');
      return events.find((item: { reservation_id?: string }) => item.reservation_id === id);
    }, reservationId);
    expect(reservationEvent).toEqual({
      project_id: projectId,
      projection: 'budget',
      run_id: runId,
      reservation_id: reservationId,
    });
    await expect.poll(() => budgetUsageStatuses.length).toBeGreaterThan(readsBeforeReservation);
    expect(budgetUsageStatuses.at(-1)).toBe(200);
    await expect(page.getByTestId('run-budget-reservations')).toBeVisible();
    await expect(page.getByTestId('run-budget-reservations')).toContainText('1.25');
    fixture('budget-consume', projectId, runId);
    await expect(page.getByTestId('run-budget-reservations')).toContainText('0.42');
    await expect(page.getByTestId('run-budget-reservations')).toContainText('170 entrada');

    await page.goto('/mejora-continua');
    await waitForAppMounted(page);
    await expect.poll(() => diagnosisResponseStatuses.length).toBeGreaterThan(0);
    const diagnosesBeforeWriter = diagnosisResponseStatuses.length;
    await page.evaluate(() => {
      document.documentElement.dataset.projectionEvents = '[]';
      const observer = new EventSource('/api/v1/events');
      observer.addEventListener('projection.changed', (event) => {
        const entries = JSON.parse(document.documentElement.dataset.projectionEvents || '[]');
        entries.push(JSON.parse((event as MessageEvent).data));
        document.documentElement.dataset.projectionEvents = JSON.stringify(entries);
      });
    });
    fixture('diagnosis-create', projectId, runId);
    await expect.poll(() => page!.evaluate(() => document.documentElement.dataset.projectionEvents || '[]'))
      .toContain('"projection":"improvement"');
    const observedProjection = await page.evaluate(() => JSON.parse(document.documentElement.dataset.projectionEvents || '[]'));
    expect(observedProjection).toContainEqual({ project_id: projectId, projection: 'improvement' });
    expect(await page.evaluate(() => localStorage.getItem('minime_selected_project_id'))).toBe(projectId);
    const diagnosisSnapshot = await page.request.get(`/api/v1/admin/watchdog/diagnoses?project_id=${encodeURIComponent(projectId)}`);
    expect(diagnosisSnapshot.ok()).toBe(true);
    expect(JSON.stringify(await diagnosisSnapshot.json())).toContain('Diagnosis delivered by the independent writer process');
    await expect.poll(() => diagnosisResponseStatuses.length).toBeGreaterThan(diagnosesBeforeWriter);
    await expect(page.getByText('Diagnosis delivered by the independent writer process')).toBeVisible();
    const diagnosesBeforeListenerRecovery = diagnosisResponseStatuses.length;
    fixture('recover-listener', projectId, runId);
    await expect.poll(() => diagnosisResponseStatuses.length, { timeout: 15000 })
      .toBeGreaterThan(diagnosesBeforeListenerRecovery);

    await page.goto('/proyectos');
    await waitForAppMounted(page);
    await expect(page.getByText('Realtime SSE E2E')).toBeVisible();
    await page.getByText('Realtime SSE E2E').click();
    await page.getByRole('button', { name: /Editar Modelos & Ajustes/ }).click();
    const projectNameDraft = page.locator('input[name="display_name"]');
    await projectNameDraft.fill('Unsaved project form draft');
    fixture('project-rename', projectId, runId);
    await expect(page.getByTestId('proyectos-grid').getByRole('gridcell', { name: 'Project changed by independent writer', exact: true })).toBeVisible();
    await expect(projectNameDraft).toHaveValue('Unsaved project form draft');

    await page.goto('/dashboard');
    await waitForAppMounted(page);
    await page.getByRole('tab', { name: 'Telemetría y cuota' }).click();
    const dashboardResponses: number[] = [];
    page.on('response', (response) => {
      if (new URL(response.url()).pathname === '/api/v1/dashboard/overview') dashboardResponses.push(response.status());
    });
    await expect.poll(() => dashboardResponses.length).toBeGreaterThan(0);
    const dashboardReadsBeforeLedger = dashboardResponses.length;
    fixture('ledger-create', projectId, runId);
    await expect.poll(() => dashboardResponses.length).toBeGreaterThan(dashboardReadsBeforeLedger);
    expect(dashboardResponses.at(-1)).toBe(200);
    await page.getByRole('tab', { name: 'Telemetría y cuota' }).click();
    await expect(page.getByTestId('temporal-telemetry-chart')).toContainText('0.42');
  } finally {
    if (page) await page.close();
    await context.close();
    fixture('cleanup', projectId, runId);
  }
});
