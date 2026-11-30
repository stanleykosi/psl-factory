import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

// F-111B: the issue page's writes (SCR-30 part 2) on the live shapes (mock/issue-updates-live.mjs), at 1440 and 390. Sample data only.
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];

test.beforeEach(async ({ request }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
});

const track = (page: Page) => {
  const log: { method: string; path: string; body: Record<string, unknown> }[] = [];
  page.on('request', (r) => {
    if (r.url().includes('/api/')) log.push({ method: r.method(), path: new URL(r.url()).pathname, body: r.method() === 'POST' ? JSON.parse(r.postData() ?? '{}') : {} });
  });
  return { all: log, writes: () => log.filter((l) => l.method === 'POST'), reads: (part: string) => log.filter((l) => l.method === 'GET' && l.path.endsWith(part)) };
};
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
const clean = async (page: Page) => {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
};
const scenario = (page: Page, value: string) => page.context().addCookies([{ name: 'psl_mock_scenario', value, domain: 'localhost', path: '/' }]);
const pick = async (scope: ReturnType<Page['locator']>, page: Page, label: string, option: string) => {
  await scope.getByRole('combobox', { name: label }).click();
  await page.getByRole('option', { name: option, exact: true }).click();
};
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const caseOf = (id: number) => `00000000-0000-4000-8000-00000000${id}`;

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(label, () => {
    test.use({ viewport });

    test('7901 update: one POST with the contract body, the page shows the re-read, team-replies never called', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7901');
      const form = main.getByRole('region', { name: 'Post an update' });
      await expect(form).toBeVisible();
      await expect(main.getByRole('region', { name: 'Record the owner’s reply' })).toHaveCount(0);
      await expect(page.locator('input[type=file]')).toHaveCount(0);
      const post = form.getByRole('button', { name: 'Post update' });
      await expect(post).toBeDisabled();
      await expect(form.getByText('Choose the type of update.')).toBeVisible();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      expect(t.writes()).toEqual([]);
      await pick(form, page, 'Update type', 'Progress update');
      await form.getByLabel('Update', { exact: true }).fill('Fix verified on 2 of 3 models');
      await form.getByLabel('Next action').fill('Test the third model');
      await expect(post).toBeDisabled();
      await pick(form, page, 'Proof', 'Document · version 1');
      await post.dblclick();
      await expect(main.getByText('Test the third model').first()).toBeVisible();
      expect(t.writes()).toHaveLength(1);
      expect(t.writes()[0].path).toBe('/api/v1/work/7901/issue-followup');
      expect(t.writes()[0].body).toEqual({ action: 'respond', operation: 'progress', note: 'Fix verified on 2 of 3 models', next_action: 'Test the third model', evidence_id: 41, task_id: 88, task_revision: 3, expected_revision: 3, case_revision: 57, team_reply: null });
      expect(t.all.some((l) => l.path.endsWith('/team-replies'))).toBe(false);
      await expect(form.getByLabel('Update', { exact: true })).toHaveValue('');
    });

    test('7902 reply: the reply route, a uuid, assignment 7, nothing to issue-followup', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7902');
      const form = main.getByRole('region', { name: 'Record the owner’s reply' });
      await expect(form).toBeVisible();
      await expect(main.getByRole('region', { name: 'Post an update' })).toHaveCount(0);
      await pick(form, page, 'Update type', 'Started');
      await form.getByLabel('Update', { exact: true }).fill('They started');
      await form.getByLabel('Who replied').fill('Ife Ade');
      await pick(form, page, 'How they replied', 'Email');
      await form.getByLabel('Source reference').fill('mail 12');
      await pick(form, page, 'Proof', 'Support message · version 2');
      await form.getByRole('button', { name: 'Record the reply' }).click();
      await expect(form.getByLabel('Who replied')).toHaveValue('');
      expect(t.writes()).toHaveLength(1);
      const w = t.writes()[0];
      expect(w.path).toMatch(new RegExp(`^/api/v1/projects/(P-7902|${caseOf(7902)})/issues/\\d+/team-replies$`));
      expect(w.body).toMatchObject({ case_revision: 57, assignment_id: 7, channel: 'email', source_ref: 'mail 12', party: 'Ife Ade', responded_at: null, evidence_id: 42, operation: 'start' });
      expect(w.body.operation_key).toMatch(UUID);
      expect(t.writes().some((l) => l.path.endsWith('/issue-followup'))).toBe(false);
    });

    test('7903 set an owner: the register is read only when opened; the owner changes only after the re-read', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7903');
      const form = main.getByRole('region', { name: 'Set an owner' });
      await expect(form).toBeVisible();
      expect(t.all.filter((l) => /\/issues$/.test(l.path))).toEqual([]);
      await expect(main.getByText('Owner', { exact: true })).toHaveCount(0);
      await form.getByRole('button', { name: 'Set an owner' }).click();
      await expect(form.getByRole('combobox', { name: 'Follow-up coordinator' })).toBeEnabled();
      expect(t.all.filter((l) => /\/issues$/.test(l.path))).toHaveLength(1);
      await expect(form.getByText(/External|team/i)).toHaveCount(0);
      await form.getByRole('combobox', { name: 'Follow-up coordinator' }).click();
      await expect(page.getByRole('option', { name: 'Ada Okafor' })).toBeVisible();
      await expect(page.getByRole('option', { name: 'Tunde Bello' })).toBeVisible();
      await page.getByRole('option', { name: 'Ada Okafor' }).click();
      await form.getByLabel('Reason').fill('Ada owns the export service');
      await pick(form, page, 'Proof', 'Document · version 1');
      expect(t.writes()).toEqual([]);
      await form.getByRole('button', { name: 'Set the owner' }).click();
      await expect(main.getByText('Ada Okafor').first()).toBeVisible();
      expect(t.writes()).toHaveLength(1);
      expect(t.writes()[0].body).toMatchObject({ mode: 'internal', recorder_id: 4, evidence_id: 41, work_id: 7903, case_revision: 57, team_key: '', recorder_role: '' });
    });

    test('message steps by structure, and no write on load', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      const names = (id: number) => page.goto(`/work/${id}`).then(() => main.getByRole('region', { name: 'Message the owner' }));
      const buttons = async (id: number) => {
        const panel = await names(id);
        await expect(panel).toBeVisible();
        return panel.getByRole('button');
      };
      await expect(await buttons(7904)).toHaveText(['Prepare a message']);
      await expect(await buttons(7905)).toHaveText(['Edit draft', 'Approve', 'Return', 'Reject']);
      await expect(await buttons(7906)).toHaveText(['Send to the owner']);
      await expect(await buttons(7907)).toHaveText(['Check what happened', 'Begin recording by hand', 'Cancel the send']);
      await expect(main.getByText('No receipt yet').first()).toBeVisible();
      await expect(main.getByText('Delivered')).toHaveCount(0);
      await expect(await buttons(7908)).toHaveText(['Prepare a message']);
      await expect(main.getByText('Delivered', { exact: true })).toBeVisible();
      await page.goto('/work/7909');
      await expect(main.getByRole('region', { name: 'Message the owner' })).toHaveCount(0);
      await expect(main.getByRole('button', { name: /Post update|Record the reply|Set an owner/ })).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      expect(t.writes()).toEqual([]);
    });

    test('7906 release: needs a role and a channel, one press sends one request, says waiting for the receipt, then Check what happened', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7906');
      const panel = main.getByRole('region', { name: 'Message the owner' });
      const send = panel.getByRole('button', { name: 'Send to the owner' });
      await expect(send).toBeDisabled();
      await pick(panel, page, 'Acting as', 'PMO Lead');
      await expect(send).toBeDisabled();
      await pick(panel, page, 'Send it by', 'Email');
      await send.dblclick();
      await expect(panel.getByRole('button', { name: 'Check what happened' })).toBeVisible();
      await expect(page.getByText('Sent. Waiting for the receipt')).toBeVisible();
      expect(t.writes()).toHaveLength(1);
      expect(t.writes()[0].body).toEqual({ action: 'release', case_revision: 57, review_id: 3, role: 'PMO Lead', channel: 'email', not_before: null });
      await expect(panel.getByText('Delivered')).toHaveCount(0);
      await pick(panel, page, 'Acting as', 'PMO Lead');
      await panel.getByRole('button', { name: 'Check what happened' }).click();
      await expect(panel.getByText('Delivered', { exact: true })).toBeVisible();
    });

    test('7906 release with a lost answer that changed nothing: locked, no second release, a reload unlocks', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7906');
      const panel = main.getByRole('region', { name: 'Message the owner' });
      await pick(panel, page, 'Acting as', 'PMO Lead');
      await pick(panel, page, 'Send it by', 'Email');
      await scenario(page, 'wdrop0');
      await panel.getByRole('button', { name: 'Send to the owner' }).click();
      await expect(panel.getByText('We couldn’t confirm that this happened. Check what happened before trying again.')).toBeVisible();
      await expect(panel.getByRole('button', { name: 'Send to the owner' })).toHaveCount(0);
      await scenario(page, '');
      await page.waitForTimeout(500);
      await expect(panel.getByRole('button', { name: 'Send to the owner' })).toHaveCount(0);
      expect(t.writes()).toHaveLength(1);
      await page.reload();
      await expect(main.getByRole('region', { name: 'Message the owner' }).getByRole('button', { name: 'Send to the owner' })).toBeVisible();
      expect(t.writes()).toHaveLength(1);
    });

    test('7906 release with a lost answer that did send: the re-read offers Check what happened and never a second release', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7906');
      const panel = main.getByRole('region', { name: 'Message the owner' });
      await pick(panel, page, 'Acting as', 'PMO Lead');
      await pick(panel, page, 'Send it by', 'Email');
      await scenario(page, 'wdrop');
      await panel.getByRole('button', { name: 'Send to the owner' }).click();
      await expect(panel.getByRole('button', { name: 'Check what happened' })).toBeVisible();
      await expect(panel.getByRole('button', { name: 'Send to the owner' })).toHaveCount(0);
      expect(t.writes()).toHaveLength(1);
    });

    test('errors: 409 re-reads without repeating, 422 shows the server words, 403 says you can’t', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7906');
      const panel = main.getByRole('region', { name: 'Message the owner' });
      await pick(panel, page, 'Acting as', 'PMO Lead');
      await pick(panel, page, 'Send it by', 'Email');
      await scenario(page, 'w403');
      await panel.getByRole('button', { name: 'Send to the owner' }).click();
      await expect(main.getByText('You can’t do this.')).toBeVisible();
      await expect(main.getByText('Only the PMO Lead can do this.')).toBeVisible();
      await scenario(page, 'w409');
      await panel.getByRole('button', { name: 'Send to the owner' }).click();
      await expect(main.getByText(/This changed while you were working/)).toBeVisible();
      await scenario(page, 'w422');
      await panel.getByRole('button', { name: 'Send to the owner' }).click();
      await expect(main.getByText('The request was not accepted.')).toBeVisible();
      expect(t.writes()).toHaveLength(3);
    });
  });
}
