import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

// F-115B: the hypercare write forms (log an observation, set the criteria, review the draft) on the live work item, on the live shapes
// (mock/hypercare-record-live.mjs), at 1440 and 390: the forms by fixture, one request per press, nothing sent on load, no release form.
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
  return { all: log, posts: () => log.filter((l) => l.method === 'POST') };
};
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
const clean = async (page: Page) => {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
};
const choose = async (page: Page, label: string, option: RegExp | string) => {
  await page.getByRole('combobox', { name: label }).click();
  await page.getByRole('option', { name: option }).click();
};

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(label, () => {
    test.use({ viewport });

    test('8901 log an observation: one request, said only from the re-read, no release form', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/8901');
      await expect(main.getByRole('heading', { name: 'Log an observation' })).toBeVisible();
      expect(t.posts()).toEqual([]);
      await expect(main.getByText(/Record release|verify_sample|Log an issue/)).toHaveCount(0);
      await choose(page, 'Who', 'Engineering');
      await page.getByLabel('Observed at').fill('2026-11-27T10:00');
      await page.getByRole('radio', { name: 'Yes' }).check();
      await page.getByLabel('Error rate, percent', { exact: true }).fill('0');
      await page.getByLabel('Reference').fill('Dashboard export');
      await choose(page, 'Proof', /monitoring export/);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      const button = main.getByRole('button', { name: 'Record observation' });
      expect((await button.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      await button.dblclick();
      await expect(page.getByText('Observation recorded for Engineering.')).toBeVisible();
      expect(t.posts().length).toBe(1);
      expect(t.posts()[0].path).toBe('/api/v1/work/8901/stability');
      expect(t.posts()[0].body.metrics).toEqual({ error_rate: 0 });
      expect(t.posts().some((p) => /stability\/events|release-register/.test(p.path))).toBe(false);
    });

    test('8906 set the criteria, validate, make active', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/8906');
      await expect(main.getByRole('heading', { name: 'Set the criteria' })).toBeVisible();
      await expect(main.getByRole('button', { name: 'Save the draft' })).toBeDisabled();
      await page.getByLabel('Window length (hours)').fill('48');
      await page.getByRole('checkbox', { name: 'Engineering' }).check();
      await page.getByLabel('Key (metric 1)').fill('error_rate');
      await page.getByLabel('Unit (metric 1)').fill('percent');
      await choose(page, 'Owner (metric 1)', 'Engineering');
      await choose(page, 'Rule (metric 1)', 'At most');
      await page.getByLabel('Threshold (metric 1)').fill('2');
      await choose(page, 'Policy decision', /policy decision/);
      await page.getByLabel('Effective from').fill('2026-12-01T09:00');
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await main.getByRole('button', { name: 'Save the draft' }).click();
      await expect(main.getByText('Draft saved. It takes effect only after review.')).toBeVisible();
      await main.getByRole('button', { name: 'Mark as validated' }).click();
      await expect(page.getByText('Validated. Waiting for activation.')).toBeVisible();
      await main.getByRole('button', { name: 'Make these the hypercare criteria' }).click();
      await page.getByRole('alertdialog').getByRole('button', { name: 'Make active' }).click();
      await expect(page.getByText('Criteria are now active.')).toBeVisible();
      expect(t.posts().map((p) => p.path)).toEqual(['/api/v1/work/8906/stability/criteria', '/api/v1/setup/00000000-0000-4000-8000-000000008906/policy-configurations/90/review', '/api/v1/setup/00000000-0000-4000-8000-000000008906/policy-configurations/90/review']);
    });

    test('8905 and 8904 draw no form and send nothing; 8903 holds the button with its reason', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      for (const id of [8904, 8905]) {
        await page.goto(`/work/${id}`);
        await expect(main.getByText('Hypercare', { exact: true }).first()).toBeVisible();
        await expect(main.getByRole('heading', { name: /Log an observation|Set the criteria/ })).toHaveCount(0);
      }
      await page.goto('/work/8903');
      await expect(main.getByText('No proof is on this project yet.')).toBeVisible();
      await expect(main.getByRole('button', { name: 'Record observation' })).toBeDisabled();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      expect(t.posts()).toEqual([]);
    });
  });
}
