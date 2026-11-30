import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

// F-106: management accounts reviews, drafting, publishing, uncertain and verified (SCR-53) on the live shapes
// (mock/accounts-publish.mjs), at 1440 and 390. Sample data only. Nothing here sends a report or posts to the ledger.
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];

test.beforeEach(async ({ request }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
});

const track = (page: Page) => {
  const log: { path: string; body: Record<string, unknown> }[] = [];
  page.on('request', (r) => {
    if (!r.url().includes('/api/') || r.method() !== 'POST') return;
    log.push({ path: new URL(r.url()).pathname, body: JSON.parse(r.postData() || '{}') });
  });
  return log;
};
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
const clean = async (page: Page) => {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
};
const NEVER = /Revenue|Cost of sales|Unallocated|Send for output review|Ask Chidi|TEST TEMPLATE|posted to the ledger|Resend|Retry|Release invoice/i;

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(label, () => {
    test.use({ viewport });

    test('reviews: one row per subject, claim sends once, then the verdicts are drawn', async ({ page }) => {
      const log = track(page);
      await page.goto('/work/8501');
      const main = page.locator('main#main');
      await expect(main.getByRole('heading', { name: 'Reviews · one per part' })).toBeVisible();
      await expect(main.getByText('Mapping rule').first()).toBeVisible();
      await expect(main.getByText(/Reviewer/)).toHaveCount(0);
      await main.getByRole('button', { name: 'Take this review' }).click();
      await expect(main.getByRole('button', { name: 'Approve' })).toBeVisible();
      expect(log).toEqual([{ path: '/api/v1/tasks/8801/claim', body: { expected_revision: 3 } }]);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('reviews: the decision carries the evidence and the note; a task with no evidence cannot be decided', async ({ page }) => {
      const log = track(page);
      await page.goto('/work/8508');
      const main = page.locator('main#main');
      await expect(main.getByRole('button', { name: 'Approve' })).toBeVisible();
      await main.getByLabel(/^Note/).fill('Looks right');
      await main.getByRole('button', { name: 'Approve' }).click();
      await expect.poll(() => log.length).toBe(1);
      expect(log[0]).toEqual({ path: '/api/v1/tasks/8803/decision', body: { expected_revision: 3, verdict: 'approve', evidence_id: 301, note: 'Looks right' } });
      await page.goto('/work/8507');
      await expect(page.locator('main#main').getByText('No review evidence is available yet.').first()).toBeVisible();
      await expect(page.locator('main#main').getByRole('button', { name: 'Approve' })).toBeDisabled();
      expect(log).toHaveLength(1);
    });

    test('drafting: what is done, what is missing, and none of the unserved parts', async ({ page }) => {
      await page.goto('/work/8502');
      const main = page.locator('main#main');
      await expect(main.getByText('Needed before it can be published')).toBeVisible();
      await expect(main.getByText('Report template')).toBeVisible();
      await expect(main.getByText('Mapped accounts')).toBeVisible();
      expect(await main.innerText()).not.toMatch(NEVER);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('publishing: numbered deliveries with their raw status and a receipt count', async ({ page }) => {
      await page.goto('/work/8503');
      const main = page.locator('main#main');
      await expect(main.getByText('Who has it')).toBeVisible();
      await expect(main.getByText('Delivery 3')).toBeVisible();
      await expect(main.getByText('Receipts recorded')).toBeVisible();
      await expect(main.getByText('Not posted')).toBeVisible();
      expect(await main.innerText()).not.toMatch(NEVER);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('uncertain: no resend control; Check what happened is the page control and sends one reconcile', async ({ page }) => {
      const log = track(page);
      await page.goto('/work/8504');
      const main = page.locator('main#main');
      await expect(main.getByText('We don’t know if the report reached everyone.')).toBeVisible();
      expect(await main.innerText()).not.toMatch(NEVER);
      await main.getByRole('button', { name: 'Check what happened' }).click();
      await expect.poll(() => log.length).toBe(1);
      expect(log[0]).toEqual({ path: '/api/v1/work/8504/actions', body: { expected_revision: 3, action: 'reconcile' } });
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('verified: the facts and "Not posted"; a successor shows a read-only link', async ({ page }) => {
      await page.goto('/work/8505');
      const main = page.locator('main#main');
      await expect(main.getByText('Not done by this line')).toBeVisible();
      await expect(main.getByText('Not posted')).toBeVisible();
      expect(await main.innerText()).not.toMatch(NEVER);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await page.goto('/work/8508');
      await expect(page.locator('main#main').getByRole('link', { name: 'Replaced by a newer version' })).toHaveAttribute('href', '/work/8505');
    });

    test('a record that is not yours reads unavailable', async ({ page }) => {
      await page.goto('/work/8506');
      await expect(page.getByText('This record is unavailable.')).toBeVisible();
    });
  });
}
