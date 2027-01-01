import { expect, test } from '@playwright/test';
import { E2E_SESSION_TOKEN, setupAuthSession, waitForAppMounted } from './helpers';

test.use({ serviceWorkers: 'block' });

const runId = 'run-gate-projection-e2e';
const project = {
  project_id: 'e2e-human-gate-project', name: 'Gate E2E', status: 'ACTIVE', local_path: '',
  github_repo: 'owner/gate-e2e',
  active_run: { run_id: runId, stage: 'IMPLEMENTING', is_active: true },
};
const pendingGate = {
  gate_id: 'gate-before-resume', gate: 'apply_escalation', stage: 'IMPLEMENTING', run_id: runId,
  question: 'Continue after the first review?', question_es: '¿Continuar después de la primera revisión?',
  options: ['Continue'], options_es: ['Continuar'],
};
const subsequentGate = {
  gate_id: 'gate-after-resume', gate: 'code_review_escalation', stage: 'CODE_REVIEW', run_id: runId,
  question: 'A new review finding needs attention.', question_es: 'Un hallazgo nuevo requiere atención.',
  options: ['Review the finding'], options_es: ['Revisar el hallazgo'],
};

function runProjection(gate: typeof pendingGate | typeof subsequentGate | null) {
  return {
    run_id: runId, project_id: project.project_id, request_id: 'request-gate-e2e',
    change_name: 'issue-657-gate-resume', current_stage: gate?.stage || 'IMPLEMENTING',
    stage: gate?.stage || 'IMPLEMENTING', status: gate ? 'HUMAN_REQUIRED' : 'RUNNING',
    is_active: true, human_gate: gate ? 'NEEDS_HUMAN' : null,
    stop_outcome: gate ? 'NEEDS_HUMAN' : null,
    stop_details: gate ? { issue_number: 657, human_payload: gate } : { issue_number: 657 },
  };
}

test('Dashboard and Trabajo Actual follow the authoritative same-Run gate projection', async ({ context, page }) => {
  await setupAuthSession(context, E2E_SESSION_TOKEN, project.project_id);
  await page.addInitScript(() => {
    class TestEventSource {
      static readonly CONNECTING = 0;
      static readonly OPEN = 1;
      static readonly CLOSED = 2;
      readyState = TestEventSource.OPEN;
      onopen: ((event: Event) => void) | null = null;
      onerror: ((event: Event) => void) | null = null;
      private listeners = new Map<string, EventListener[]>();

      constructor() {
        (window as any).__gateTestEventSource = this;
        queueMicrotask(() => this.onopen?.(new Event('open')));
      }
      addEventListener(type: string, listener: EventListener) {
        this.listeners.set(type, [...(this.listeners.get(type) || []), listener]);
      }
      close() { this.readyState = TestEventSource.CLOSED; }
      dispatch(type: string) {
        const event = new MessageEvent(type, { data: JSON.stringify({ run_id: 'run-gate-projection-e2e' }) });
        for (const listener of this.listeners.get(type) || []) listener(event);
      }
    }
    (window as any).EventSource = TestEventSource;
  });

  let currentRun = runProjection(pendingGate);
  const observedRunProjections: string[] = [];
  await page.route('**/api/**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname === '/api/v1/events') return route.abort();
    let body: unknown = [];
    if (url.pathname === '/api/v1/auth/me') body = { authenticated: true, user: { email: 'e2e@example.com' } };
    else if (url.pathname === '/api/v1/projects') body = [project];
    else if (url.pathname === '/api/v1/orchestration/runs') {
      observedRunProjections.push(currentRun.stop_details.human_payload?.gate_id || 'resolved');
      body = [currentRun];
    } else if (url.pathname.endsWith('/requests')) body = { eligible_requests: [], all_requests: [], closed_requests: [] };
    else if (url.pathname === '/api/v1/dashboard/overview') {
      body = { cost: { status: 'no_data', providers: [], series: [] }, temporal_telemetry: {} };
    } else if (url.pathname === '/api/v1/dashboard/configuration-comparison') {
      body = { status: 'no_data', points: [], models: [] };
    } else if (url.pathname === '/api/v1/dashboard/stage-bottlenecks') {
      body = { status: 'no_data', stages: [], points: [] };
    } else if (url.pathname === '/api/v1/notices') {
      body = { items: [], unread_count: 0 };
    } else if (url.pathname.endsWith('/watchdog')) {
      body = { items: [], observations: [] };
    } else if (url.pathname === '/api/v1/providers/quotas') body = { providers: [] };
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  });

  await page.goto('/dashboard');
  await waitForAppMounted(page);
  await expect(page.getByTestId('project-work-card-e2e-human-gate-project')).toContainText(currentRun.change_name);
  await expect(page.getByTestId('project-work-card-e2e-human-gate-project').getByTestId('project-attention')).toHaveAttribute('href', '/trabajo-actual?run=run-gate-projection-e2e&project=e2e-human-gate-project');

  await page.getByTestId('project-work-card-e2e-human-gate-project').getByTestId('project-attention').click();
  await expect(page).toHaveURL(/\/trabajo-actual\?run=run-gate-projection-e2e&project=e2e-human-gate-project$/);
  await expect(page.getByTestId('human-gate-summary')).toContainText(pendingGate.question);

  currentRun = runProjection(null);
  await page.evaluate(() => (window as any).__gateTestEventSource.dispatch('run.transition'));
  await expect(page.getByTestId('human-gate-summary')).toHaveCount(0);
  expect(observedRunProjections).toContain('resolved');
  await page.getByRole('link', { name: 'Dashboard' }).click();
  await expect(page.getByTestId('project-work-card-e2e-human-gate-project').getByTestId('project-attention')).toHaveCount(0);

  currentRun = runProjection(subsequentGate);
  await page.evaluate(() => (window as any).__gateTestEventSource.dispatch('run.transition'));
  await expect(page.getByTestId('project-work-card-e2e-human-gate-project').getByTestId('project-attention')).toBeVisible();
  await page.getByTestId('project-work-card-e2e-human-gate-project').getByTestId('project-attention').click();
  await expect(page.getByTestId('human-gate-summary')).toContainText(subsequentGate.question);
  await expect(page.getByTestId('human-gate-summary')).not.toContainText(pendingGate.question);
  expect(observedRunProjections).toContain(subsequentGate.gate_id);
});
