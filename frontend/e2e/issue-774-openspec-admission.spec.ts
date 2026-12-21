import { expect, test } from '@playwright/test';

/**
 * Private Issue #774 proof. The disposable environment supplies two already
 * registered Brownfield fixtures; no fixture is created by this browser test.
 */
const legacyProject = process.env['ISSUE_774_LEGACY_PROJECT_ID'];
const noOpenSpecProject = process.env['ISSUE_774_NO_OPENSPEC_PROJECT_ID'];

test.describe('Issue 774 OpenSpec admission boundary', () => {
  test.skip(!legacyProject || !noOpenSpecProject, 'Issue #774 private fixture IDs are required');

  test('registers/list/details remain available and preparation has no execution side effects', async ({ page, request }) => {
    const projects = await request.get('/api/v1/projects');
    expect(projects.ok()).toBeTruthy();
    const listed = await projects.json();
    const ids = new Set(listed.map((project: { project_id: string }) => project.project_id));
    expect(ids.has(legacyProject!)).toBeTruthy();
    expect(ids.has(noOpenSpecProject!)).toBeTruthy();

    for (const projectId of [legacyProject!, noOpenSpecProject!]) {
      const detail = await request.get(`/api/v1/projects/${encodeURIComponent(projectId)}`);
      expect(detail.ok()).toBeTruthy();
      const payload = await detail.json();
      expect(payload.onboarding_checkpoint?.preparation).toBeTruthy();
      expect(payload.onboarding_status).not.toBe('PREPARED');
    }

    const pending = await request.post(
      `/api/v1/projects/${encodeURIComponent(noOpenSpecProject!)}/onboarding/openspec-preparation`,
      { data: { decision: 'pending' } },
    );
    expect(pending.ok()).toBeTruthy();
    const pendingPayload = await pending.json();
    expect(pendingPayload.effects).toEqual([]);

    await page.goto('/proyectos');
    await expect(page.getByText(/OpenSpec/i).first()).toBeVisible();
    await expect(page.getByRole('button', { name: /Dejar pendiente/i }).first()).toBeVisible();
  });
});
