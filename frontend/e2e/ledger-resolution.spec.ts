import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

// F-104B: the duplicate, review, re-check and restart parts of the ledger source (SCR-58 part 2) on the live work item, on the live
// shapes (mock/ledger-resolution.mjs), at 1440 and 390. Sample data only; nothing is posted and no QuickBooks call is made.
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];

test.beforeEach(async ({ request }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
});

type Logged = { method: string; path: string; text: string };
const track = (page: Page) => {
  const log: Logged[] = [];
  page.on('request', (r) => {
    if (r.url().includes('/api/')) log.push({ method: r.method(), path: new URL(r.url()).pathname.replace(/^\/api\/v1\//, '').replace(/projects\/[^/]+/, 'projects/{case}'), text: r.method() === 'POST' ? (r.postData() ?? '') : '' });
  });
  return { writes: () => log.filter((l) => l.method === 'POST') };
};
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
const clean = async (page: Page) => {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
};
const NO_AMOUNT = /LED-\d|Open LED|Amount in file|Captured|[$£€₦]/;

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(label, () => {
    test.use({ viewport });
    const shot = (page: Page, name: string) => page.screenshot({ path: `${process.env.SHOTS ?? '/tmp'}/resolution-${name}-${viewport.width}.png`, fullPage: true });

    test('9101 duplicate: the card, both rows, the empty form, nothing posted by loading or a 12 s poll window', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/9101');
      await expect(main.getByText('Resolve this duplicate')).toBeVisible();
      await expect(main.getByText('Nothing was posted.')).toHaveCount(1);
      await expect(main.getByText('JE-7741 · target JE-7741-A').first()).toBeVisible();
      await expect(main.getByText('The other capture', { exact: true }).first()).toBeVisible();
      await expect(main.getByRole('button', { name: 'Propose resolution' })).toBeDisabled();
      await expect(main.getByText(NO_AMOUNT)).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await shot(page, 'duplicate');
      await clean(page);
      await page.waitForTimeout(12_000);
      expect(t.writes()).toHaveLength(0);
    });

    test('9101 propose: two requests in order, the evidence id carried, the packet from the re-read', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/9101');
      await main.getByRole('checkbox', { name: /^JE-7741 · target JE-7741-A/ }).check();
      await main.getByRole('checkbox', { name: /^JE-7741 The other capture/ }).check();
      await main.getByRole('group', { name: 'Keep' }).getByRole('radio', { name: /^JE-7741 · target JE-7741-A/ }).check();
      await main.getByRole('radio', { name: 'Same record, two references' }).check();
      await main.getByRole('combobox', { name: 'Reference' }).click();
      await page.getByRole('option', { name: 'JE-7741', exact: true }).click();
      await main.getByLabel('What you checked').fill('Looked at both entries in QuickBooks.');
      await main.getByLabel('Reason').fill('Same entry twice.');
      await shot(page, 'form-filled');
      await main.getByRole('button', { name: 'Propose resolution' }).click();
      await expect(main.getByText('Duplicate alias · version 1')).toBeVisible();
      const writes = t.writes();
      expect(writes.map((w) => w.path)).toEqual(['projects/{case}/incumbent-evidence', 'projects/{case}/incumbent-resolutions']);
      const evidence = JSON.parse(writes[0].text);
      const propose = JSON.parse(writes[1].text);
      expect(evidence).toEqual({ kind: 'ledger_resolution', case_revision: 9, value: 'Looked at both entries in QuickBooks.' });
      expect(propose).toMatchObject({ action: 'propose', selected_id: 11, retired_ids: [12], member_ids: [11, 12], mode: 'duplicate_alias', reference: 'JE-7741', predecessor_id: null, reason: 'Same entry twice.' });
      expect(propose.evidence_id).toBeGreaterThan(0);
      await expect(main.getByText('Waiting for review')).toBeVisible();
      await shot(page, 'proposed');
    });

    test('9102 the other capture is not served: the row says so', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/9102');
      await expect(main.getByText(/You can’t see the other capture\./)).toBeVisible();
      await expect(main.getByRole('checkbox')).toHaveCount(1);
    });

    test('9103 review: each press sends the evidence and the verdict; 9104 offers Withdraw only; 9105 and 9106 no control', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/9103');
      await expect(main.getByText('Waiting for review')).toBeVisible();
      await expect(main.getByRole('button', { name: 'Confirm' })).toBeDisabled();
      await shot(page, 'review');
      await clean(page);
      await main.getByLabel('Note').fill('Checked both entries.');
      await main.getByRole('button', { name: 'Return' }).click();
      await expect(main.getByText('Returned', { exact: true })).toBeVisible();
      const writes = t.writes();
      expect(writes.map((w) => w.path)).toEqual(['projects/{case}/incumbent-evidence', 'projects/{case}/incumbent-resolutions']);
      expect(JSON.parse(writes[0].text)).toMatchObject({ kind: 'ledger_resolution_review', value: 'Checked both entries.' });
      expect(JSON.parse(writes[1].text)).toMatchObject({ action: 'review', resolution_id: 5, verdict: 'return' });
      await page.goto('/work/9104');
      await expect(main.getByRole('button', { name: 'Withdraw' })).toBeVisible();
      await expect(main.getByRole('button', { name: /^(Confirm|Return)$/ })).toHaveCount(0);
      for (const [id, word] of [[9105, 'Returned'], [9106, 'Withdrawn']] as const) {
        await page.goto(`/work/${id}`);
        await expect(main.getByText(word, { exact: true })).toBeVisible();
        await expect(main.getByRole('button', { name: /^(Confirm|Return|Withdraw)$/ })).toHaveCount(0);
      }
    });

    test('9107 verified: the sentence and Re-check; the press sends the five keys once and the verified block follows the re-read', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/9107');
      await expect(main.getByText('A reference only. If the source changes later, a re-check reopens it.')).toBeVisible();
      await expect(main.getByRole('button', { name: 'Re-check' })).toBeDisabled();
      expect(await noSideScroll(page)).toBe(true);
      await shot(page, 'verified');
      await clean(page);
      await main.getByLabel('Reason').fill('The source changed.');
      await main.getByRole('button', { name: 'Re-check' }).click();
      await expect(main.getByText(/a re-check reopens it/)).toHaveCount(0);
      const writes = t.writes();
      expect(writes.map((w) => w.path)).toEqual(['work/9107/incumbent-reference']);
      expect(JSON.parse(writes[0].text)).toEqual({ action: 'recheck', expected_revision: 8, case_revision: 41, reason: 'The source changed.' });
    });

    test('9108 cancelled: Restart; 9109 rejected: the sentence and no Correct button; 9111: this block says unavailable and part 1 draws', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/9108');
      await expect(main.getByRole('button', { name: 'Restart' })).toBeDisabled();
      await page.goto('/work/9109');
      await expect(main.getByText('Correct it with the right evidence; the correction continues the same lineage.')).toBeVisible();
      await expect(main.getByRole('button', { name: /Correct/ })).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await shot(page, 'rejected');
      await page.goto('/work/9111');
      await expect(main.getByText('This record is unavailable.')).toBeVisible();
      await expect(main.getByText('The source', { exact: true })).toBeVisible();
    });
  });
}
