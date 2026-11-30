import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

// F-110B: the payroll run's decisions and follow-up (SCR-59 part 2) on the live work item, on the live shapes (mock/payroll-publish.mjs),
// at 1440 and 390. Fictional sample data only. Review and withdraw stay off: no read supplies an evidence id.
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
  return { writes: () => log.filter((l) => l.method === 'POST') };
};
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
const clean = async (page: Page) => {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
};

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(label, () => {
    test.use({ viewport });

    test('9401: review cards are off with their reason; nothing is written on load', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/9401');
      await expect(main.getByRole('button', { name: 'Approve' }).first()).toBeDisabled();
      await expect(main.getByText('No review evidence is available yet.').first()).toBeVisible();
      await expect(main.getByText(/Totals · version/)).toHaveCount(0);
      expect(t.writes()).toEqual([]);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('9404: Publish totals asks, sends the three members once, and the totals come from the re-read', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/9404');
      await expect(main.getByText(/Totals · version/)).toHaveCount(0);
      await main.getByRole('button', { name: 'Publish totals' }).click();
      await expect(main.getByText('Publish these totals to the people named in the run.')).toBeVisible();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await main.getByRole('button', { name: 'Publish now' }).click();
      await expect(main.getByText('NGN 99,200,000.00')).toBeVisible();
      expect(t.writes().map((w) => [w.path, w.body])).toEqual([['/api/v1/work/9404/payroll-operations', { action: 'publish', expected_revision: 8, case_revision: 41 }]]);
    });

    test('9405: the totals, four unit rows and version; Withdraw is off; Replace sends a successor with a null snapshot', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/9405');
      await expect(main.getByText('NGN 99,200,000.00')).toBeVisible();
      for (const unit of ['Delivery', 'Design', 'Finance', 'Other']) await expect(main.getByText(unit, { exact: true })).toBeVisible();
      await expect(main.getByText('Version 1').first()).toBeVisible();
      await expect(main.getByText(/Unknown|Not matched/)).toHaveCount(0);
      await expect(main.getByRole('button', { name: 'Withdraw totals' })).toBeDisabled();
      await expect(main.getByText('No evidence is available yet to withdraw these totals.')).toBeVisible();
      expect(await noSideScroll(page)).toBe(true);
      await main.getByRole('button', { name: 'Replace these totals' }).click();
      await main.getByRole('combobox', { name: 'Request' }).click();
      await page.getByRole('option', { name: /PAY-2026-09/ }).click();
      await main.getByRole('combobox', { name: 'HR staff snapshot' }).click();
      await page.getByRole('option', { name: 'No snapshot' }).click();
      await main.getByLabel('Why they are replaced').fill('The match changed.');
      await clean(page);
      await main.getByRole('button', { name: 'Replace with a new run' }).click();
      await expect(main.getByText('A new run starts from its inputs.')).toBeVisible();
      expect(t.writes().map((w) => w.body)).toEqual([{ action: 'successor', expected_revision: 8, case_revision: 41, publication_id: 501, request_id: 72, inputs: { input_ids: [721, 722], hr_snapshot_id: null }, reason: 'The match changed.' }]);
    });

    test('9406 refused and 9407 changed: the server message; the 409 re-reads', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/9406');
      await main.getByRole('button', { name: 'Publish totals' }).click();
      await main.getByRole('button', { name: 'Publish now' }).click();
      await expect(main.getByText(/A group is too small to publish\./)).toBeVisible();
      await expect(main.getByText('NGN 99,200,000.00')).toHaveCount(0);
      await page.goto('/work/9407');
      await main.getByRole('button', { name: 'Publish totals' }).click();
      await main.getByRole('button', { name: 'Publish now' }).click();
      await expect(main.getByText(/This changed while you were working\. Showing the latest version\./)).toBeVisible();
    });

    test('9408 and 9409: Start a corrected run only where the read offers it', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/9409');
      await expect(main.getByText(/Totals version 1 were withdrawn/)).toBeVisible();
      await expect(main.getByRole('button', { name: 'Start a corrected run' })).toHaveCount(0);
      await page.goto('/work/9408');
      await expect(main.getByRole('button', { name: 'Start a corrected run' })).toBeDisabled();
      await main.getByLabel('Why a new run is needed').fill('The inputs were wrong.');
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await main.getByRole('button', { name: 'Start a corrected run' }).click();
      await expect(main.getByText('A new run starts from its inputs.')).toBeVisible();
      expect(t.writes()).toHaveLength(1);
      expect(t.writes()[0].body).toMatchObject({ action: 'restart', expected_revision: 8, case_revision: 41, request_id: 71, configuration_id: 5 });
    });

    test('9402 and 9403: Ask HR to correct only with unmatched or conflicting rows', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/9403');
      await expect(main.getByRole('heading', { name: 'Match', exact: true })).toBeVisible();
      await expect(main.getByRole('button', { name: 'Ask HR to correct' })).toHaveCount(0);
      await page.goto('/work/9402');
      await main.getByRole('button', { name: 'Ask HR to correct' }).click();
      await main.getByRole('combobox', { name: 'HR staff snapshot' }).click();
      await page.getByRole('option', { name: /Snapshot 303/ }).click();
      await main.getByLabel('What HR should correct').fill('Two rows have no match.');
      await clean(page);
      await main.getByRole('button', { name: 'Send to HR' }).click();
      await expect(main.getByText(/HR was asked to correct the inputs\./)).toBeVisible();
      expect(t.writes().map((w) => w.body)).toEqual([{ expected_revision: 8, case_revision: 41, line: 'finance-payroll/v1', reason: 'Two rows have no match.', source: { request_id: 71, inputs: { input_ids: [711, 712], hr_snapshot_id: 303 } } }]);
    });

    test('9410 and 9411: the recipient confirms from the report and sees nothing else; an acknowledged one has no button', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/9411');
      await expect(main.getByText('Recorded', { exact: true })).toBeVisible();
      await expect(main.getByRole('button', { name: 'Confirm I received it' })).toHaveCount(0);
      await page.goto('/work/9410');
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await main.getByRole('button', { name: 'Confirm I received it' }).click();
      await expect(main.getByText('Recorded', { exact: true })).toBeVisible();
      expect(t.writes().map((w) => [w.path, w.body])).toEqual([['/api/v1/work/9410/aggregate-receipt', { publication_id: 501 }]]);
    });

    test('9412 effect_uncertain: Publish is off with the check-the-page line', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/9412');
      await expect(main.getByRole('button', { name: 'Publish totals' })).toBeDisabled();
      await expect(main.getByText(/We couldn’t confirm that this ran\. Check the page before trying again\./).first()).toBeVisible();
    });
  });
}
