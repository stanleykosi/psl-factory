import { expect, test, type Page } from '@playwright/test';

// F-114B: confirm and complete the go-live milestone, and correct or withdraw a reply (SCR-45), on the live shapes
// (mock/go-live.mjs, ids 8601 to 8609), at 1440 and 390.
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;

test.beforeEach(async ({ request }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
});

const track = (page: Page) => {
  const log: { method: string; path: string; body: Record<string, unknown> }[] = [];
  page.on('request', (r) => {
    if (r.url().includes('/api/')) log.push({ method: r.method(), path: new URL(r.url()).pathname, body: r.method() === 'POST' ? JSON.parse(r.postData() ?? '{}') : {} });
  });
  return { writes: () => log.filter((l) => l.method === 'POST' && /\/go-live-/.test(l.path)) };
};
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(label, () => {
    test.use({ viewport });

    test('8601: the form, then one request, then Milestone completed from the re-read', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/8601');
      await expect(main.getByRole('heading', { name: 'Confirm and complete milestone' })).toBeVisible();
      const button = main.getByRole('button', { name: 'Confirm and complete milestone' });
      await expect(button).toBeDisabled();
      await main.getByLabel('Milestone name').fill('Go-live');
      await main.getByRole('combobox', { name: 'Completion evidence' }).click();
      await expect(page.getByRole('option')).toHaveText(['Completion evidence #8101', 'Completion evidence #8102']);
      await page.getByRole('option', { name: /#8102/ }).click();
      expect(await noSideScroll(page)).toBe(true);
      await button.click();
      await expect(main.getByRole('heading', { name: 'Milestone completed' })).toBeVisible();
      await expect(main.getByText('Confirmed by the PMO Lead')).toBeVisible();
      await expect(main.getByRole('button', { name: 'Confirm and complete milestone' })).toHaveCount(0);
      expect(t.writes()).toHaveLength(1);
      expect(t.writes()[0].body).toEqual({ action: 'confirm_and_complete', expected_revision: 6, case_revision: 41, name: 'Go-live', acceptance_id: 7001, evidence_id: 8102 });
      expect(await noSideScroll(page)).toBe(true);
    });

    test('8602: the supplied name is shown and not editable', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/8602');
      await expect(main.getByText('Milestone: Go-live')).toBeVisible();
      await expect(main.getByLabel('Milestone name')).toHaveCount(0);
    });

    test('8603 cannot confirm: no control; 8604 no evidence: the words and the button off', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/8603');
      await expect(main.getByText(/Delivery recorded/)).toBeVisible();
      await expect(main.getByText('Confirm and complete milestone')).toHaveCount(0);
      await page.goto('/work/8604');
      await expect(main.getByText('No completion evidence is available yet.').first()).toBeVisible();
      await expect(main.getByRole('button', { name: 'Confirm and complete milestone' })).toBeDisabled();
    });

    test('8605: a 409, then the second press carries the new revisions', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/8605');
      await main.getByLabel('Milestone name').fill('Go-live');
      await main.getByRole('combobox', { name: 'Completion evidence' }).click();
      await page.getByRole('option', { name: /#8101/ }).click();
      await main.getByRole('button', { name: 'Confirm and complete milestone' }).click();
      await expect(main.getByText(/This changed while you were working/)).toBeVisible();
      await main.getByRole('combobox', { name: 'Completion evidence' }).click();
      await page.getByRole('option', { name: /#8101/ }).click();
      await main.getByRole('button', { name: 'Confirm and complete milestone' }).click();
      await expect(main.getByRole('heading', { name: 'Milestone completed' })).toBeVisible();
      const w = t.writes();
      expect(w.map((x) => [x.body.expected_revision, x.body.case_revision])).toEqual([[6, 41], [7, 42]]);
    });

    test('8606: completed, with who and when, and no form', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/8606');
      await expect(main.getByRole('heading', { name: 'Milestone completed' })).toBeVisible();
      await expect(main.getByText('Confirmed by the PMO Lead')).toBeVisible();
      await expect(main.getByText(/Reviewed the sign-off pack/)).toBeVisible();
      await expect(main.getByText('Go-live · Recorded')).toBeVisible();
      await expect(main.getByRole('button', { name: /Confirm and complete/ })).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
    });

    test('8607: Correct and Withdraw on the reply, held with "Add a proof first"; 8608 has none', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/8607');
      await main.getByRole('button', { name: 'Correct', exact: true }).click();
      await expect(main.getByText('Reply being replaced')).toBeVisible();
      await expect(main.getByRole('button', { name: 'Correct this reply' })).toBeDisabled();
      await expect(main.getByText('Add a proof first').first()).toBeVisible();
      await main.getByRole('button', { name: 'Withdraw', exact: true }).click();
      await expect(main.getByRole('button', { name: 'Withdraw this reply' })).toBeDisabled();
      expect(await noSideScroll(page)).toBe(true);
      expect(t.writes()).toHaveLength(0);
      await page.goto('/work/8608');
      await expect(main.getByText(/Reply 2 · Withdrawn/)).toBeVisible();
      await expect(main.getByRole('button', { name: /^(Correct|Withdraw)/ })).toHaveCount(0);
    });
  });
}
