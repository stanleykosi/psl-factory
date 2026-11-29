import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

// F-107: BU totals (SCR-57 part 1) on the live work item, on the live shapes (mock/work-bu.mjs), at 1440 and 390. Sample data only.
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
const CANARY = /CANARY|staff_count|employee_id|legal_staff|recipient_count|min_group_size/;

test.beforeEach(async ({ request, context }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
  await context.clearCookies();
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
const scenario = (page: Page, value: string) => page.context().addCookies([{ name: 'psl_mock_scenario', value, url: 'http://localhost' }]);

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(label, () => {
    test.use({ viewport });

    test('7601: source and rule review; buttons off until evidence is chosen; one review is sent', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7601');
      await expect(main.getByText(/^Payroll staff match/)).toBeVisible();
      await expect(main.getByText('PAY-MATCH-0210')).toBeVisible();
      await expect(main.getByText('Exception rule')).toHaveCount(3); // two inputs rows and the decision row
      await expect(main.getByText('Needs you')).toHaveCount(3);
      await expect(main.getByText('Approve the payroll staff match as this run’s source.')).toBeVisible();
      await expect(main.getByText('You see counts only, never individual pay.')).toBeVisible();
      await expect(main.getByRole('button', { name: 'Reject' })).toHaveCount(0);
      await expect(main.getByText(/Note|FROM|Bisi/)).toHaveCount(0);
      await expect(main.getByRole('radio')).toHaveCount(1);
      await expect(main.getByRole('radio', { checked: true })).toHaveCount(0);
      const approve = main.getByRole('group', { name: 'Source' }).getByRole('button', { name: 'Approve' });
      await expect(approve).toBeDisabled();
      await expect(main.getByText('Choose the evidence this decision rests on.')).toBeVisible();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      expect(t.writes()).toEqual([]);
      await main.getByRole('radio').check();
      await approve.click();
      await expect(main.getByText('Recorded: Approved')).toBeVisible();
      expect(t.writes()).toHaveLength(1);
      const [w] = t.writes();
      expect(w.path).toBe('/api/v1/work/7601/reviews');
      expect(w.body).toMatchObject({ kind: 'business_unit', work_id: 7601, purpose: 'source', verdict: 'approve', evidence_id: 31, expected_revision: 8, case_revision: 41 });
      expect(typeof w.body.operation_key).toBe('string');
      expect(t.all.filter((l) => /payroll/.test(l.path))).toEqual([]);
    });

    test('7601: Return sends return', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7601');
      await main.getByRole('radio').check();
      await main.getByRole('group', { name: 'Exception rule' }).getByRole('button', { name: 'Return' }).click();
      await expect(main.getByText('Recorded: Returned')).toBeVisible();
      expect(t.writes()[0].body).toMatchObject({ purpose: 'rule', verdict: 'return' });
    });

    test('7610: no proofs: both buttons stay off with the reason written', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/7610');
      await expect(main.getByText('No evidence is available to attach to a decision.')).toBeVisible();
      await expect(main.getByRole('radio')).toHaveCount(0);
      await expect(main.getByRole('button', { name: 'Approve' })).toBeDisabled();
      await expect(main.getByRole('button', { name: 'Return' })).toBeDisabled();
    });

    test('7602: investigating shows the stage only, no buttons', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7602');
      await expect(main.getByText('Calculating')).toBeVisible();
      await expect(main.getByText(/136|6 business units|1 BU below|step 2 of 3|Started 09:30|Ask Chidi/)).toHaveCount(0);
      await expect(main.getByRole('button', { name: /Approve|Return|Withdraw|Publish/ })).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      expect(t.writes()).toEqual([]);
    });

    test('7603: held shows the headline and the served finding as the one reason; no totals, no Approve', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/7603');
      await expect(main.getByText('Publishing is blocked by small-group protection.')).toBeVisible();
      await expect(main.getByText('Publishing is held until a Finance Lead sets the disclosure rule.')).toHaveCount(1);
      await expect(main.getByText('Blocks publishing')).toBeVisible();
      await expect(main.getByText(/Legal|people|minimum/)).toHaveCount(0);
      await expect(main.getByRole('table')).toHaveCount(0);
      await expect(main.getByRole('button', { name: /Approve|Publish/ })).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('7607: held with no finding shows Held and no reason', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/7607');
      await expect(main.getByText('Publishing is blocked by small-group protection.')).toBeVisible();
      await expect(main.getByText('Held', { exact: true }).first()).toBeVisible();
      await expect(main.getByText('Hold reasons')).toHaveCount(0);
      await expect(main.getByText(/Legal|people|minimum/)).toHaveCount(0);
    });

    test('7604: result review shows served totals, no total row, no Publish; approve, return and withdraw post their verdicts', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7604');
      const table = main.getByRole('table');
      await expect(table).toBeVisible();
      await expect(main.getByRole('heading', { name: 'Totals · aggregates only' })).toBeVisible();
      await expect(main.getByText('2026-10')).toBeVisible();
      for (const unit of ['Consulting', 'Delivery', 'Support']) await expect(table.getByText(unit, { exact: true })).toBeVisible();
      await expect(table.getByText(/4,200,000\.00/)).toBeVisible();
      await expect(table.getByRole('row')).toHaveCount(4); // header and three served rows: no total row
      await expect(main.getByText('%')).toHaveCount(0);
      await expect(table.getByText(/^Total/i)).toHaveCount(0);
      await expect(table.getByRole('columnheader', { name: /^Staff$|count/i })).toHaveCount(0);
      await expect(main.getByText('A historical review is added if this replaces a period already published')).toBeVisible();
      await expect(main.getByRole('button', { name: /Publish/ })).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await main.getByRole('radio').check();
      await main.getByRole('group', { name: 'Staff totals' }).getByRole('button', { name: 'Approve' }).click();
      await expect(main.getByText('Recorded: Approved')).toBeVisible();
      await main.getByRole('radio').check();
      await main.getByRole('group', { name: 'Historical review' }).getByRole('button', { name: 'Withdraw approval' }).click();
      await expect(main.getByText('Recorded: Withdrawn')).toBeVisible();
      expect(t.writes().map((w) => w.body.verdict)).toEqual(['approve', 'revoke']);
    });

    test('7604: Return posts return', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7604');
      await main.getByRole('radio').check();
      await main.getByRole('group', { name: 'Staff totals' }).getByRole('button', { name: 'Return' }).click();
      await expect(main.getByText('Recorded: Returned')).toBeVisible();
      expect(t.writes()[0].body).toMatchObject({ purpose: 'staff', verdict: 'return' });
    });

    test('7605: an unknown amount reads Unknown, and no Staff count column exists', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/7605');
      const row = main.getByRole('row', { name: /Delivery/ });
      await expect(row.getByText('Unknown')).toBeVisible();
      await expect(row).not.toContainText(/0\.00|\b0\b|—|-$/);
      await expect(main.getByRole('columnheader')).toHaveCount(2);
    });

    test('7606: a recipient sees the reduced view; no intake read, no controls', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7606');
      await expect(main.getByText('Your copy of the BU totals')).toBeVisible();
      await expect(main.getByText('Approved aggregate for October.')).toBeVisible();
      await expect(main.getByText('Consulting', { exact: true })).toBeVisible();
      await expect(main.getByText(/Inputs|Hold reasons|Evidence/)).toHaveCount(0);
      await expect(main.getByRole('button')).toHaveCount(0);
      expect(t.all.filter((l) => /business-unit-intake/.test(l.path))).toEqual([]);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('disclosure: no canary key or value reaches the page, and loading sends no write', async ({ page }) => {
      for (const id of [7601, 7602, 7603, 7604, 7605, 7606, 7607]) {
        const t = track(page);
        await page.goto(`/work/${id}`);
        await expect(page.locator('main#main h1')).toBeVisible();
        await page.waitForLoadState('networkidle');
        expect(await page.evaluate(() => document.body.innerHTML)).not.toMatch(CANARY);
        expect(t.writes()).toEqual([]);
        expect(t.all.filter((l) => /\/payroll|working-rows/.test(l.path))).toEqual([]);
      }
    });

    test('7608 and 7609 draw the same words; the Inputs rows hold no link', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/7608');
      await expect(main.getByText('This record is unavailable.').first()).toBeVisible();
      const same = async () => (await main.innerText()).replace(/WORK 76\d\d/i, 'WORK');
      const a = await same();
      await page.goto('/work/7609');
      await expect(main.getByText('This record is unavailable.').first()).toBeVisible();
      expect(await same()).toBe(a);
      await page.goto('/work/7601');
      await expect(main.getByRole('heading', { name: 'Inputs' })).toBeVisible();
      await expect(main.locator('section', { has: page.getByRole('heading', { name: 'Inputs' }) }).getByRole('link')).toHaveCount(0);
    });

    test('a failed intake read leaves the panel and the controls, with rows by kind only', async ({ page }) => {
      const main = page.locator('main#main');
      await scenario(page, 'intake_fail');
      await page.goto('/work/7601');
      await expect(main.getByText(/^Payroll staff match/)).toBeVisible();
      await expect(main.getByText('PAY-MATCH-0210')).toHaveCount(0);
      await expect(main.getByRole('radio')).toHaveCount(1);
      await expect(main.getByRole('button', { name: 'Approve' }).first()).toBeDisabled();
    });

    test('stale: a 409 re-reads, shows the server message and does not resend; a second press sends a new key', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await scenario(page, 'stale');
      await page.goto('/work/7601');
      await main.getByRole('radio').check();
      const approve = main.getByRole('group', { name: 'Source' }).getByRole('button', { name: 'Approve' });
      await approve.click();
      await expect(main.getByText('Someone changed this since you opened it.')).toBeVisible();
      expect(t.writes()).toHaveLength(1);
      await main.getByRole('radio').check();
      await approve.click();
      await expect.poll(() => t.writes().length).toBe(2);
      expect(t.writes()[1].body.operation_key).not.toBe(t.writes()[0].body.operation_key);
    });

    test('a dropped answer locks the buttons and says it could not confirm; nothing is resent', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await scenario(page, 'drop');
      await page.goto('/work/7601');
      await main.getByRole('radio').check();
      await main.getByRole('group', { name: 'Source' }).getByRole('button', { name: 'Approve' }).click();
      await expect(main.getByText('We couldn’t confirm that this happened. Check the page before trying again.')).toBeVisible();
      expect(t.writes()).toHaveLength(1);
    });

    test('invalid: a 422 shows the server message and its field', async ({ page }) => {
      const main = page.locator('main#main');
      await scenario(page, 'invalid');
      await page.goto('/work/7601');
      await main.getByRole('radio').check();
      await main.getByRole('group', { name: 'Source' }).getByRole('button', { name: 'Approve' }).click();
      await expect(main.getByText('The request was not accepted.')).toBeVisible();
      await expect(main.getByText('Choose evidence this reviewer may use.')).toBeVisible();
    });
  });
}
