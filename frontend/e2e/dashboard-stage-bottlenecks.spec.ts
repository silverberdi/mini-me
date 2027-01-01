import { expect, test } from '@playwright/test';
import { E2E_SESSION_TOKEN, setupAuthSession, waitForAppMounted } from './helpers';

test('Dashboard Cuellos de Botella (Etapas) renders stacked min-run bars, dispatch wait, sin medición, and per-run interval detail', async ({ context, page }) => {
  const payload = {
    window_days: 30,
    project_id: null,
    unit: 'min-run',
    total_runs_in_scope: 3,
    measured_runs: 2,
    unmeasured_runs: 1,
    contradictory_intervals_excluded: 1,
    stages: [
      {
        stage_key: 'DISPATCH',
        stage_label: 'Espera de despacho',
        effective_work_min: 0,
        capacity_wait_min: 0,
        human_approval_wait_min: 0,
        other_observed_wait_min: 2,
        uncovered_span_min: 0,
        total_min: 2,
        measured_run_count: 1,
        unmeasured_run_count: 0,
        coverage_pct: 100.0,
        contributions: [
          {
            run_id: 'run-1',
            project_id: 'proj-a',
            project_label: 'Proyecto Alfa',
            change_name: 'chg-1',
            total_minutes: 2,
            intervals: [
              {
                category: 'other_observed_wait',
                category_label: 'Otras esperas observadas',
                start_at: '2026-12-21T18:30:00Z',
                end_at: '2026-12-21T18:32:00Z',
                duration_minutes: 2,
                source: 'ADMITTED_TO_FIRST_STAGE',
              },
            ],
          },
        ],
      },
      {
        stage_key: 'IMPLEMENTING',
        stage_label: 'Apply',
        effective_work_min: 9,
        capacity_wait_min: 2,
        human_approval_wait_min: 1,
        external_rescue_wait_min: 3,
        other_observed_wait_min: 0,
        uncovered_span_min: 3,
        total_min: 18,
        measured_run_count: 2,
        unmeasured_run_count: 0,
        coverage_pct: 100.0,
        contributions: [
          {
            run_id: 'run-1',
            project_id: 'proj-a',
            project_label: 'Proyecto Alfa',
            change_name: 'chg-1',
            total_minutes: 13,
            intervals: [
              {
                category: 'effective_work',
                category_label: 'Trabajo efectivo',
                start_at: '2026-12-21T18:32:00Z',
                end_at: '2026-12-21T18:36:00Z',
                duration_minutes: 4,
                source: 'STAGE_INVOCATION_COMPLETED',
              },
              {
                category: 'external_rescue_wait',
                category_label: 'Espera por rescate externo',
                start_at: '2026-12-21T18:39:00Z',
                end_at: '2026-12-21T18:42:00Z',
                duration_minutes: 3,
                source: 'EXTERNAL_INTERVENTION_RECORDED',
              },
              {
                category: 'capacity_wait',
                category_label: 'Espera por capacidad',
                start_at: '2026-12-21T18:36:00Z',
                end_at: '2026-12-21T18:38:00Z',
                duration_minutes: 2,
                source: 'CAPACITY_WAIT',
              },
            ],
          },
        ],
      },
    ],
    project_options: [{ key: 'proj-a', label: 'Proyecto Alfa' }],
    coverage_limitations: [],
  };

  await page.route('**/api/v1/auth/**', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ authenticated: true, user: { email: 'operator@example.com' } }) });
  });
  await page.route('**/api/v1/version**', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ version: '0.1.0', commit_sha: '806aee9' }) });
  });
  await page.route('**/api/v1/dashboard/overview**', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        observed_at: '2026-12-21T19:00:00Z',
        system_status: { scheduler_running: true, paused: false, active_durable_worktrees: 0, workspace_mutation_denied_count: 0, active_worktrees_list: [], managed_projects: [], providers: [] },
        attention_items: [],
        active_executions: [],
        recent_completions: [],
        changes: [],
        cost: { status: 'no_data', providers: [], series: [] },
        settled_cost: { status: 'no_data', window_days: 30, granularity: 'daily', total_usd: '0', has_unattributed: false, axis: [], by_project: [], by_model: [], details: [] },
        temporal_telemetry: {
          autonomy: { dimension: 'autonomy', window_days: 30, granularity: 'daily', axis: [], series: [], no_data: true, units: '%', excluded: {} },
          time: { dimension: 'time', window_days: 30, granularity: 'daily', axis: [], series: [], no_data: true, units: 'min', excluded: {} },
          cost: { dimension: 'cost', window_days: 30, granularity: 'daily', axis: [], series: [], no_data: true, units: 'USD', excluded: {} },
        },
      }),
    });
  });
  await page.route('**/api/v1/providers/quotas**', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ providers: [] }) });
  });
  await page.route('**/api/v1/projects**', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify([]) });
  });
  await page.route('**/api/v1/runs**', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify([]) });
  });
  await page.route('**/api/v1/orchestration/runs**', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify([]) });
  });
  await page.route('**/api/v1/notices**', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ unread_count: 0, items: [] }) });
  });
  await page.route('**/api/v1/dashboard/configuration-comparison**', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ window_days: 30, ranking_allowed: false, points: [], unplotted: [], groups: [], project_options: [], config_options: [], cohort_options: [], coverage_limitations: [] }) });
  });
  await page.route('**/api/v1/dashboard/stage-bottlenecks**', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(payload) });
  });

  await setupAuthSession(context, process.env['MINIME_E2E_AUTH_TOKEN'] || E2E_SESSION_TOKEN);
  await page.goto('/dashboard');
  await waitForAppMounted(page);
  await page.getByRole('tab', { name: 'Telemetría y cuota' }).click();

  const section = page.getByTestId('stage-bottlenecks-section');
  await expect(section).toBeVisible();
  await expect(section.locator('app-stacked-bar-chart canvas')).toBeVisible();
  await expect(page.getByTestId('stage-bottlenecks-min-run-note')).toContainText('min-run');

  // Open modal via button or clicking a stage bar
  await page.getByTestId('open-bottlenecks-modal-btn').click();
  await expect(page.getByTestId('stage-bottlenecks-summary')).toContainText('2 / 3');
  await expect(page.getByTestId('stage-bottlenecks-summary')).toContainText('1');

  await page.getByTestId('stage-bottlenecks-stage-cards').getByRole('button', { name: /Apply/ }).click();
  await expect(page.getByTestId('stage-bottlenecks-selected-detail')).toContainText('Apply (18 min-run)');
  await expect(page.getByTestId('stage-bottlenecks-selected-detail')).toContainText('Espera por capacidad: 2 min');
  await expect(page.getByTestId('stage-bottlenecks-selected-detail')).toContainText('Espera por rescate externo: 3 min');
});
