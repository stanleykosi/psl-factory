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
      await expect(list.getByRole('link', { name: /Ojo Foods weekly report/ })).toContainText('One project · Updated 26 Nov 10:59 WAT');
      await expect(list.getByRole('link', { name: /Invoice for milestone 2/ })).toContainText('Working');
      await expect(list.getByRole('link', { name: /Bid cost question/ })).toContainText('Can’t answer');
      await expect(list.getByRole('link', { name: /Lagos rollout plan/ })).toContainText('No questions yet');
      await expect(list.getByText(/As of 26 Nov 10:00 WAT · 11 conversations loaded/)).toBeVisible();
      if (!phone) await clean(page);
      await list.getByRole('link', { name: /Ojo Foods weekly report/ }).click();
      await expect(page).toHaveURL(new RegExp(id(1)));
      await expect(page.getByText('The report is drafted and waiting for the PMO review.')).toBeVisible();
      await expect(page.getByText('2 images attached')).toBeVisible();
      const composer = await page.locator('.as__composer .cmp-composer__box').boundingBox();
      expect(composer).not.toBeNull();
      expect(composer!.y + composer!.height).toBeLessThanOrEqual(viewport.height - 10);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('rename, pin, archive and restore a conversation without changing its messages', async ({ page }) => {
      const writes = track(page);
      await page.goto('/assistant');
      await openList(page);
      const history = phone ? page.getByRole('dialog', { name: 'Earlier conversations' })
        : page.getByRole('complementary', { name: 'Conversations' });
      if (phone) await expect(history.getByRole('radio', { name: 'Recent' })).toBeFocused();
      const row = history.locator('.as-entry[data-conversation="' + id(1) + '"]');
      const options = row.getByRole('button', { name: /^Options for/ });
      const chooseHistory = async (name: string) => {
        await options.click();
        await history.getByRole('menuitem', { name, exact: true }).click();
      };
      await options.press('ArrowDown');
      await expect(history.getByRole('menuitem', { name: 'Rename' })).toBeFocused();
      await page.keyboard.press('Escape');
      await expect(options).toBeFocused();
      await chooseHistory('Rename');
      const dialog = page.getByRole('dialog', { name: 'Rename conversation' });
      const field = dialog.getByRole('textbox', { name: 'Conversation name' });
      await expect(field).toBeFocused();
      await field.press('Escape');
      await expect(dialog).toBeHidden();
      await expect(history).toBeVisible();
      await chooseHistory('Rename');
      await field.fill('Ojo Foods review');
      await dialog.getByRole('button', { name: 'Save name' }).click();
      await expect(row.getByRole('link')).toContainText('Ojo Foods review');
      await chooseHistory('Pin');
      await expect(row.getByText('Pinned', { exact: true })).toBeVisible();
      await chooseHistory('Archive');
      await expect(row).toHaveCount(0);
      await history.getByRole('radio', { name: 'Archived' }).click();
      await expect(row).toBeVisible();
      await expect(row.getByText('Pinned', { exact: true })).toHaveCount(0);
      await chooseHistory('Restore');
      await expect(history.getByText('No archived conversations.')).toBeVisible();
      await history.getByRole('radio', { name: 'Recent' }).click();
      await row.getByRole('link').click();
      await expect(page).toHaveURL(new RegExp(id(1)));
      await expect(page.getByText('The report is drafted and waiting for the PMO review.')).toBeVisible();
      expect(writes.map((write) => write.body.action)).toEqual(['rename', 'pin', 'archive', 'restore']);
      expect(writes.every((write) => write.path === '/api/v1/assistant/conversations/' + id(1) + '/organize')).toBe(true);
      expect(await noSideScroll(page)).toBe(true);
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
      const ring = page.locator('.as-agent--working');
      await page.emulateMedia({ reducedMotion: 'no-preference' });
      await expect.poll(() => ring.evaluate((node) => getComputedStyle(node, '::before').animationName)).toBe('psl-spin');
      await page.emulateMedia({ reducedMotion: 'reduce' });
      await expect.poll(() => ring.evaluate((node) => getComputedStyle(node, '::before').animationName)).toBe('none');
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
      await page.getByRole('button', { name: phone ? 'Sources' : 'Choose sources', exact: true }).click();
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

    test('a first dictated question can be corrected before sending it once', async ({ page }) => {
      // Stand in only for the browser's local recognizer. Never open a real microphone in CI.
      await page.addInitScript(() => {
        // Only this fake recognizer opts into the interactive browser path.
        Object.defineProperty(navigator, 'webdriver', { configurable: true, value: false });
        Object.defineProperty(navigator, 'userAgent', {
          configurable: true, value: navigator.userAgent.replace('HeadlessChrome/', 'Chrome/'),
        });
        class LocalSpeech {
          local = false;
          static async available({ processLocally }: { processLocally?: boolean }) {
            return processLocally ? 'available' : 'unavailable';
          }
          get processLocally() { return this.local; }
          set processLocally(value: boolean) { this.local = value; }
          onresult!: (event: { results: { 0: { transcript: string }; isFinal: boolean }[] }) => void;
          onend!: () => void;
          start() {
            if (!this.local) throw new Error('Speech must run on-device');
            this.onresult({ results: [{ 0: { transcript: 'Tell me about my project' }, isFinal: false }] });
          }
          stop() { this.onend(); }
          abort() { /* No actual audio in this test. */ }
        }
        Object.defineProperty(window, 'SpeechRecognition', { configurable: true, value: LocalSpeech });
      });
      const writes = track(page);
      await page.goto('/assistant?agent=tola');
      const box = page.getByRole('textbox', { name: 'Message Tola' });
      await page.getByRole('button', { name: 'Dictate message' }).click();
      await expect(box).toHaveValue('Tell me about my project');
      await expect(box).not.toBeEditable();
      await expect(page.getByText(/Enter to send/)).toBeHidden();
      await expect(page.getByRole('button', { name: 'Send', exact: true })).toHaveAttribute('aria-disabled', 'true');
      expect(writes).toHaveLength(0);
      expect(await noSideScroll(page)).toBe(true);
      await page.getByRole('button', { name: 'Stop dictation' }).click();
      await expect(box).toBeEditable();
      await box.fill('Tell me about the Ojo Foods project');
      expect(writes).toHaveLength(0);
      await page.getByRole('button', { name: 'Send', exact: true }).click();
      await expect(page).toHaveURL(/\/assistant\/[0-9a-f-]{36}$/);
      await expect(page.getByText('Here is what the records show for this project.')).toBeVisible();
      expect(writes).toHaveLength(1);
      const opening = new URL(page.url()).pathname.split('/').pop();
      expect(writes[0].path).toBe('/api/v1/assistant/conversations/' + opening + '/messages');
      expect(writes[0].body).toEqual({
        open_with: 'tola', text: 'Tell me about the Ojo Foods project',
        idempotency_key: expect.stringMatching(/^[0-9a-f-]{36}$/), source_keys: [], image_upload_ids: [],
      });
      expect(writes[0].body.idempotency_key).not.toBe(opening);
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

    test('New conversation opens in the current department without a project picker', async ({ page }) => {
      const writes = track(page);
      await page.goto('/assistant');
      const create = page.getByRole('button', { name: 'New conversation', exact: true });
      await expect(create).toHaveCount(1);
      await create.click();
      const sheet = page.getByRole('dialog', { name: 'New conversation' });
      await expect(sheet.getByRole('button', { name: 'Start conversation' })).toBeEnabled();
      await expect(sheet.getByRole('combobox', { name: 'Project' })).toHaveCount(0);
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
