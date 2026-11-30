import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

// F-108: restricted payroll inputs and matching (SCR-09, SCR-18) on the live shapes (mock/payroll-import.mjs), at 1440 and 390. Sample data
// only. The people the API admits see the files, the problem rows, matching and the report; everyone else sees one refusal block and no
// payroll text anywhere (page, storage, address, console).
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
const CASE = '00000000-0000-4000-8000-000000009201';
const CASE2 = '00000000-0000-4000-8000-000000009202';
const SECRETS = /Ada Example|Bola Sample|Chidi Test|1,200,000|300,000|31,200,000|12,900,000|44,100,000|Payroll provider|HR system|PAY-0010/;
const RESTRICTED = 'Payroll is restricted. You aren’t admitted to this payroll record.';

test.beforeEach(async ({ request }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
});

const as = async (page: Page, persona: string) => page.context().addCookies([{ name: 'psl_mock_persona', value: persona, domain: 'localhost', path: '/' }]);
const track = (page: Page) => {
  const log: { method: string; url: string; body: string }[] = [];
  page.on('request', (r) => {
    if (r.url().includes('/api/')) log.push({ method: r.method(), url: r.url(), body: r.postData() ?? '' });
  });
  return log;
};
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
const clean = async (page: Page) => {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
};

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(label, () => {
    test.use({ viewport });

    test('the operator opens the list, a request with its files and problem rows, and the page is clean', async ({ page }) => {
      await as(page, 'hr');
      const log = track(page);
      await page.goto(`/projects/${CASE}/payroll`);
      const main = page.locator('main#main');
      await expect(main.getByRole('heading', { name: 'Payroll requests' })).toBeVisible();
      await expect(main.getByRole('heading', { name: 'PAY-0010' })).toBeVisible();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await page.goto(`/projects/${CASE}/payroll/1`);
      await expect(main.getByRole('heading', { name: 'Payroll provider · version 1' })).toBeVisible();
      await expect(main.getByText('Bola Sample')).toBeVisible();
      await expect(main.getByText('Chidi Test')).toBeVisible();
      await expect(main.getByText('300,000.00')).toBeVisible();
      await expect(main.getByRole('button', { name: 'Continue to matching · 1 row' })).toBeVisible();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      // no address ever carries a name, an amount or a row key
      expect(log.map((l) => l.url).join(' ')).not.toMatch(/Ada|Bola|Chidi|r-1|r-2|1200000/);
    });

    test('a refused file shows the error board and imports nothing; a good file is listed', async ({ page }) => {
      await as(page, 'hr');
      await page.goto(`/projects/${CASE}/payroll/1`);
      const main = page.locator('main#main');
      await expect(main.getByRole('heading', { name: 'Upload a file' })).toBeVisible();
      await page.locator('input[type=file]').setInputFiles({ name: 'bad.csv', mimeType: 'text/csv', buffer: Buffer.from('a,b\n') });
      await main.getByRole('button', { name: 'Upload file' }).click();
      const board = main.getByRole('region', { name: 'This file wasn’t imported' });
      await expect(board).toBeVisible();
      await expect(board.getByText('Nothing was imported and nothing was changed.')).toBeVisible();
      await expect(board.getByText('What we expected: a sheet called Inputs.')).toBeVisible();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await board.getByRole('button', { name: 'Upload again' }).click();
      await expect(board).toHaveCount(0);
      await page.locator('input[type=file]').setInputFiles({ name: 'may.csv', mimeType: 'text/csv', buffer: Buffer.from('a,b\n') });
      await main.getByRole('button', { name: 'Upload file' }).click();
      await expect(main.getByRole('heading', { name: 'Payroll provider · version 2' })).toBeVisible();
    });

    test('starting matching posts once and opens the work item', async ({ page }) => {
      await as(page, 'hr');
      const log = track(page);
      await page.goto(`/projects/${CASE}/payroll/1`);
      const go = page.locator('main#main').getByRole('button', { name: /^Continue to matching/ });
      await expect(go).toBeVisible();
      await go.dblclick();
      await expect(page).toHaveURL(/\/work\/9201$/);
      const starts = log.filter((l) => l.method === 'POST' && /\/api\/v1\/work$/.test(l.url));
      expect(starts).toHaveLength(1);
      expect(JSON.parse(starts[0].body)).toMatchObject({ line: 'finance-payroll/v1', case_revision: 41 });
    });

    test('the matching page draws the served counts and rows; no invented summary', async ({ page }) => {
      await as(page, 'hr');
      await page.goto(`/projects/${CASE}/payroll/runs/402?work=9201`);
      const main = page.locator('main#main');
      await expect(main.getByLabel('Match counts')).toContainText('136');
      await expect(main.getByText('Ada Example').first()).toBeVisible();
      await expect(main.getByRole('heading', { name: 'Name checks' })).toBeVisible();
      await expect(main.getByText(/Reject/)).toHaveCount(0);
      expect(await page.locator('body').innerText()).not.toMatch(/Left 30 Sep|paid after leaving/);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('rows that answer 403 while counts answer 200: counts stay, the row area refuses', async ({ page }) => {
      await as(page, 'hr');
      await page.goto(`/projects/${CASE2}/payroll/runs/402?work=9202`);
      const main = page.locator('main#main');
      await expect(main.getByText(RESTRICTED)).toBeVisible();
      await expect(main.getByLabel('Match counts')).toContainText('136');
      await expect(main.getByText('Ada Example')).toHaveCount(0);
    });

    test('the Finance reader sees units and the total, asks and confirms; payroll rows are never requested', async ({ page }) => {
      await as(page, 'finance_lead');
      const log = track(page);
      await page.goto(`/projects/${CASE}/payroll/reports/501`);
      const main = page.locator('main#main');
      await expect(main.getByRole('heading', { name: '2026-10 staff costs by business unit', level: 1 })).toBeVisible();
      await expect(main.getByText('31,200,000.00')).toBeVisible();
      await expect(main.getByText('Individual pay is restricted.')).toBeVisible();
      await expect(main.getByRole('columnheader', { name: /staff/i })).toHaveCount(0);
      await expect(main.getByRole('heading', { name: 'Questions to HR' })).toBeVisible();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await main.getByRole('button', { name: 'Confirm you received this report' }).click();
      await expect(main.getByText('You confirmed you received this report.')).toBeVisible();
      await expect(main.getByRole('button', { name: 'Confirm you received this report' })).toHaveCount(0);
      expect(log.filter((l) => l.method === 'POST' && /reports\/501$/.test(l.url))).toHaveLength(1);
      expect(log.some((l) => /working-rows|name-checks|hr-disclosures|aggregate-receipt/.test(l.url))).toBe(false);
    });

    test('a member without access sees one refusal and nothing of the payroll', async ({ page }) => {
      await as(page, 'pm');
      const consoleText: string[] = [];
      page.on('console', (m) => consoleText.push(m.text()));
      for (const path of ['payroll', 'payroll/1', 'payroll/runs/402', 'payroll/inputs/12', 'payroll/reports/501']) {
        await page.goto(`/projects/${CASE}/${path}`);
        await expect(page.locator('main#main').getByText(RESTRICTED)).toBeVisible();
        expect(await page.locator('body').innerHTML()).not.toMatch(SECRETS);
        expect(await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }))).not.toMatch(SECRETS);
        await expect(page.locator('main#main').getByRole('button')).toHaveCount(0);
      }
      expect(consoleText.join(' ')).not.toMatch(/Ada|Bola|Chidi|777|1200000/);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('an outsider and an absent record read the same words and layout', async ({ page }) => {
      // an invisible workspace answers 404 on every payroll route: the same words as a record that is not there
      await as(page, 'hr');
      await page.goto('/projects/00000000-0000-4000-8000-000000009204/payroll/1');
      await expect(page.locator('main#main').getByText('This payroll record wasn’t found.')).toBeVisible();
      const outsider = await page.locator('main#main').innerText();
      await page.goto(`/projects/${CASE}/payroll/999`);
      await expect(page.locator('main#main').getByText('This payroll record wasn’t found.')).toBeVisible();
      expect(await page.locator('main#main').innerText()).toBe(outsider);
    });

    test('after signing in as the Finance reader nothing of the operator’s rows is left', async ({ page }) => {
      await as(page, 'hr');
      await page.goto(`/projects/${CASE}/payroll/runs/402?work=9201`);
      await expect(page.locator('main#main').getByText('Ada Example').first()).toBeVisible();
      await as(page, 'finance_lead');
      await page.goto(`/projects/${CASE}/payroll/runs/402`);
      await expect(page.locator('main#main').getByText(RESTRICTED)).toBeVisible();
      expect(await page.locator('body').innerHTML()).not.toMatch(/Ada Example|Bola Sample|Chidi Test|1,200,000/);
      expect(await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }))).not.toMatch(SECRETS);
    });
  });
}
