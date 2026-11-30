import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

// F-110: the payroll run (SCR-59 part 1) on the live work item, on the live shapes (mock/payroll-run.mjs), at 1440 and 390.
// Fictional sample data only. The page draws the run, the two writes and the totals; it draws no decision, publish or withdraw.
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
  return { all: log, writes: () => log.filter((l) => l.method === 'POST') };
};
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
const clean = async (page: Page) => {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
};
// the decision, publish and follow-up controls are F-110B's (payroll-publish.mjs, e2e/payroll-run-publish.spec.ts)
const NEVER = /Needs you|Receipts 2 of 2|Written to HR records|Posted to the ledger|Gross pay|Merge rule|paid after leaving/;

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(label, () => {
    test.use({ viewport });

    test('7801: two input rows, the finding and Run combine; Run combine sends one request and the Combined block appears', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7801');
      await expect(main.getByText('SeamlessHR · version 1')).toBeVisible();
      await expect(main.getByText('142')).toBeVisible();
      await expect(main.getByText('2 held')).toBeVisible();
      await expect(main.getByText('Passed')).toBeVisible();
      await expect(main.getByText(/Both provider files are in/)).toBeVisible();
      await expect(main.getByText(NEVER)).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await main.getByRole('button', { name: 'Run combine' }).click();
      await expect(main.getByRole('heading', { name: 'Combined', exact: true })).toBeVisible();
      expect(t.writes().map((w) => [w.path, w.body])).toEqual([['/api/v1/work/7801/payroll-operations', { action: 'working', stage: 'combine', expected_revision: 8, case_revision: 41 }]]);
    });

    test('7803: the held notice, Run match off, and Confirm I received it sends the snapshot and proof, then Received', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7803');
      await expect(main.getByText('Matching can’t start.')).toBeVisible();
      await expect(main.getByRole('button', { name: 'Run match' })).toBeDisabled();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await main.getByRole('button', { name: 'Confirm I received it' }).click();
      await expect(main.getByText('Received').first()).toBeVisible();
      await expect(main.getByText('Matching can’t start.')).toHaveCount(0);
      expect(t.writes().map((w) => w.body)).toEqual([{ action: 'receive_hr', expected_revision: 8, case_revision: 41, snapshot_id: 303, evidence_id: 77 }]);
    });

    test('7813: two proofs are chosen between, none preselected', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/7813');
      await expect(main.getByRole('radio')).toHaveCount(2);
      await expect(main.getByRole('radio', { checked: true })).toHaveCount(0);
      await expect(main.getByRole('button', { name: 'Confirm I received it' })).toBeDisabled();
      await main.getByLabel(/version 2/).check();
      await expect(main.getByRole('button', { name: 'Confirm I received it' })).toBeEnabled();
      await clean(page);
    });

    test('7804: the four counts and no reason for the conflict', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/7804');
      await expect(main.getByText('136').first()).toBeVisible();
      await expect(main.getByText('Unmatched · ask HR').first()).toBeVisible();
      await expect(main.getByText(NEVER)).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('7805: the eligible total, four unit rows, version, own receipt; no split, no per-recipient rows', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/7805');
      await expect(main.getByText('NGN 99,200,000.00')).toBeVisible();
      for (const unit of ['Delivery', 'Design', 'Finance', 'Other']) await expect(main.getByText(unit, { exact: true })).toBeVisible();
      await expect(main.getByText('Version 1').first()).toBeVisible();
      await expect(main.getByText('None', { exact: true })).toBeVisible();
      await expect(main.getByText(/Unknown|Finance Lead|CEO/)).toHaveCount(0);
      await expect(main.getByText(NEVER)).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('7806 verified and 7807 cancelled: the verified tag and report; the earlier receipt and no corrected-run button', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/7806');
      await expect(main.getByText('NGN 99,200,000.00')).toBeVisible();
      await expect(page.locator('.work-state')).toHaveText(/Verified/);
      await expect(main.getByText(NEVER)).toHaveCount(0);
      await page.goto('/work/7807');
      await expect(main.getByText(/Totals version 1 were withdrawn/)).toBeVisible();
      await expect(main.getByText(/Receipt recorded/)).toBeVisible();
      await expect(main.getByRole('button', { name: 'Run combine' })).toHaveCount(0);
      await expect(main.getByText(NEVER)).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('7809 and 7810: one sentence, no names, values or ids; the page asks for no rows or totals', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      for (const id of [7809, 7810]) {
        await page.goto(`/work/${id}`);
        await expect(main.getByText('This record is unavailable.')).toBeVisible();
        await expect(main.getByText(/SeamlessHR|Pension|99,200|140/)).toHaveCount(0);
      }
      expect(t.all.filter((l) => /working-rows|reports|inputs/.test(l.path))).toEqual([]);
      await clean(page);
    });

    test('7812 (effect uncertain): every station button is off with the check-the-page line; nothing is sent', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7812');
      await expect(main.getByRole('button', { name: 'Run combine' })).toBeDisabled();
      await expect(main.getByText(/We couldn’t confirm that this ran/).first()).toBeVisible();
      expect(t.writes()).toEqual([]);
    });

    test('no row value reaches the page, storage or any URL', async ({ page }) => {
      const t = track(page);
      await page.goto('/work/7801');
      await expect(page.locator('main#main').getByText('142')).toBeVisible();
      const stored = await page.evaluate(() => JSON.stringify({ ...localStorage }) + JSON.stringify({ ...sessionStorage }));
      expect(stored).not.toMatch(/employee|777000/);
      expect(t.all.map((l) => l.path).join(' ')).not.toMatch(/employee|777000/);
    });
  });
}
