import { test, expect } from '@playwright/test';
import { setupAuthSession, waitForAppMounted } from './helpers';

test.describe('Proyectos Modal Layout & Viewport-Aware Combobox', () => {
  async function setupMockRoutes(context: any) {
    await setupAuthSession(context);

    await context.route('**/api/v1/auth/me', async (route: any) => {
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

    await context.route(/\/api\/v1\/projects(\/.*)?(\?.*)?$/, async (route: any) => {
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
            display_name: body.display_name || 'E2E Test Project',
            status: 'PAUSED',
            repository: 'https://github.com/test/repo',
            base_branch: body.base_branch || 'main',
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

    const manyModels: Record<string, string[]> = {
      'deepseek/deepseek-flash': ['medium'],
      'openrouter/deepseek/deepseek-v4-flash': ['medium'],
      'openrouter/xiaomi/mimo-v2.6-flash-mopd': ['medium'],
      'openrouter/anthropic/claude-sonnet-5.6': ['medium'],
      'openrouter/google/gemini-4-neon': ['medium'],
      'openrouter/z-ai/glm-5.4': ['medium'],
      'openrouter/qwen/qwen3-coder': ['medium'],
      'openrouter/meta-llama/llama-4-maverick': ['medium'],
    };
    const modelRoutes: Record<string, string> = {
      'deepseek/deepseek-flash': 'deepseek_direct',
      'openrouter/deepseek/deepseek-v4-flash': 'openrouter',
      'openrouter/xiaomi/mimo-v2.6-flash-mopd': 'openrouter',
      'openrouter/anthropic/claude-sonnet-5.6': 'openrouter',
      'openrouter/google/gemini-4-neon': 'openrouter',
      'openrouter/z-ai/glm-5.4': 'openrouter',
      'openrouter/qwen/qwen3-coder': 'openrouter',
      'openrouter/meta-llama/llama-4-maverick': 'openrouter',
    };

    await context.route('**/api/v1/catalogs/agents*', async (route: any) => {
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
              models: manyModels,
              model_routes: modelRoutes,
            },
          ],
        }),
      });
    });
  }

  test('desktop modal is wide without clipping all 4 dropdowns and saves cleanly', async ({ context, page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await setupMockRoutes(context);

    await page.goto('/proyectos');
    await waitForAppMounted(page);

    await page.getByText('E2E Test Project').first().click();
    await page.getByRole('button', { name: /Editar Modelos/i }).click();

    const editHeading = page.getByRole('heading', { name: /Editar Proyecto:/i });
    await expect(editHeading).toBeVisible();

    const modalShell = page.locator('form').filter({ has: page.getByRole('button', { name: /Guardar Cambios/i }) }).locator('..');
    const shellBox = await modalShell.boundingBox();
    expect(shellBox).not.toBeNull();
    expect(shellBox!.width).toBeGreaterThanOrEqual(850);
    expect(shellBox!.height).toBeLessThanOrEqual(800);

    // No horizontal overflow
    const noHorizontalOverflow = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
    expect(noHorizontalOverflow).toBe(true);

    // Open all 4 role dropdowns and verify each listbox stays strictly inside the 1280x800 viewport
    for (const roleLabel of [/Thinking/i, /Execution/i, /Review \(Revisión Independiente\)/i, /Fallback/i]) {
      const box = page.locator('app-model-combobox', { hasText: roleLabel }).getByRole('combobox');
      await box.click();
      const listbox = page.getByRole('listbox');
      await expect(listbox).toBeVisible();
      const lbBox = await listbox.boundingBox();
      expect(lbBox).not.toBeNull();
      expect(lbBox!.x).toBeGreaterThanOrEqual(0);
      expect(lbBox!.y).toBeGreaterThanOrEqual(0);
      expect(lbBox!.x + lbBox!.width).toBeLessThanOrEqual(1280);
      expect(lbBox!.y + lbBox!.height).toBeLessThanOrEqual(800);
      expect(lbBox!.height).toBeGreaterThanOrEqual(150);

      if (roleLabel.source.includes('Fallback')) {
        await page.screenshot({ path: '/Users/silveriobernal/.gemini/antigravity-cli/brain/5956de5a-8acb-43aa-9e50-9043eddc56d0/scratch/modal-desktop-fallback-open.png' });
        await page.getByPlaceholder('Buscar por proveedor o modelo…').fill('Mimo');
        await page.getByRole('option', { name: /Mimo V2\.6 Flash Mopd/i }).click();
      } else {
        await page.keyboard.press('Escape');
      }
    }

    await page.getByRole('button', { name: /Guardar Cambios/i }).click();
    await expect(editHeading).toBeHidden({ timeout: 5000 });
  });

  test('narrow viewport (390x844) adapts without horizontal overflow and keeps Fallback dropdown in bounds', async ({ context, page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await setupMockRoutes(context);

    await page.goto('/proyectos');
    await waitForAppMounted(page);

    await page.getByText('E2E Test Project').first().click();
    await page.getByRole('button', { name: /Editar Modelos/i }).click();

    const editHeading = page.getByRole('heading', { name: /Editar Proyecto:/i });
    await expect(editHeading).toBeVisible();

    const noHorizontalOverflow = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
    expect(noHorizontalOverflow).toBe(true);

    const fallbackBox = page.locator('app-model-combobox', { hasText: /Fallback/i }).getByRole('combobox');
    await fallbackBox.scrollIntoViewIfNeeded();
    await fallbackBox.click();

    const listbox = page.getByRole('listbox');
    await expect(listbox).toBeVisible();
    const lbBox = await listbox.boundingBox();
    expect(lbBox).not.toBeNull();
    expect(lbBox!.x).toBeGreaterThanOrEqual(0);
    expect(lbBox!.y).toBeGreaterThanOrEqual(0);
    expect(lbBox!.x + lbBox!.width).toBeLessThanOrEqual(390);
    expect(lbBox!.y + lbBox!.height).toBeLessThanOrEqual(844);

    await page.screenshot({ path: '/Users/silveriobernal/.gemini/antigravity-cli/brain/5956de5a-8acb-43aa-9e50-9043eddc56d0/scratch/modal-narrow-fallback-open.png' });

    await page.getByPlaceholder('Buscar por proveedor o modelo…').fill('Mimo');
    await page.getByRole('option', { name: /Mimo V2\.6 Flash Mopd/i }).click();
    await page.getByRole('button', { name: /Guardar Cambios/i }).click();
    await expect(editHeading).toBeHidden({ timeout: 5000 });
  });
});
