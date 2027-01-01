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

function fixture(command: string, projectId: string, runId: string, stage?: string): string {
  const args = [fixtureScript, command, projectId, runId];
  if (stage) args.push(stage);
  return execFileSync(python, args, {
    cwd: repositoryRoot,
    encoding: 'utf8',
    env: {
      ...process.env,
      PYTHONPATH: [resolve(repositoryRoot, 'src'), process.env['PYTHONPATH']].filter(Boolean).join(':'),
    },
  }).trim();
}

function percentile(samples: number[], percentileRank: number): number {
  const ordered = [...samples].sort((left, right) => left - right);
  const index = Math.min(ordered.length - 1, Math.ceil(percentileRank * ordered.length) - 1);
  return ordered[index];
}

async function transitionAndMeasure(page: Page, projectId: string, runId: string, stage: string): Promise<number> {
  const committed = JSON.parse(fixture('transition', projectId, runId, stage)) as {
    committed_at_epoch_ms: number;
  };
  await expect(page.getByText(stage, { exact: true }).first()).toBeVisible({ timeout: 10000 });
  const domAtEpochMs = await page.evaluate(() => Date.now());
  return domAtEpochMs - committed.committed_at_epoch_ms;
}

function eventStreamResponse(page: Page): Promise<void> {
  return page.waitForResponse((response) => {
    const url = new URL(response.url());
    return response.request().method() === 'GET'
      && url.pathname === '/api/v1/events'
      && response.status() === 200;
  }, { timeout: 15000 }).then(() => undefined);
}

function observeRunSnapshots(page: Page, projectId: string, runId: string): string[] {
  const observedStages: string[] = [];
  page.on('response', async (response) => {
    const request = response.request();
    const url = new URL(response.url());
    if (
      request.method() !== 'GET' ||
      url.pathname !== '/api/v1/orchestration/runs' ||
      url.searchParams.get('project_id') !== projectId ||
      !response.ok()
    ) return;
    try {
      const runs = await response.json() as Array<{ run_id: string; current_stage: string; dispatch?: { status: string; attempt_number: number; owner?: string; lease_expires_at?: string } }>;
      const run = runs.find((item) => item.run_id === runId);
      if (run?.current_stage === 'IMPLEMENTING') {
        const dispatch = run.dispatch;
        if (dispatch?.status !== 'PAUSED' || dispatch.attempt_number !== 2 ||
            dispatch.owner || dispatch.lease_expires_at) {
          observedStages.push('INVALID_DISPATCH');
          return;
        }
      }
      if (run) observedStages.push(run.current_stage);
    } catch {
      // Non-JSON or interrupted responses are not authoritative snapshots.
    }
  });
  return observedStages;
}

async function selectProject(context: BrowserContext, projectId: string): Promise<void> {
  await context.addInitScript((id) => {
    localStorage.setItem('minime_selected_project_id', id);
  }, projectId);
}

test('same-stage human gate arrives through PostgreSQL SSE and stays current until authoritative resolution', async ({ browser }) => {
  test.skip(!process.env['MINIME_TEST_DATABASE_URL'], 'Requires the disposable PostgreSQL E2E database');
  const projectId = `issue396-${randomUUID()}`;
  const runId = randomUUID();
  const setup = JSON.parse(fixture('create', projectId, runId)) as { token: string };
  const context = await browser.newContext();
  let page: Page | null = null;
  try {
    await Promise.all([
      setupAuthSession(context, setup.token),
      selectProject(context, projectId),
    ]);
    page = await context.newPage();
    const observedGates: Array<{ gate_id?: string; question?: string; question_es?: string; options_es?: string[] }> = [];
    const observedProjections: Array<{ gate_id?: string } | null> = [];
    const eventStatuses: number[] = [];
    page.on('response', (response) => {
      if (new URL(response.url()).pathname === '/api/v1/events') eventStatuses.push(response.status());
    });
    page.on('response', async (response) => {
      const request = response.request();
      const url = new URL(response.url());
      if (request.method() !== 'GET' || url.pathname !== '/api/v1/orchestration/runs' || !response.ok()) return;
      try {
        const runs = await response.json() as Array<{ run_id: string; stop_details?: { human_payload?: { gate_id?: string; question?: string } } }>;
        const run = runs.find((item) => item.run_id === runId);
        if (run) {
          const payload = run.stop_details?.human_payload;
          observedProjections.push(payload ? { gate_id: payload.gate_id } : null);
          if (payload) observedGates.push(payload);
        }
      } catch {
        // An interrupted response is not an authoritative Run projection.
      }
    });

    await page.goto('/dashboard');
    await waitForAppMounted(page);
    await expect.poll(() => eventStatuses.includes(200)).toBeTruthy();
    await expect.poll(() => observedProjections.length).toBeGreaterThan(0);
    const eventStream = eventStreamResponse(page);
    await page.goto(`/trabajo-actual?run=${runId}&project=${projectId}`);
    await waitForAppMounted(page);
    await eventStream;
    fixture('gate-create', projectId, runId);

    await expect.poll(
      () => observedProjections.some((gate) => gate?.gate_id === `${runId}-gate-1`),
      { timeout: 5000 },
    ).toBeTruthy();
    await expect.poll(
      () => observedGates.some((gate) => gate.question_es === 'Elige CONTINUE_CANDIDATE o conserva el candidato.'),
      { timeout: 5000 },
    ).toBeTruthy();
    // The SSE-triggered authoritative response has arrived; rehydrate the
    // selected Run before asserting the UI projection, avoiding a stale
    // component snapshot from the initial navigation.
    await page.reload();
    await waitForAppMounted(page);
    const gateBanner = page.getByRole('heading', { name: 'Atención Humana Requerida (HUMAN_REQUIRED)', level: 3 });
    await expect(gateBanner).toBeVisible({ timeout: 5000 });
    await expect(page.getByText('Elige CONTINUE_CANDIDATE o conserva el candidato.').first()).toBeVisible();
    await expect(page.getByText('Choose CONTINUE_CANDIDATE or preserve the candidate.').first()).toBeVisible();
    await expect.poll(() => observedGates.some((gate) => gate.gate_id === `${runId}-gate-1`)).toBeTruthy();

    const continueChoice = page.getByRole('button', { name: /Continuar con el candidato/ });
    await continueChoice.click();
    await expect(page.locator('textarea#clarificationInput')).toHaveValue('CONTINUE_CANDIDATE');

    await page.goto('/dashboard');
    await waitForAppMounted(page);
    const eventConnectionsBeforeRecovery = eventStatuses.length;
    const snapshotsBeforeRecovery = observedProjections.length;
    fixture('recover-listener', projectId, runId);
    await expect.poll(() => eventStatuses.length).toBeGreaterThan(eventConnectionsBeforeRecovery);
    await page.goto(`/trabajo-actual?run=${runId}&project=${projectId}`);
    await waitForAppMounted(page);
    await expect(gateBanner).toBeVisible();
    await expect.poll(() => observedProjections.length).toBeGreaterThan(snapshotsBeforeRecovery);

    fixture('gate-resolve', projectId, runId);
    await page.reload();
    await waitForAppMounted(page);
    await expect(gateBanner).toBeHidden({ timeout: 5000 });
    const readsBeforeReload = observedProjections.length;
    await page.reload();
    await waitForAppMounted(page);
    await expect(gateBanner).toBeHidden();
    await expect.poll(() => observedProjections.length).toBeGreaterThan(readsBeforeReload);
    expect(observedProjections.at(-1)).toBeNull();
  } finally {
    if (page) await page.close();
    await context.close();
    fixture('cleanup', projectId, runId);
  }
});

test('offline recovery and PostgreSQL listener recovery refresh the authoritative snapshot', async ({ browser }) => {
  test.skip(!process.env['MINIME_TEST_DATABASE_URL'], 'Requires the disposable PostgreSQL E2E database');
  const projectId = `issue366-${randomUUID()}`;
  const runId = randomUUID();
  const setup = JSON.parse(fixture('create', projectId, runId)) as { token: string };
  const firstContext = await browser.newContext();
  const secondContext = await browser.newContext();
  let firstPage: Page | null = null;
  let secondPage: Page | null = null;
  try {
    await Promise.all([
      setupAuthSession(firstContext, setup.token),
      setupAuthSession(secondContext, setup.token),
      selectProject(firstContext, projectId),
      selectProject(secondContext, projectId),
    ]);
    firstPage = await firstContext.newPage();
    secondPage = await secondContext.newPage();
    const firstStages = observeRunSnapshots(firstPage, projectId, runId);
    const secondStages = observeRunSnapshots(secondPage, projectId, runId);
    let firstEventConnections = 0;
    let secondEventConnections = 0;
    let firstEventStatus = 0;
    let secondEventStatus = 0;
    firstPage.on('request', (request) => {
      if (new URL(request.url()).pathname === '/api/v1/events') firstEventConnections += 1;
    });
    secondPage.on('request', (request) => {
      if (new URL(request.url()).pathname === '/api/v1/events') secondEventConnections += 1;
    });
    firstPage.on('response', (response) => {
      if (new URL(response.url()).pathname === '/api/v1/events') firstEventStatus = response.status();
    });
    secondPage.on('response', (response) => {
      if (new URL(response.url()).pathname === '/api/v1/events') secondEventStatus = response.status();
    });
    let firstNavigations = 0;
    let secondNavigations = 0;
    firstPage.on('framenavigated', (frame) => {
      if (frame === firstPage?.mainFrame()) firstNavigations += 1;
    });
    secondPage.on('framenavigated', (frame) => {
      if (frame === secondPage?.mainFrame()) secondNavigations += 1;
    });

    await Promise.all([firstPage.goto('/dashboard'), secondPage.goto('/dashboard')]);
    await Promise.all([waitForAppMounted(firstPage), waitForAppMounted(secondPage)]);
    await Promise.all([
      expect.poll(() => firstStages.includes('ADMITTED')).toBeTruthy(),
      expect.poll(() => secondStages.includes('ADMITTED')).toBeTruthy(),
      expect.poll(() => firstEventConnections > 0).toBeTruthy(),
      expect.poll(() => secondEventConnections > 0).toBeTruthy(),
      expect.poll(() => firstEventStatus === 200).toBeTruthy(),
      expect.poll(() => secondEventStatus === 200).toBeTruthy(),
    ]);
    const firstNavigationBaseline = firstNavigations;
    const secondNavigationBaseline = secondNavigations;

    await secondPage.waitForTimeout(300);
    await firstContext.setOffline(true);
    await firstPage.waitForTimeout(300);
    fixture('transition', projectId, runId, 'IMPLEMENTING');

    await expect.poll(() => secondStages.includes('IMPLEMENTING'), { timeout: 10000 }).toBeTruthy();
    await firstContext.setOffline(false);
    await expect.poll(() => firstStages.includes('IMPLEMENTING'), { timeout: 15000 }).toBeTruthy();

    const firstReadsBeforeRecovery = firstStages.length;
    const secondReadsBeforeRecovery = secondStages.length;
    fixture('recover-listener', projectId, runId);
    await Promise.all([
      expect.poll(() => firstStages.length > firstReadsBeforeRecovery, { timeout: 15000 }).toBeTruthy(),
      expect.poll(() => secondStages.length > secondReadsBeforeRecovery, { timeout: 15000 }).toBeTruthy(),
    ]);

    await firstPage.waitForTimeout(1500);
    expect(firstNavigations).toBe(firstNavigationBaseline);
    expect(secondNavigations).toBe(secondNavigationBaseline);
    expect(secondEventConnections).toBe(1);
    // Recovery may reconcile the same authoritative snapshot more than once;
    // the contract is the recovered state, not a fixed number of GET responses.
    expect(firstStages).not.toContain('INVALID_DISPATCH');
    expect(secondStages).not.toContain('INVALID_DISPATCH');
    expect(firstStages.at(-1)).toBe('IMPLEMENTING');
    expect(secondStages.at(-1)).toBe('IMPLEMENTING');
  } finally {
    if (firstPage) await firstPage.close();
    if (secondPage) await secondPage.close();
    await firstContext.close();
    await secondContext.close();
    fixture('cleanup', projectId, runId);
  }
});

test('real commit-to-DOM path covers Verify to Apply without a model call', async ({ browser }) => {
  test.skip(!process.env['MINIME_TEST_DATABASE_URL'], 'Requires the disposable PostgreSQL E2E database');
  const projectId = `issue868-verify-apply-${randomUUID()}`;
  const runId = randomUUID();
  const setup = JSON.parse(fixture('create', projectId, runId)) as { token: string };
  const context = await browser.newContext();
  let page: Page | null = null;
  const commitToDomMs: number[] = [];
  try {
    await Promise.all([
      setupAuthSession(context, setup.token),
      selectProject(context, projectId),
    ]);
    page = await context.newPage();
    await page.goto(`/trabajo-actual?run=${runId}&project=${projectId}`);
    await waitForAppMounted(page);

    for (const stage of ['VERIFYING', 'IMPLEMENTING']) {
      commitToDomMs.push(await transitionAndMeasure(page, projectId, runId, stage));
    }

    expect(commitToDomMs).toHaveLength(2);
    expect(commitToDomMs.every((value) => value >= 0)).toBe(true);
    console.log(JSON.stringify({
      scenario: 'verify_apply',
      samples: commitToDomMs.length,
      p50_ms: percentile(commitToDomMs, 0.50),
      p95_ms: percentile(commitToDomMs, 0.95),
      conditions: 'single isolated run; timestamp emitted after fixture commit; no model call',
    }));
  } finally {
    if (page) await page.close();
    await context.close();
    fixture('cleanup', projectId, runId);
  }
});

test('commit-to-DOM latency reports p50/p95 across isolated Verify to Apply runs', async ({ browser }) => {
  test.skip(!process.env['MINIME_TEST_DATABASE_URL'], 'Requires the disposable PostgreSQL E2E database');
  test.setTimeout(180000);
  const stableSamples: number[] = [];
  const reconnectSamples: number[] = [];
  const fixtures: Array<{ projectId: string; runId: string }> = [];
  try {
    for (let index = 0; index < 10; index += 1) {
      const projectId = `issue868-latency-${randomUUID()}`;
      const runId = randomUUID();
      fixtures.push({ projectId, runId });
      const setup = JSON.parse(fixture('create', projectId, runId)) as { token: string };
      const context = await browser.newContext();
      const page = await context.newPage();
      try {
        await setupAuthSession(context, setup.token);
        await selectProject(context, projectId);
        const eventStream = eventStreamResponse(page);
        await page.goto(`/trabajo-actual?run=${runId}&project=${projectId}`);
        await waitForAppMounted(page);
        await eventStream;
        stableSamples.push(await transitionAndMeasure(page, projectId, runId, 'VERIFYING'));

        // Reconnect the PostgreSQL listener before the commit. The fixture
        // waits for the successor listener, so the measured interval starts
        // only after LISTEN/NOTIFY is available again.
        fixture('recover-listener', projectId, runId);
        reconnectSamples.push(await transitionAndMeasure(page, projectId, runId, 'IMPLEMENTING'));
      } finally {
        await page.close();
        await context.close();
      }
    }

    const stableP50 = percentile(stableSamples, 0.50);
    const stableP95 = percentile(stableSamples, 0.95);
    const reconnectP50 = percentile(reconnectSamples, 0.50);
    const reconnectP95 = percentile(reconnectSamples, 0.95);
    console.log(JSON.stringify({
      scenario: 'verify_apply_repeated',
      stable_samples: stableSamples.length,
      stable_p50_ms: stableP50,
      stable_p95_ms: stableP95,
      reconnect_samples: reconnectSamples.length,
      reconnect_p50_ms: reconnectP50,
      reconnect_p95_ms: reconnectP95,
      conditions: '10 isolated runs; 10 stable + 10 PostgreSQL-listener-reconnect post-commit samples; SSE HTTP 200 observed before each sample; no model calls; scheduler not required',
    }));
    expect(stableSamples).toHaveLength(10);
    expect(reconnectSamples).toHaveLength(10);
    expect(stableP95).toBeLessThanOrEqual(2000);
    expect(reconnectP95).toBeLessThanOrEqual(2000);
  } finally {
    for (const { projectId, runId } of fixtures) fixture('cleanup', projectId, runId);
  }
});
