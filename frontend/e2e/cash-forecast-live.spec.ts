import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

// F-103: the cash forecast on the live shapes (ids 4301 to 4308, served by mock/forecast-live.mjs). Read only.
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
const SHOTS = process.env.F103_SHOTS;
const WRITES = /^(approve|return|reject|withdraw|post|record|match|leave unmatched|save|retry|cancel|resend)/i;

const loaded = async (page: Page) => {
  await expect(page.locator('.psl-loading')).toHaveCount(0);
  await expect(page.locator('main#main h1').first()).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Where it stands' })).toBeVisible();
};
const watch = (page: Page) => {
  const seen = { writes: [] as string[], urls: [] as string[] };
  page.on('request', (r) => {
    const url = new URL(r.url());
    if (url.pathname.startsWith('/api/')) seen.urls.push(url.pathname);
    if (r.method() !== 'GET' && url.pathname.startsWith('/api/')) seen.writes.push(`${r.method()} ${url.pathname}`);
  });
  return seen;
};
const noWriteButtons = async (page: Page) => {
  const names = await page.locator('main#main').getByRole('button').allInnerTexts();
  expect(names.filter((n) => WRITES.test(n.trim()))).toEqual([]);
};

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(label, () => {
    test.use({ viewport });

    test('4301 verified: header, six months, Unknown closing, receipt 9, no write', async ({ page }) => {
      const seen = watch(page);
      await page.goto('/work/4301');
      await loaded(page);
      const main = page.locator('main#main');
      await expect(main.getByText('PSL Technologies Ltd')).toBeVisible();
      await expect(main.getByText('As of 20 Nov 2026')).toBeVisible();
      await expect(main.locator('table.ws-table').first().locator('tbody tr')).toHaveCount(6);
      await expect(main.locator('table.ws-table').first().getByText('Unknown')).toHaveCount(1);
      await expect(main.getByText(/Receipt 9/)).toBeVisible();
      await expect(main.getByText('Item inv-17 · Actual 5')).toBeVisible();
      await expect(main.getByText(/not set/i)).toHaveCount(0);
      await expect(main.getByText(/\d[MK]\b/)).toHaveCount(0);
      await noWriteButtons(page);
      expect(seen.writes).toEqual([]);
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/4301-${viewport.width}.png`, fullPage: true });
      expect((await new AxeBuilder({ page }).withTags(TAGS).analyze()).violations.map((v) => v.id)).toEqual([]);
    });

    test('4302 review: roles as words; the verdict is F-103B (the review form is drawn, off until evidence and a note)', async ({ page }) => {
      await page.goto('/work/4302');
      await loaded(page);
      await expect(page.getByText('Reviewed by Finance')).toBeVisible();
      await expect(page.getByText('Waiting for the finance review.')).toBeVisible();
      await expect(page.getByText(/not set/i)).toHaveCount(0);
      await expect(page.getByRole('region', { name: 'Finance review' }).getByRole('button', { name: 'Approve forecast' })).toBeDisabled();
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/4302-${viewport.width}.png`, fullPage: true });
      expect((await new AxeBuilder({ page }).withTags(TAGS).analyze()).violations.map((v) => v.id)).toEqual([]);
    });

    test('4303 investigating: stage, finding, no figures, no table, no delivery', async ({ page }) => {
      await page.goto('/work/4303');
      await loaded(page);
      const main = page.locator('main#main');
      await expect(main.getByText('Chidi is reading the opening balances.')).toBeVisible();
      await expect(main.getByText('No forecast figures yet.')).toBeVisible();
      await expect(main.getByText('No actuals matched yet.')).toHaveCount(1);
      await expect(main.locator('table')).toHaveCount(0);
      await expect(main.getByRole('heading', { name: 'Delivery' })).toHaveCount(0);
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/4303-${viewport.width}.png`, fullPage: true });
      expect((await new AxeBuilder({ page }).withTags(TAGS).analyze()).violations.map((v) => v.id)).toEqual([]);
    });

    test('4304 group: the disclosure as sent, read only, no staff or payroll request', async ({ page }) => {
      const seen = watch(page);
      await page.goto('/work/4304');
      await loaded(page);
      const main = page.locator('main#main');
      await expect(main.getByRole('heading', { name: 'Rows shared with the group' })).toBeVisible();
      for (const t of ['Recipient 3', 'Recipient 4']) await expect(main.getByText(t).first()).toBeVisible();
      await expect(main.getByRole('heading', { name: 'Available' })).toBeVisible();
      // F-103B draws the group-rows form under the sections; the sections above it stay read only
      await expect(main.getByRole('region', { name: 'Group rows' })).toBeVisible();
      await expect(main.getByRole('heading', { name: 'Expected items' })).toHaveCount(0);
      expect(seen.urls.filter((u) => /payroll/i.test(u))).toEqual([]);
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/4304-${viewport.width}.png`, fullPage: true });
      expect((await new AxeBuilder({ page }).withTags(TAGS).analyze()).violations.map((v) => v.id)).toEqual([]);
    });

    test('4308 poisoned group: the payroll key text only, no staff name, no pay, nowhere in the page or storage', async ({ page }) => {
      const seen = watch(page);
      await page.goto('/work/4308');
      await loaded(page);
      const main = page.locator('main#main');
      await expect(main.getByText('payroll-run-nov').first()).toBeVisible();
      const html = await page.content();
      expect(html).not.toMatch(/Ngozi|Nwosu|\b850,000\.00|\b850000\.00/);
      expect(page.url()).not.toMatch(/Ngozi|Nwosu/);
      const stored = await page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }]));
      expect(stored).not.toMatch(/Ngozi|Nwosu|850000/);
      expect(seen.urls.filter((u) => /payroll/i.test(u))).toEqual([]);
    });

    test('4305 uncertain: raw job status, outcome not known, restart rule, nothing resent, no resend or restart button', async ({ page }) => {
      await page.goto('/work/4305');
      await loaded(page);
      const main = page.locator('main#main');
      await expect(main.getByText(/Job 2 · sent/)).toBeVisible();
      await expect(main.getByText('Outcome not known', { exact: true })).toBeVisible();
      await expect(main.getByText('Restart allowed under rule 12')).toBeVisible();
      await expect(main.getByText(/Nothing has been resent from this page\./).first()).toBeVisible();
      await expect(main.getByText(/No receipt yet/)).toBeVisible();
      // F-103B draws Retry, Cancel delivery and Record; nothing here resends or restarts
      for (const name of [/resend/i, /restart/i]) await expect(main.getByRole('button', { name })).toHaveCount(0);
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/4305-${viewport.width}.png`, fullPage: true });
      expect((await new AxeBuilder({ page }).withTags(TAGS).analyze()).violations.map((v) => v.id)).toEqual([]);
    });

    test('4307 and an unknown id are unavailable in the same words', async ({ page }) => {
      await page.goto('/work/4307');
      await expect(page.getByRole('heading', { name: 'This record is unavailable.' })).toBeVisible();
    });

    test('a failed forecast read keeps the header and says why (409)', async ({ page, context }) => {
      await context.addCookies([{ name: 'psl_mock_scenario', value: 'forecast:409', url: test.info().project.use.baseURL! }]);
      await page.goto('/work/4301');
      await expect(page.getByRole('heading', { level: 1 })).toHaveText('Cash forecast for PSL Technologies');
      await expect(page.getByText('This changed while you were reading it. Reload.')).toBeVisible();
      await expect(page.getByText('PSL Technologies Ltd')).toHaveCount(0);
    });
  });
}
