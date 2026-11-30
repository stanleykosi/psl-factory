import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

// F-138: the controls API 1.27 serves ids and lists for (closure proof, go-live reply proof, payroll review and withdraw proofs, payroll
// need, issue owner team and role), on the live shapes of their mocks, at 1440 and 390. Sample data only.
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;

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
const pick = async (scope: ReturnType<Page['locator']>, page: Page, label: string, option: string | RegExp) => {
  await scope.getByRole('combobox', { name: label }).click();
  await page.getByRole('option', { name: option }).click();
};

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(label, () => {
    test.use({ viewport });

    test('closure 6204: the decision proof is chosen from the served list and one POST carries it', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/6204');
      await expect(main.getByRole('button', { name: 'Close the project' })).toBeDisabled();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await pick(main, page, 'Proof to cite', 'closure report · version 1');
      await main.getByRole('button', { name: 'Close the project' }).click();
      await expect(main.getByText(/^Closed 26 Nov 2026$/).first()).toBeVisible();
      expect(t.writes()).toHaveLength(1);
      expect(t.writes()[0].body).toMatchObject({ kind: 'closure', version_id: 9601, evidence_id: 9602, verdict: 'approve' });
    });

    test('go-live 4423: a correction is held until a served reply record is chosen', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/4423');
      await main.getByRole('button', { name: 'Correct', exact: true }).click();
      await expect(main.getByRole('combobox', { name: 'Record of the client’s reply' })).toBeVisible();
      await expect(main.getByRole('button', { name: 'Correct this reply' })).toBeDisabled();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      expect(t.writes()).toEqual([]);
    });

    test('payroll 9413 and 9414: review and withdraw proofs come from the read', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/9413');
      await expect(main.getByRole('region', { name: 'Review input 1' })).toBeVisible();
      await expect(main.getByRole('button', { name: 'Approve' }).first()).toBeDisabled();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await page.goto('/work/9414');
      await expect(main.getByRole('region', { name: 'Withdraw the totals' })).toBeVisible();
      await expect(main.getByRole('button', { name: 'Withdraw totals' })).toBeDisabled();
      await expect(main.getByRole('combobox', { name: 'Proof to cite' })).toBeVisible();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      expect(t.writes()).toEqual([]);
    });

    test('issue 7911: team and role come from the served lists; one POST', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7911');
      const form = main.getByRole('region', { name: 'Set an owner' });
      await form.getByRole('button', { name: 'Set an owner' }).click();
      await expect(form.getByRole('radio', { name: 'An external team' })).toBeVisible();
      await expect(form.getByRole('button', { name: 'Set the owner' })).toBeDisabled();
      await form.getByRole('radio', { name: 'An external team' }).check();
      await pick(form, page, 'Team', 'Engineering');
      await pick(form, page, 'Role they record as', 'PM');
      await pick(form, page, 'Follow-up coordinator', 'Ada Okafor');
      await form.getByLabel('Reason').fill('Engineering owns the export service');
      await pick(form, page, 'Proof', 'Document · version 1');
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await form.getByRole('button', { name: 'Set the owner' }).click();
      await expect(main.getByText('Engineering').first()).toBeVisible();
      expect(t.writes()).toHaveLength(1);
      expect(t.writes()[0].body).toMatchObject({ mode: 'team', team_key: 'engineering', recorder_role: 'PM', recorder_id: 4, evidence_id: 41 });
    });
  });
}
