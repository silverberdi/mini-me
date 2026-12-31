import { test, expect } from '@playwright/test';
import { setupAuthSession, waitForAppMounted } from './helpers';

test.describe('Issue #853: Uncached Model Selection & Reactivity in Proyectos', () => {
  test('shows MiMo across all 4 roles, reflects immediate enable/disable without stale overwrite, preserves edit save/reload, and keeps user selection during async create load', async ({ context, page }) => {
    await setupAuthSession(context);
    await page.addInitScript(() => {
      class TestEventSource {
        static OPEN = 1;
        static CLOSED = 2;
        readyState = TestEventSource.OPEN;
        private listeners = new Map<string, (event: MessageEvent) => void>();
        onopen: (() => void) | null = null;

        constructor(_url: string) {
          setTimeout(() => this.onopen?.(), 0);
        }

        addEventListener(name: string, handler: (event: MessageEvent) => void): void {
          this.listeners.set(name, handler);
        }

        dispatch(name: string, data: unknown): void {
          this.listeners.get(name)?.({ data: JSON.stringify(data) } as MessageEvent);
        }

        close(): void {
          this.readyState = TestEventSource.CLOSED;
        }
      }
      (window as any).EventSource = TestEventSource;
      (window as any).__catalogTestEventSource = null;
      const OriginalEventSource = TestEventSource;
      (window as any).EventSource = class extends OriginalEventSource {
        constructor(url: string) {
          super(url);
          (window as any).__catalogTestEventSource = this;
        }
      };
    });

    await context.route('**/api/v1/auth/me', async route => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          authenticated: true,
          user: { email: 'e2e@example.com', name: 'E2E User' },
        }),
      });
    });

    let persistedProfiles: Record<string, any> = {
      thinking: { agent_id: 'codex', provider_id: 'codex', harness_id: 'codex', model_id: 'gpt-5.6-luna', effort: 'medium' },
      execution: { agent_id: 'codex', provider_id: 'codex', harness_id: 'codex', model_id: 'gpt-5.6-luna', effort: 'medium' },
      independent_review: { agent_id: 'opencode', provider_id: 'openrouter', harness_id: 'opencode', model_id: 'openrouter/deepseek/deepseek-v4-flash', route: 'openrouter', effort: 'medium' },
      fallback: { agent_id: 'opencode', provider_id: 'deepseek', harness_id: 'opencode', model_id: 'deepseek/deepseek-flash', route: 'deepseek_direct', effort: 'medium' },
    };

    await context.route(/\/api\/v1\/projects(\/.*)?(\?.*)?$/, async route => {
      const url = route.request().url();
      const method = route.request().method();
      if (method === 'PATCH' && url.includes('/api/v1/projects/e2e-project')) {
        const body = route.request().postDataJSON();
        persistedProfiles = body.agent_profiles;
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            project_id: 'e2e-project',
            display_name: 'E2E Test Project',
            status: 'PAUSED',
            repository: 'https://github.com/test/repo',
            base_branch: 'main',
            agent_profiles: persistedProfiles,
          }),
        });
        return;
      }
      if (method === 'GET' && url.endsWith('/api/v1/projects')) {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify([
            {
              project_id: 'e2e-project',
              display_name: 'E2E Test Project',
              status: 'PAUSED',
              repository: 'https://github.com/test/repo',
              base_branch: 'main',
              agent_profiles: persistedProfiles,
            },
          ]),
        });
        return;
      }
      await route.continue();
    });

    let includeMimo = true;
    let includeAbsent = false;
    let catalogCall = 0;
    let catalogResponse = 0;

    await context.route('**/api/v1/catalogs/agents*', async route => {
      catalogCall += 1;
      const currentCall = catalogCall;
      const models: Record<string, string[]> = {
        'openrouter/deepseek/deepseek-v4-flash': ['medium'],
        'deepseek/deepseek-flash': ['medium'],
      };
      const model_routes: Record<string, string> = {
        'openrouter/deepseek/deepseek-v4-flash': 'openrouter',
        'deepseek/deepseek-flash': 'deepseek_direct',
      };
      if (includeMimo) {
        models['openrouter/xiaomi/mimo-v2.6-flash-mopd'] = ['medium'];
        model_routes['openrouter/xiaomi/mimo-v2.6-flash-mopd'] = 'openrouter';
      }
      if (includeAbsent) {
        models['openrouter/legacy/absent-model'] = ['medium'];
        model_routes['openrouter/legacy/absent-model'] = 'openrouter';
      }
      // Make call #2 slower than call #3 to verify stale response does not overwrite newer state
      if (currentCall === 2) {
        await new Promise(r => setTimeout(r, 250));
      }
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          agents: [
            {
              id: 'codex',
              capability_status: 'OBSERVED_READ_ONLY',
              models: { 'gpt-5.6-luna': ['medium'], 'gpt-5.5-mini': ['medium'] },
              model_routes: {},
            },
            {
              id: 'antigravity',
              capability_status: 'OBSERVED_READ_ONLY',
              models: { 'claude-sonnet-5-5-medium': ['medium'] },
              model_routes: {},
            },
            {
              id: 'opencode',
              capability_status: 'OBSERVED_READ_ONLY',
              models,
              model_routes,
            },
          ],
        }),
      });
      catalogResponse += 1;
    });

    await page.goto('/proyectos');
    await waitForAppMounted(page);
    // The page shell mounts before Proyectos finishes its initial catalog load.
    // Establish the baseline only after that authoritative GET has started;
    // opening a modal must not be confused with this startup race.
    await expect(page.getByText('E2E Test Project').first()).toBeVisible();
    await expect.poll(() => catalogResponse).toBeGreaterThan(0);

    // 1. Open Edit modal and verify MiMo appears in all 4 role dropdowns (and absent model is excluded)
    await page.getByText('E2E Test Project').first().click();
    const editBtn = page.getByRole('button', { name: /Editar modelos/i });
    await expect(editBtn).toBeVisible();
    // Selecting the project may finish the app's pending revalidation on the
    // next task; settle that request before asserting modal behavior.
    await page.waitForTimeout(100);
    const catalogCallsBeforeEdit = catalogCall;
    await editBtn.click();
    expect(catalogCall).toBe(catalogCallsBeforeEdit);

    const editHeading = page.getByRole('heading', { name: /Editar Proyecto:/i });
    await expect(editHeading).toBeVisible();

    for (const roleLabel of [/Thinking/i, /Execution/i, /Review \(Revisión Independiente\)/i, /Fallback/i]) {
      const box = page.locator('app-model-combobox', { hasText: roleLabel }).getByRole('combobox');
      await box.click();
      const search = page.getByPlaceholder('Buscar por proveedor o modelo…');
      await search.fill('Mimo');
      await expect(page.getByRole('option', { name: /Mimo V2\.6 Flash Mopd/i })).toHaveCount(1);
      await search.fill('absent-model');
      await expect(page.getByRole('option')).toHaveCount(0);
      await page.keyboard.press('Escape');
    }

    // 2. Select MiMo for Independent Review, save, close/reopen Edit and verify persisted identity
    const reviewBox = page.locator('app-model-combobox', { hasText: /Review \(Revisión Independiente\)/i }).getByRole('combobox');
    await reviewBox.click();
    await page.getByPlaceholder('Buscar por proveedor o modelo…').fill('Mimo');
    await page.getByRole('option', { name: /Mimo V2\.6 Flash Mopd/i }).click();

    await page.getByRole('button', { name: /Guardar Cambios/i }).click();
    await expect(editHeading).toBeHidden({ timeout: 5000 });

    // Disable MiMo through the provider projection; the open modal is refreshed
    // from the persisted catalog, while opening the modal itself does not GET.
    includeMimo = false;
    await page.evaluate(() => {
      (window as any).__catalogTestEventSource.dispatch('projection.changed', { projection: 'providers' });
    });
    await expect.poll(() => catalogCall).toBeGreaterThan(catalogCallsBeforeEdit);
    const catalogCallsBeforeReopen = catalogCall;
    await page.getByText('E2E Test Project').first().click();
    await editBtn.click();
    expect(catalogCall).toBe(catalogCallsBeforeReopen);
    await expect(editHeading).toBeVisible();
    await expect(reviewBox).toContainText('openrouter/xiaomi/mimo-v2.6-flash-mopd');
    await reviewBox.click();
    await page.getByPlaceholder('Buscar por proveedor o modelo…').fill('Mimo');
    await expect(page.getByRole('option', { name: /Mimo V2\.6 Flash Mopd/i })).toHaveCount(0);
    await page.keyboard.press('Escape');
    await page.getByRole('button', { name: /Cancelar/i }).click();

    // 3. Re-enable MiMo through the provider projection and verify opening
    // creation does not start a second external discovery request.
    includeMimo = true;
    await page.evaluate(() => {
      (window as any).__catalogTestEventSource.dispatch('projection.changed', { projection: 'providers' });
    });
    await expect.poll(() => catalogCall).toBeGreaterThan(catalogCallsBeforeReopen);
    const catalogCallsBeforeCreate = catalogCall;
    await page.getByRole('button', { name: /\+.*Nuevo Proyecto/i }).click();
    expect(catalogCall).toBe(catalogCallsBeforeCreate);
    const createHeading = page.getByRole('heading', { name: /Registrar Nuevo Proyecto/i });
    await expect(createHeading).toBeVisible();
    const createFallbackBox = page.locator('app-model-combobox', { hasText: /Fallback/i }).getByRole('combobox');
    await createFallbackBox.click();
    await page.getByPlaceholder('Buscar por proveedor o modelo…').fill('Mimo');
    await page.getByRole('option', { name: /Mimo V2\.6 Flash Mopd/i }).click();
    await page.waitForTimeout(350);
    await expect(createFallbackBox).toContainText('Mimo V2.6 Flash Mopd');
  });
});
