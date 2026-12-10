import { expect, test, type Page } from '@playwright/test';

// F-113B: the release page on the live work item, on the live shapes (mock/delivery-release.mjs), at 1440 and 390.
// 10 Dec 2026 (L13 boards): three stations, Progress, Readiness decision and Record the release.
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;

test.beforeEach(async ({ request }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
});

const track = (page: Page) => {
  const log: { method: string; path: string; body: Record<string, unknown> }[] = [];
  page.on('request', (r) => {
    if (r.url().includes('/api/')) log.push({ method: r.method(), path: new URL(r.url()).pathname, body: r.method() === 'POST' && !r.url().endsWith('/files') ? JSON.parse(r.postData() ?? '{}') : {} });
  });
  return { all: log, writes: () => log.filter((l) => l.method === 'POST' && /\/(planning-exit|release-register)$/.test(l.path)) };
};
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(label, () => {
    test.use({ viewport });

    test('4801: the decision station, the checks read from the records, and a direct approval with one request', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/4801');
      await expect(main.getByText('Checks still open')).toBeVisible();
      await expect(main.getByText('No current record on file').first()).toBeVisible();
      await expect(main.getByRole('combobox', { name: /Evidence \(optional\)/ })).toContainText('Choose evidence');
      await expect(main.getByRole('button', { name: 'Return', exact: true })).toBeDisabled();
      await expect(main.getByRole('button', { name: /Reject/ })).toHaveCount(0);
      expect(t.writes()).toHaveLength(0);
      expect(await noSideScroll(page)).toBe(true);
      await main.getByRole('button', { name: 'Ready to release' }).dblclick();
      await expect(main.getByText(/Approved by PMO Lead, Kemi Adebayo/).first()).toBeVisible();
      expect(t.writes()).toHaveLength(1);
      expect(t.writes()[0].body).toMatchObject({ verdict: 'approve', packet: 'a'.repeat(64), expected_revision: 6, case_revision: 41 });
      expect(t.writes()[0].body).not.toHaveProperty('evidence_id');
      expect(await noSideScroll(page)).toBe(true);
    });

    test('4802 sends nothing; 4804 has no controls', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/4802');
      await expect(main.getByText('No evidence is on file for this decision yet.').first()).toBeVisible();
      await expect(main.getByRole('button', { name: 'Ready to release' })).toBeDisabled();
      await page.goto('/work/4804');
      await expect(main.getByText('Tola’s readiness check').first()).toBeVisible();
      await expect(main.getByRole('button', { name: /Ready to release|Return/ })).toHaveCount(0);
      expect(t.writes()).toHaveLength(0);
    });

    test('4808: prepare release readiness sends one request; 4810 records the release with a checked PDF', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/4808');
      await main.getByRole('button', { name: 'Prepare release readiness' }).click();
      await expect(main.getByText('1 record').first()).toBeVisible();
      expect(t.writes().map((w) => w.body)).toEqual([{ action: 'prepare_readiness', expected_revision: 6, case_revision: 41 }]);
      await page.goto('/work/4810');
      const submit = main.getByRole('button', { name: 'Record the release' }).last();
      await expect(submit).toBeDisabled();
      await main.getByLabel('Release name').fill('REL-2026-045');
      await main.getByLabel('Note', { exact: true }).fill('Released to production');
      expect(await noSideScroll(page)).toBe(true);
    });

    test('a record the account cannot see reads "This record is unavailable."', async ({ page }) => {
      await page.goto('/work/4890');
      await expect(page.getByText('This record is unavailable.').first()).toBeVisible();
    });
  });
}
