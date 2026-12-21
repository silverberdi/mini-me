import { expect, test } from '@playwright/test';
import { E2E_SESSION_TOKEN, setupAuthSession, waitForAppMounted } from './helpers';

test('Dashboard Configuración (Dispersión) renders Chart.js 4 scatter, mixed config, unplotted summary, and cohort gating without altering existing charts', async ({ context, page }) => {
  const exploratoryPayload = {
    window_days: 30,
    project_id: null,
    config_key: null,
    cohort_id: null,
    ranking_allowed: false,
    ranking_disabled_reason: 'Exploración sin cohorte común comparable: no se afirma superioridad ni ranking entre configuraciones.',
    points: [
      {
        run_id: 'run-cfg-a',
        project_id: 'proj-a',
        project_label: 'Proyecto Alfa',
        change_name: 'chg-1',
        run_status: 'COMPLETED',
        duration_minutes: 15,
        cost_usd: 0.65,
        cost_usd_text: '0.65',
        verdict: 'approved_first_pass',
        verdict_label: 'Aprobó a la primera',
        config_key: 'codex|openai|gpt-5',
        config_label: 'codex · openai / gpt-5',
        executor: 'codex',
        provider: 'openai',
        model: 'gpt-5',
        is_mixed: false,
        constituent_configs: ['openai / gpt-5'],
        cohort_id: 'benchmark:bench-1',
        cohort_label: 'Benchmark: bench-1',
        cohort_source: 'benchmark_scenario',
        observed_at: '2026-12-21T18:00:00Z',
        evidence_url: 'https://github.com/o/r/pull/1',
      },
      {
        run_id: 'run-mixed',
        project_id: 'proj-a',
        project_label: 'Proyecto Alfa',
        change_name: 'chg-3',
        run_status: 'COMPLETED',
        duration_minutes: 15,
        cost_usd: 0.55,
        cost_usd_text: '0.55',
        verdict: 'approved_after_rework',
        verdict_label: 'Aprobó tras retrabajo',
        config_key: 'mixed',
        config_label: 'Configuración mixta',
        executor: 'codex, opencode',
        provider: null,
        model: null,
        is_mixed: true,
        constituent_configs: ['openai / gpt-5', 'openrouter / claude-sonnet'],
        cohort_id: 'benchmark:bench-1',
        cohort_label: 'Benchmark: bench-1',
        cohort_source: 'benchmark_scenario',
        observed_at: '2026-12-21T18:00:00Z',
        evidence_url: '/trabajo-actual?run=run-mixed&project=proj-a',
      },
      {
        run_id: 'run-zero-no-verdict',
        project_id: 'proj-b',
        project_label: 'Proyecto Beta',
        change_name: 'chg-4',
        run_status: 'COMPLETED',
        duration_minutes: 2,
        cost_usd: 0,
        cost_usd_text: '0',
        verdict: 'no_verdict',
        verdict_label: 'Sin veredicto',
        config_key: 'codex|openai|gpt-5',
        config_label: 'codex · openai / gpt-5',
        executor: 'codex',
        provider: 'openai',
        model: 'gpt-5',
        is_mixed: false,
        constituent_configs: ['openai / gpt-5'],
        cohort_id: null,
        cohort_label: 'Sin cohorte explícita',
        cohort_source: null,
        observed_at: '2026-12-21T18:00:00Z',
        evidence_url: '/trabajo-actual?run=run-zero-no-verdict&project=proj-b',
      },
      {
        run_id: 'run-failed-cost',
        project_id: 'proj-b',
        project_label: 'Proyecto Beta',
        change_name: 'chg-5',
        run_status: 'FAILED',
        duration_minutes: 8,
        cost_usd: 0.18,
        cost_usd_text: '0.18',
        verdict: 'rejected',
        verdict_label: 'No aprobó',
        config_key: 'opencode|deepseek|deepseek-chat',
        config_label: 'opencode · deepseek / deepseek-chat',
        executor: 'opencode',
        provider: 'deepseek',
        model: 'deepseek-chat',
        is_mixed: false,
        constituent_configs: ['deepseek / deepseek-chat'],
        cohort_id: null,
        cohort_label: 'Sin cohorte explícita',
        cohort_source: null,
        observed_at: '2026-12-21T18:00:00Z',
        evidence_url: '/trabajo-actual?run=run-failed-cost&project=proj-b',
      },
    ],
    unplotted: [
      {
        run_id: 'run-unsettled',
        project_id: 'proj-a',
        project_label: 'Proyecto Alfa',
        change_name: 'chg-6',
        run_status: 'COMPLETED',
        config_key: 'codex|openai|gpt-5',
        config_label: 'codex · openai / gpt-5',
        is_mixed: false,
        verdict: 'approved_first_pass',
        verdict_label: 'Aprobó a la primera',
        cohort_id: 'benchmark:bench-1',
        cohort_label: 'Benchmark: bench-1',
        reason_code: 'missing_cost',
        reason_label: 'Sin costo liquidado verificable',
        evidence_url: '/trabajo-actual?run=run-unsettled&project=proj-a',
      },
    ],
    groups: [
      {
        config_key: 'codex|openai|gpt-5',
        config_label: 'codex · openai / gpt-5',
        executor: 'codex',
        provider: 'openai',
        model: 'gpt-5',
        is_mixed: false,
        total_runs: 3,
        plotted_count: 2,
        unplotted_count: 1,
        coverage_pct: 66.7,
        verdict_counts: { approved_first_pass: 1, approved_after_rework: 0, rejected: 0, no_verdict: 1 },
      },
      {
        config_key: 'mixed',
        config_label: 'Configuración mixta',
        executor: 'codex, opencode',
        provider: null,
        model: null,
        is_mixed: true,
        total_runs: 1,
        plotted_count: 1,
        unplotted_count: 0,
        coverage_pct: 100.0,
        verdict_counts: { approved_first_pass: 0, approved_after_rework: 1, rejected: 0, no_verdict: 0 },
      },
    ],
    project_options: [
      { key: 'proj-a', label: 'Proyecto Alfa' },
      { key: 'proj-b', label: 'Proyecto Beta' },
    ],
    config_options: [
      { key: 'codex|openai|gpt-5', label: 'codex · openai / gpt-5' },
      { key: 'mixed', label: 'Configuración mixta' },
    ],
    cohort_options: [{ key: 'benchmark:bench-1', label: 'Benchmark: bench-1' }],
    coverage_limitations: [],
  };

  await page.route('**/api/v1/auth/**', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ authenticated: true, user: { email: 'operator@example.com' } }) });
  });
  await page.route('**/api/v1/version**', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ version: '0.1.0', commit_sha: '0ab1b50' }) });
  });
  await page.route('**/api/v1/dashboard/overview**', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        observed_at: '2026-12-21T18:00:00Z',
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
    const url = new URL(route.request().url());
    const cohort = url.searchParams.get('cohort_id');
    if (cohort === 'benchmark:bench-1') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          ...exploratoryPayload,
          cohort_id: 'benchmark:bench-1',
          ranking_allowed: true,
          ranking_disabled_reason: null,
          points: exploratoryPayload.points.filter((p) => p.cohort_id === 'benchmark:bench-1'),
        }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(exploratoryPayload),
    });
  });

  await setupAuthSession(context, process.env['MINIME_E2E_AUTH_TOKEN'] || E2E_SESSION_TOKEN);
  await page.goto('/dashboard');
  await waitForAppMounted(page);

  // Existing 3-dimension effectiveness chart buttons remain intact alongside the 4th tab
  await expect(page.getByRole('button', { name: '1. Calidad / Autonomía' })).toBeVisible();
  await expect(page.getByRole('button', { name: '2. Tiempos de Entrega' })).toBeVisible();
  await expect(page.getByRole('button', { name: /3\. Costo liquidado/ })).toBeVisible();
  await page.getByTestId('tab-config-comparison').click();

  const section = page.getByTestId('config-comparison-scatter-section');
  await expect(section).toBeVisible();
  await expect(section.locator('app-scatter-chart canvas')).toBeVisible();

  // Exploratory mode without cohort disables ranking
  await expect(page.getByTestId('config-comparison-no-ranking-notice')).toContainText('sin cohorte común');

  // Mixed config, failed with cost, and unsettled in unplotted summary are rendered
  await expect(page.getByTestId('config-comparison-table')).toContainText('Configuración mixta');
  await expect(page.getByTestId('config-comparison-table')).toContainText('run-failed-cost');
  await expect(page.getByTestId('config-comparison-table')).toContainText('$0.18');
  await expect(page.getByTestId('config-comparison-unplotted')).toContainText('run-unsettled');
  await expect(page.getByTestId('config-comparison-unplotted')).toContainText('Sin costo liquidado verificable');

  // Selecting explicit cohort enables cohort comparison without no-ranking notice
  await page.getByTestId('config-comparison-cohort-filter').selectOption('benchmark:bench-1');
  await expect(page.getByTestId('config-comparison-no-ranking-notice')).toHaveCount(0);
  await expect(page.getByTestId('config-comparison-groups')).toContainText('n = 2 / 3');
});
