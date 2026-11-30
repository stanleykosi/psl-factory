import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

// F-107B: BU totals publish, receipts and verified (SCR-57 part 2) on the live work item, on the live shapes (mock/work-bu.mjs, ids 8710
// to 8721), at 1440 and 390. Sample data only.
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
const CANARY = /CANARY|staff_count|employee_id|legal_staff|recipient_count|recipient_names|receipts_expected|other_bu_totals|min_group_size|bu_publisher/;
const COULD_NOT = 'We couldn’t confirm that this happened. Check the page before trying again.';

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

    test('8710: the publish board; one press sends one exact body, then the waiting board', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/8710');
      await expect(main.getByText('Ready to publish')).toBeVisible();
      await expect(main.getByText('The CEO and the business unit heads.')).toBeVisible();
      await expect(main.getByText('Each recipient confirms receipt in the app. Only totals are sent; never names or pay.')).toBeVisible();
      await expect(main.getByRole('table')).toBeVisible();
      await expect(main.getByText(/Adaeze|DISCLOSURE|OWN BU ONLY|BU publisher|preparer|\b6\b|\b7\b/)).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      expect(t.writes()).toEqual([]);
      await main.getByRole('button', { name: 'Publish totals' }).dblclick();
      await expect(main.getByText('Waiting for receipts')).toBeVisible();
      await expect(main.getByText('Receipts recorded: 0')).toBeVisible();
      await expect(main.getByRole('button', { name: /Publish/ })).toHaveCount(0);
      expect(t.writes()).toHaveLength(1);
      expect(t.writes()[0].path).toBe('/api/v1/work/8710/business-units');
      expect(t.writes()[0].body).toEqual({ action: 'publish', expected_revision: 8, case_revision: 41 });
    });

    test('8710: a re-read that does not show the publication says only that it was recorded', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await scenario(page, 'noapply');
      await page.goto('/work/8710');
      await main.getByRole('button', { name: 'Publish totals' }).click();
      await expect(main.getByText('Recorded. The page will update when the publication is applied.')).toBeVisible();
      await expect(main.getByText(/Published/)).toHaveCount(0);
      await expect(main.getByRole('button', { name: 'Publish totals' })).toHaveCount(0);
      expect(t.writes()).toHaveLength(1);
    });

    test('8711, 8712 and 8719 show no Publish button', async ({ page }) => {
      const main = page.locator('main#main');
      for (const id of [8711, 8712, 8719]) {
        await page.goto(`/work/${id}`);
        await expect(main.locator('h1')).toBeVisible();
        await page.waitForLoadState('networkidle');
        await expect(main.getByRole('button', { name: /Publish/ })).toHaveCount(0);
        await expect(main.getByText('Ready to publish')).toHaveCount(0);
      }
    });

    test('8713: waiting for receipts shows the served count only, even with can_publish', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/8713');
      await expect(main.getByText('Waiting for receipts')).toBeVisible();
      await expect(main.getByText('Receipts recorded: 1')).toBeVisible();
      await expect(main.getByRole('table')).toBeVisible();
      await expect(main.getByRole('button')).toHaveCount(0);
      expect(await main.textContent()).not.toMatch(/of 7|\bOF\b|WAITING|NEEDS YOU|Cancel/);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      expect(t.writes()).toEqual([]);
    });

    test('8714: the recipient sees their copy and one button; one exact body; then "You confirmed receipt."', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/8714');
      await expect(main.getByText('Your copy of the BU totals')).toBeVisible();
      await expect(main.getByText('Delivery', { exact: true })).toBeVisible();
      await expect(main.getByText(/Consulting|Support|Inputs|Evidence/)).toHaveCount(0);
      await expect(main.getByRole('button')).toHaveCount(1);
      await expect(main.getByText('This records that you received these totals.')).toBeVisible();
      expect(t.all.filter((l) => /business-unit-intake/.test(l.path))).toEqual([]);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      expect(t.writes()).toEqual([]);
      await main.getByRole('button', { name: 'Confirm I received it' }).dblclick();
      await expect(main.getByText('You confirmed receipt.')).toBeVisible();
      await expect(main.getByRole('button')).toHaveCount(0);
      expect(t.writes()).toHaveLength(1);
      expect(t.writes()[0].path).toBe('/api/v1/work/8714/aggregate-receipt');
      expect(t.writes()[0].body).toEqual({ publication_id: 31 });
    });

    test('8714: a re-read without the receipt says only that it was recorded', async ({ page }) => {
      const main = page.locator('main#main');
      await scenario(page, 'noapply');
      await page.goto('/work/8714');
      await main.getByRole('button', { name: 'Confirm I received it' }).click();
      await expect(main.getByText('Recorded. The page will update when the receipt is applied.')).toBeVisible();
      await expect(main.getByText('You confirmed receipt.')).toHaveCount(0);
      await expect(main.getByRole('button')).toHaveCount(0);
    });

    test('8715 and 8716: confirmed shows the line and no button; nothing published shows its words and no button', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/8715');
      await expect(main.getByText('You confirmed receipt.')).toBeVisible();
      await expect(main.getByRole('button')).toHaveCount(0);
      await page.goto('/work/8716');
      await expect(main.getByText('Nothing has been published to you yet.')).toBeVisible();
      await expect(main.getByRole('button')).toHaveCount(0);
    });

    test('8717: verified shows the served time and the receipts count, and none of the unserved parts', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/8717');
      await expect(main.getByText('Verified', { exact: true }).first()).toBeVisible();
      await expect(main.getByText(/^Verified .*2026/)).toBeVisible();
      await expect(main.getByText('Receipts: 2 recorded')).toBeVisible();
      expect(await main.innerText()).not.toMatch(/Coverage|Private data|Posted to the ledger|Cancelling|7 OF 7/i);
      await expect(main.getByRole('button')).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await page.goto('/work/8718');
      await expect(main.getByText(/^Verified .*2026/)).toBeVisible();
      await expect(main.getByRole('button')).toHaveCount(0);
    });

    test('8720 and 8713: a job claim or a stage word is not "Verified"', async ({ page }) => {
      const main = page.locator('main#main');
      for (const id of [8710, 8713, 8720]) {
        await page.goto(`/work/${id}`);
        await expect(main.locator('h1')).toBeVisible();
        await page.waitForLoadState('networkidle');
        await expect(main.getByText(/verified/i)).toHaveCount(0);
      }
    });

    test('8721: an unknown amount reads Unknown; a missing period and currency leave nothing behind', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/8721');
      const row = main.getByRole('row', { name: /Delivery/ });
      await expect(row.getByText('Unknown')).toBeVisible();
      await expect(row).not.toContainText(/0\.00|\b0\b|—/);
      await expect(main.getByText(/NGN|2026-10|·\s*$/)).toHaveCount(0);
    });

    test('disclosure: no canary key or value reaches the page, and loading sends no write', async ({ page }) => {
      for (const id of [8710, 8711, 8712, 8713, 8714, 8715, 8716, 8717, 8718, 8719, 8720, 8721]) {
        const t = track(page);
        await page.goto(`/work/${id}`);
        await expect(page.locator('main#main h1')).toBeVisible();
        await page.waitForLoadState('networkidle');
        expect(await page.evaluate(() => document.body.innerHTML)).not.toMatch(CANARY);
        expect(t.writes()).toEqual([]);
      }
    });

    test('forbidden and csrf: the words, one request, a re-read', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await scenario(page, 'forbidden');
      await page.goto('/work/8710');
      await main.getByRole('button', { name: 'Publish totals' }).click();
      await expect(main.getByText('You can’t do this.')).toBeVisible();
      await expect(main.getByText('Your role does not allow this.')).toHaveCount(0);
      expect(t.writes()).toHaveLength(1);
      await scenario(page, 'csrf');
      await page.goto('/work/8714');
      await main.getByRole('button', { name: 'Confirm I received it' }).click();
      await expect(main.getByText('Press the button again.')).toBeVisible();
      expect(t.writes()).toHaveLength(2);
    });

    test('missing: a 404 on either write says the record is unavailable', async ({ page }) => {
      const main = page.locator('main#main');
      await scenario(page, 'missing');
      await page.goto('/work/8714');
      await main.getByRole('button', { name: 'Confirm I received it' }).click();
      await expect(main.getByText('This record is unavailable.').first()).toBeVisible();
    });

    test('invalid, rate: the server words and "Try again shortly."; nothing is resent', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await scenario(page, 'invalid');
      await page.goto('/work/8710');
      await main.getByRole('button', { name: 'Publish totals' }).click();
      await expect(main.getByText('The request was not accepted.')).toBeVisible();
      await expect(main.getByText('Choose evidence this reviewer may use.')).toBeVisible();
      await scenario(page, 'rate');
      await page.goto('/work/8710');
      await main.getByRole('button', { name: 'Publish totals' }).click();
      await expect(main.getByText('Try again shortly.')).toBeVisible();
      await page.waitForTimeout(1500);
      expect(t.writes()).toHaveLength(2);
    });

    test('stale: a 409 re-reads and the next press carries the new revision', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await scenario(page, 'stale');
      await page.goto('/work/8710');
      await main.getByRole('button', { name: 'Publish totals' }).click();
      await expect(main.getByText('Someone changed this since you opened it.')).toBeVisible();
      expect(t.writes()).toHaveLength(1);
      await main.getByRole('button', { name: 'Publish totals' }).click();
      await expect.poll(() => t.writes().length).toBe(2);
      expect(t.writes()[0].body.expected_revision).toBe(8);
      expect(t.writes()[1].body.expected_revision).toBe(9);
    });

    test('already: a second receipt answers 409, the re-read shows the confirmed line, nothing is resent', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await scenario(page, 'already');
      await page.goto('/work/8714');
      await main.getByRole('button', { name: 'Confirm I received it' }).click();
      await expect(main.getByText('Your receipt for this publication is already recorded.')).toBeVisible();
      await expect(main.getByText('You confirmed receipt.')).toBeVisible();
      expect(t.writes()).toHaveLength(1);
    });

    test('drop (publish): the control locks, the page says it could not confirm, and the re-read shows the publication', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await scenario(page, 'drop');
      await page.goto('/work/8710');
      await main.getByRole('button', { name: 'Publish totals' }).click();
      await expect(main.getByText(COULD_NOT)).toBeVisible();
      await expect(main.getByText('Waiting for receipts')).toBeVisible();
      await page.waitForTimeout(2000);
      expect(t.writes()).toHaveLength(1);
    });

    test('drop0 (publish and receipt): nothing ran, the button stays locked and nothing is resent', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await scenario(page, 'drop0');
      await page.goto('/work/8710');
      await main.getByRole('button', { name: 'Publish totals' }).click();
      await expect(main.getByText(COULD_NOT)).toBeVisible();
      await expect(main.getByRole('button', { name: 'Publish totals' })).toBeDisabled();
      await page.goto('/work/8714');
      await main.getByRole('button', { name: 'Confirm I received it' }).click();
      await expect(main.getByText(COULD_NOT)).toBeVisible();
      await expect(main.getByRole('button', { name: 'Confirm I received it' })).toBeDisabled();
      await page.waitForTimeout(2000);
      expect(t.writes()).toHaveLength(2);
    });

    test('drop (receipt): the receipt ran, the re-read shows it and the control is gone', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await scenario(page, 'drop');
      await page.goto('/work/8714');
      await main.getByRole('button', { name: 'Confirm I received it' }).click();
      await expect(main.getByText(COULD_NOT)).toBeVisible();
      await expect(main.getByText('You confirmed receipt.')).toBeVisible();
      await expect(main.getByRole('button')).toHaveCount(0);
      expect(t.writes()).toHaveLength(1);
    });
  });
}
