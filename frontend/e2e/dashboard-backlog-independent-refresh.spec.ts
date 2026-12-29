import { expect, test } from '@playwright/test';
import { setupAuthSession, waitForAppMounted } from './helpers';

test.use({ serviceWorkers: 'block' });

const project = {
  project_id: 'e2e-project', name: 'E2E', status: 'ACTIVE', local_path: '', github_repo: 'owner/repo',
  active_run: { run_id: 'run-refresh-e2e', stage: 'IMPLEMENTING', is_active: true },
};
const run = {
  run_id: 'run-refresh-e2e', project_id: project.project_id, change_name: 'issue-657-refresh-e2e',
  current_stage: 'IMPLEMENTING', stage: 'IMPLEMENTING', status: 'RUNNING', is_active: true,
};

function overview() {
  return { cost: { status: 'no_data', providers: [], series: [] }, temporal_telemetry: {} };
}

async function routeDashboardApi(
  page: import('@playwright/test').Page,
  requests: (route: import('@playwright/test').Route) => Promise<void>,
) {
  await page.route('**/api/**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname === '/api/v1/events') return route.abort();
    let body: unknown = [];
    if (url.pathname === '/api/v1/auth/me') body = { authenticated: true, user: { email: 'e2e@example.com' } };
    else if (url.pathname === '/api/v1/projects') body = [project];
    else if (url.pathname === '/api/v1/orchestration/runs') body = url.search ? [run] : [run];
    else if (url.pathname === '/api/v1/dashboard/overview') body = overview();
    else if (url.pathname === '/api/v1/providers/quotas') body = { providers: [{ provider: 'deepseek', state: 'AVAILABLE', remaining_percent: 50 }] };
    else if (url.pathname.endsWith('/requests')) return requests(route);
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  });
}

test('local Dashboard renders while remote Requests are pending and navigation reuses that observation', async ({ context, page }) => {
  await setupAuthSession(context);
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
        (window as any).__testEventSource = this;
        queueMicrotask(() => {
          (window as any).__testSseOpened = true;
          this.onopen?.(new Event('open'));
        });
      }

      addEventListener(type: string, listener: EventListener) {
        this.listeners.set(type, [...(this.listeners.get(type) || []), listener]);
      }

      close() { this.readyState = TestEventSource.CLOSED; }

      dispatch(type: string) {
        const event = new MessageEvent(type, { data: JSON.stringify({ run_id: 'run-refresh-e2e' }) });
        for (const listener of this.listeners.get(type) || []) listener(event);
      }
    }
    (window as any).EventSource = TestEventSource;
  });
  let releaseRequests!: () => void;
  const pendingRequests = new Promise<void>(resolve => { releaseRequests = resolve; });
  let releaseRuns!: () => void;
  const pendingRuns = new Promise<void>(resolve => { releaseRuns = resolve; });
  let requestCount = 0;
  let observedRequestStatus: number | null = null;
  const runQueryCounts = new Map<string, number>();
  await routeDashboardApi(page, async route => {
    requestCount += 1;
    await pendingRequests;
    observedRequestStatus = 200;
    await route.fulfill({
      status: observedRequestStatus,
      contentType: 'application/json',
      body: JSON.stringify({
        eligible_requests: [{ request_id: 'request-657', issue_number: 657, title: 'Remote backlog item', status: 'ELIGIBLE' }],
        all_requests: [{ request_id: 'request-657', issue_number: 657, title: 'Remote backlog item', status: 'ELIGIBLE' }],
        closed_requests: [],
      }),
    });
  });
  await page.route('**/api/v1/orchestration/runs**', async route => {
    const url = new URL(route.request().url());
    const query = url.search || '<global>';
    runQueryCounts.set(query, (runQueryCounts.get(query) || 0) + 1);
    await pendingRuns;
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify([run]) });
  });

  await page.goto('/dashboard');
  await waitForAppMounted(page);
  await expect.poll(() => page.evaluate(() => (window as any).__testSseOpened === true)).toBe(true);
  await expect.poll(() => runQueryCounts.size).toBe(2);
  await page.waitForTimeout(100);
  // Initial read plus the authoritative reconciliation on EventSource open.
  expect([...runQueryCounts.values()]).toEqual([2, 2]);
  releaseRuns();
  await expect(page.getByTestId('project-work-card-e2e-project')).toContainText(run.change_name);
  await page.getByRole('tab', { name: 'Telemetría y cuota' }).click();
  await expect(page.getByTestId('capacity-gauges-section')).toBeVisible();
  await expect(page.getByTestId('backlog-observation-loading')).toHaveCount(0);
  await expect.poll(() => requestCount).toBe(2);
  await expect.poll(() => runQueryCounts.size).toBe(2);
  await page.getByRole('link', { name: /Backlog/ }).click();
  await expect(page).toHaveURL(/\/backlog$/);
  await expect(page.getByTestId('backlog-observation-loading')).toBeVisible();
  await expect.poll(() => requestCount).toBe(2);
  await expect(page.getByText('No hay solicitudes pendientes en este proyecto')).toHaveCount(0);

  releaseRequests();
  await expect(page.getByText('Remote backlog item')).toBeVisible();
  expect(observedRequestStatus).toBe(200);
  expect(requestCount).toBe(2);
  expect([...runQueryCounts.values()]).toEqual([2, 2]);
});

test('a failed remote Request query is shown as unavailable instead of an empty current Backlog', async ({ context, page }) => {
  await setupAuthSession(context);
  let requestCount = 0;
  await routeDashboardApi(page, async route => {
    requestCount += 1;
    await route.fulfill({ status: 503, contentType: 'application/json', body: '{"detail":"GitHub unavailable"}' });
  });

  await page.goto('/backlog');
  await waitForAppMounted(page);
  await expect(page.getByTestId('backlog-observation-error')).toBeVisible();
  await expect(page.getByText('No hay solicitudes pendientes en este proyecto')).toHaveCount(0);
  expect(requestCount).toBe(1);
});
