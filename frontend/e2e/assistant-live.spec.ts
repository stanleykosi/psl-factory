import AxeBuilder from '@axe-core/playwright';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';

import { choose } from './controls';

// F-66: the assistant (SCR-05) on the live shapes (mock/assistant-live.mjs), at 1440 and 390. Sample data only.
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
const id = (n: number) => `96000000-0000-4000-8000-0000000096${String(n).padStart(2, '0')}`;

test.beforeEach(async ({ request, context }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
  await context.addCookies([{ name: 'psl_mock_persona', value: 'pm', domain: 'localhost', path: '/' }]);
});

const scenario = (context: BrowserContext, value: string) => context.addCookies([{ name: 'psl_mock_scenario', value, domain: 'localhost', path: '/' }]);
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
const clean = async (page: Page) => {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
};
const track = (page: Page) => {
  const writes: { path: string; body: Record<string, unknown> }[] = [];
  page.on('request', (r) => {
    if (r.method() === 'POST' && r.url().includes('/api/v1/assistant/')) writes.push({ path: new URL(r.url()).pathname, body: r.postDataJSON() as Record<string, unknown> });
  });
  return writes;
};

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(label, () => {
    test.use({ viewport });
    const phone = viewport.width < 720;
    const openList = async (page: Page) => {
      if (phone) await page.getByRole('button', { name: /earlier/ }).click();
    };

    test('the list: title, scope, time, badges, coverage; a row opens its thread', async ({ page }) => {
      await page.goto('/assistant');
      await openList(page);
      const list = phone ? page.getByRole('dialog') : page.getByRole('complementary', { name: 'Conversations' });
      await expect(list.getByRole('link', { name: /Ojo Foods weekly report/ })).toContainText('Project · Updated 26 Nov 10:59 WAT');
      await expect(list.getByRole('link', { name: /Invoice for milestone 2/ })).toContainText('Working');
      await expect(list.getByRole('link', { name: /Bid cost question/ })).toContainText('Can’t answer');
      await expect(list.getByRole('link', { name: /Lagos rollout plan/ })).toContainText('No questions yet');
      await expect(list.getByText(/As of 26 Nov 10:00 WAT · 11 conversations loaded/)).toBeVisible();
      if (!phone) await clean(page);
      await list.getByRole('link', { name: /Ojo Foods weekly report/ }).click();
      await expect(page).toHaveURL(new RegExp(id(1)));
      await expect(page.getByText('The report is drafted and waiting for the PMO review.')).toBeVisible();
      await expect(page.getByText('2 images attached')).toBeVisible();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('held, working and queued cards say what the records give and nothing more', async ({ page }) => {
      await page.goto(`/assistant/${id(4)}`);
      await expect(page.getByText('I couldn’t complete this. Try again, or check that you still have access to this project.')).toBeVisible();
      await expect(page.getByText('internal text that is never shown')).toHaveCount(0);
      await expect(page.getByRole('button', { name: 'Ask a different question' })).toBeVisible();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await page.goto(`/assistant/${id(2)}`);
      await expect(page.getByText('Started 26 Nov 10:00 WAT')).toBeVisible();
      await page.goto(`/assistant/${id(9)}`);
      await expect(page.getByText('Waiting to start. Asked at 26 Nov 10:00 WAT')).toBeVisible();
      await expect(page.getByText('Waiting for the current answer before the next question.')).toBeVisible();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('ask a question with a source: Sending, working, then the answer; the request carries the key and source key', async ({ page }) => {
      const writes = track(page);
      await page.goto(`/assistant/${id(11)}`);
      await page.getByRole('button', { name: 'Which milestones are late?' }).click();
      await page.getByRole('button', { name: /sources/i }).click();
      await page.getByRole('checkbox', { name: 'Workspace' }).check();
      await page.keyboard.press('Escape');
      await page.getByRole('button', { name: 'Send' }).click();
      await expect(page.getByText('Here is what the records show for this project.')).toBeVisible({ timeout: 20_000 });
      expect(writes).toHaveLength(1);
      expect(writes[0].body).toMatchObject({ text: 'Which milestones are late?', source_keys: ['k'.repeat(63) + 'a'], image_upload_ids: [] });
      expect(writes[0].body.idempotency_key).toMatch(/^[0-9a-f-]{36}$/);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('the assistant not being set up reads plainly and the question stays', async ({ page, context }) => {
      await scenario(context, 'unset');
      await page.goto(`/assistant/${id(11)}`);
      await page.getByRole('textbox', { name: /Message/ }).fill('Hello there');
      await page.getByRole('button', { name: 'Send' }).click();
      await expect(page.getByText('The assistant isn’t set up yet.')).toBeVisible();
      await expect(page.getByRole('textbox', { name: /Message/ })).toHaveValue('Hello there');
      await expect(page.getByText(/configured model|OPENROUTER/i)).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('the draft: save, then start; the work item link appears only after the re-read', async ({ page }) => {
      const writes = track(page);
      await page.goto(`/assistant/${id(5)}`);
      const draft = page.getByRole('region', { name: 'Draft' });
      await draft.getByRole('textbox', { name: 'Work reference' }).fill('PLAN-7');
      await choose(draft, 'Planning packet', 'Planning packet v3');
      await expect(draft.getByRole('button', { name: 'Start work' })).toBeDisabled();
      await draft.getByRole('button', { name: 'Save draft' }).click();
      await expect(draft.getByRole('button', { name: 'Start work' })).toBeEnabled();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await draft.getByRole('button', { name: 'Start work' }).click();
      await expect(page.getByRole('link', { name: 'Open the work item' })).toHaveAttribute('href', '/work/9601');
      expect(writes.map((w) => w.path.split('/').pop())).toEqual(['draft', 'start']);
      expect(writes[1].body).toMatchObject({ draft_version: 1, draft: { reference: 'PLAN-7', packet: 9650 } });
    });

    test('New conversation: a project is needed; department sends the anchor project; the thread opens', async ({ page }) => {
      const writes = track(page);
      await page.goto('/assistant');
      await page.getByRole('button', { name: 'New conversation' }).first().click();
      const sheet = page.getByRole('dialog', { name: 'New conversation' });
      await expect(sheet.getByRole('button', { name: 'Start conversation' })).toBeDisabled();
      await expect(sheet.getByText('Choose a project first.')).toBeVisible();
      await choose(sheet, 'Project', 'Ojo Foods · ordering app');
      await sheet.getByRole('checkbox', { name: /Whole department/ }).check();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await sheet.getByRole('button', { name: 'Start conversation' }).click();
      await expect(page).toHaveURL(/\/assistant\/96000000-/);
      expect(writes).toHaveLength(1);
      expect(writes[0].body).toMatchObject({ scope: 'department', agent: expect.any(String) });
      await expect(page.getByText('No questions yet. Ask below.')).toBeVisible();
    });
  });
}
