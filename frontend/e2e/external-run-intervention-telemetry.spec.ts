import { execFileSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, test } from '@playwright/test';
import { E2E_SESSION_TOKEN, setupAuthSession, waitForAppMounted } from './helpers';

const repositoryRoot = resolve(process.cwd(), '..');
const fixtureSuffix = `${Date.now()}-${process.pid}`;
const fixtureRunId = `telemetry-dashboard-${fixtureSuffix}`;
const python = process.env['PYTHON'] || (existsSync(resolve(repositoryRoot, '.venv/bin/python'))
  ? resolve(repositoryRoot, '.venv/bin/python') : 'python3');

function fixture(action: 'seed' | 'cleanup'): void {
  execFileSync(python, ['tests/telemetry_dashboard_fixture.py', action, fixtureSuffix], {
    cwd: repositoryRoot,
    env: { ...process.env, PYTHONPATH: [resolve(repositoryRoot, 'src'), process.env['PYTHONPATH']].filter(Boolean).join(':') },
    stdio: 'pipe',
  });
}

test('registers one external intervention, isolates projects, and projects the rescue', async ({ context, page }) => {
  test.skip(!process.env['MINIME_TEST_DATABASE_URL'], 'Requires the disposable PostgreSQL browser E2E database');
  fixture('seed');
  try {
    await setupAuthSession(context, process.env['MINIME_E2E_AUTH_TOKEN'] || E2E_SESSION_TOKEN);
    const headers = { Authorization: `Bearer ${process.env['MINIME_E2E_AUTH_TOKEN'] || E2E_SESSION_TOKEN}` };
    const replay = await page.request.post(`/api/v1/projects/e2e-project/runs/${fixtureRunId}/external-interventions`, {
      headers,
      data: {
        idempotency_id: `telemetry-external-${fixtureSuffix}`,
        stage: 'IMPLEMENTING', reason: 'replay', action: 'repair dependency', evidence: {
          result_run_id: fixtureRunId, result_stage: 'IMPLEMENTING', result_status: 'SUCCESS',
        },
      },
    });
    expect(replay.status()).toBe(200);
    expect((await replay.json()).replayed).toBe(true);

    const projects = await (await page.request.get('/api/v1/projects', { headers })).json() as Array<{ project_id: string }>;
    const emptyProject = projects.find(project => project.project_id.startsWith('telemetry-empty-'));
    expect(emptyProject).toBeDefined();
    const isolated = await page.request.post(`/api/v1/projects/${emptyProject!.project_id}/runs/${fixtureRunId}/external-interventions`, {
      headers,
      data: { idempotency_id: 'cross-project', stage: 'IMPLEMENTING', reason: 'invalid', action: 'repair', evidence: {} },
    });
    expect(isolated.status()).toBe(404);

    const overview = await page.request.get('/api/v1/dashboard/overview?project_id=e2e-project&window_days=30', { headers });
    expect(overview.ok()).toBe(true);
    const payload = await overview.json();
    const points = payload.temporal_telemetry.autonomy.series.flatMap((series: any) => series.points || []);
    expect(points.some((point: any) => (point.autonomy_outcomes?.external_rescue || 0) > 0)).toBe(true);
    expect(points.some((point: any) => (point.autonomy_outcomes?.external_rescue_attempt || 0) > 0)).toBe(true);
    expect(points.some((point: any) => (point.autonomy_outcomes?.autonomous_recovery || 0) > 0)).toBe(true);
    expect(points.some((point: any) => point.actor_breakdown?.['e2e-operator@example.com'] === 1)).toBe(true);

    await page.goto('/dashboard');
    await waitForAppMounted(page);
    await page.getByRole('tab', { name: 'Telemetría y cuota' }).click();
    await expect(page.getByTestId('telemetry-panel')).toBeVisible();
    await page.getByRole('tab', { name: 'Trabajo activo' }).click();
    await expect(page.getByTestId('active-project-cards')).toBeVisible();
  } finally {
    fixture('cleanup');
  }
});
