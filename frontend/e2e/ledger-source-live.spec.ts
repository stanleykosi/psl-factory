import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

// F-104: the ledger source (SCR-58 part 1) on the live work item, on the live shapes (mock/ledger-source-live.mjs), at 1440 and 390.
// Sample data only. No QuickBooks call is made. The request log is the browser's own; the multipart bytes are checked here, not in jsdom.
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
const PNG = { name: 'qb-proof.png', mimeType: 'image/png', buffer: Buffer.alloc(2048, 7) };

test.beforeEach(async ({ request }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
});

type Logged = { method: string; path: string; type: string; text: string };
const track = (page: Page) => {
  const log: Logged[] = [];
  page.on('request', (r) => {
    if (r.url().includes('/api/')) log.push({ method: r.method(), path: new URL(r.url()).pathname, type: r.headers()['content-type'] ?? '', text: r.method() === 'POST' ? (r.postDataBuffer()?.toString('latin1') ?? '') : '' });
  });
  return { writes: () => log.filter((l) => l.method === 'POST') };
};
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
const clean = async (page: Page) => {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
};
const GONE = /Ask Chidi|Completeness|Captured by|Observed by|re-check|Correct\b/;

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(label, () => {
    test.use({ viewport });
    const shot = (page: Page, name: string) => page.screenshot({ path: `${process.env.SHOTS ?? '/tmp'}/ledger-${name}-${viewport.width}.png`, fullPage: true });

    test('8101 investigating: the source rows and the finding; no form, no Chidi card; no write after load and a 12 s poll window', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/8101');
      await expect(main.getByText('The source', { exact: true })).toBeVisible();
      for (const text of ['QuickBooks', 'JE-7741', 'REALM-4410', 'Kora Logistics Ltd', 'ada.okafor', 'Reported as posted', '2026-10']) await expect(main.getByText(text).first()).toBeVisible();
      await expect(main.getByText('Chidi is checking the source.')).toBeVisible();
      await expect(main.getByRole('button', { name: /Record observation|Approve|Reject/ })).toHaveCount(0);
      await expect(main.getByText(GONE)).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await shot(page, 'investigating');
      await clean(page);
      await page.waitForTimeout(12_000);
      expect(t.writes()).toHaveLength(0);
    });

    test('8102 observe: records with two requests in order, a multipart proof, and the observation from the re-read', async ({ page, request }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/8102');
      await expect(main.getByText('Record what you found')).toBeVisible();
      const record = main.getByRole('button', { name: 'Record observation' });
      await expect(record).toBeDisabled();
      expect(await noSideScroll(page)).toBe(true);
      await shot(page, 'observe');
      await clean(page);
      await main.getByRole('combobox', { name: 'What you found' }).click();
      await page.getByRole('option', { name: 'Found', exact: true }).click();
      await expect(record).toBeDisabled();
      await main.locator('input[type=file]').setInputFiles(PNG);
      await expect(record).toBeEnabled();
      await record.click();
      await expect(main.getByText('What was observed')).toBeVisible();
      const writes = t.writes();
      expect(writes.map((w) => w.path.replace(/^\/api\/v1\//, '').replace(/projects\/[^/]+/, 'projects/{case}'))).toEqual(['projects/{case}/incumbent-evidence', 'work/8102/incumbent-reference/observations']);
      expect(JSON.parse(writes[0].text)).toMatchObject({ kind: 'quickbooks_verification', case_revision: 41, value: { state: 'found', incumbent_version: null, source_reference: 'JE-7741', realm: 'REALM-4410' } });
      // the browser does not hand back a multipart body, so the mock reports the parts it received
      expect(writes[1].type).toMatch(/^multipart\/form-data; boundary=/);
      const seen = (await (await request.get(`${MOCK}/__mock/ledger-log`)).json()) as { fields: Record<string, string>; files: Record<string, { filename: string }>; type: string }[];
      expect(seen).toHaveLength(1);
      expect(Object.keys(seen[0].fields).sort()).toEqual(['case_revision', 'evidence_id', 'expected_revision', 'lineage_id', 'outcome']);
      expect(seen[0].fields).toMatchObject({ expected_revision: '8', case_revision: '41', lineage_id: '11', outcome: 'found' });
      expect(Number(seen[0].fields.evidence_id)).toBeGreaterThan(0);
      expect(seen[0].files.file.filename).toBe('qb-proof.png');
      await expect(main.getByRole('link', { name: 'Proof attached' })).toHaveAttribute('href', '/api/v1/work/8102/incumbent-reference/observations/31');
      await expect(main.getByRole('button', { name: 'Record observation' })).toHaveCount(0);
    });

    test('8102 observe: a file that is not a PNG or PDF is refused with no request', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/8102');
      await expect(main.getByText('Record what you found')).toBeVisible();
      await main.locator('input[type=file]').setInputFiles({ name: 'run.exe', mimeType: 'application/octet-stream', buffer: Buffer.from('x') });
      await expect(main.getByRole('button', { name: 'Record observation' })).toBeDisabled();
      expect(t.writes()).toHaveLength(0);
    });

    test('8103 review: the observation, the proof link, both buttons; Approve sends one body with the contract fields', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/8103');
      await expect(main.getByText('What was observed')).toBeVisible();
      await expect(main.getByText('Found', { exact: true })).toBeVisible();
      await expect(main.getByRole('link', { name: 'Proof attached' })).toHaveAttribute('href', '/api/v1/work/8103/incumbent-reference/observations/31');
      const approve = main.getByRole('button', { name: 'Approve reference' });
      await expect(approve).toBeDisabled();
      await expect(main.getByRole('button', { name: 'Reject' })).toBeDisabled();
      expect(await noSideScroll(page)).toBe(true);
      await shot(page, 'review');
      await clean(page);
      await main.getByRole('radio', { name: /QuickBooks verification/ }).check();
      await main.getByLabel('Reason').fill('Matches the proof.');
      await expect(approve).toBeEnabled();
      await approve.click();
      await expect(main.getByText('Ada Okafor approved it')).toBeVisible();
      const writes = t.writes();
      expect(writes).toHaveLength(1);
      expect(JSON.parse(writes[0].text)).toEqual({ action: 'review', expected_revision: 8, case_revision: 41, check_id: 31, evidence_id: 71, verdict: 'approve', reason: 'Matches the proof.' });
      await expect(main.getByText(/Posting performed/)).toBeVisible();
    });

    test('8104 held: the hold line and no verdict button, evidence list or reason field', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/8104');
      await expect(main.getByText('Someone who didn’t capture or observe this source has to review it.')).toBeVisible();
      await expect(main.getByRole('button', { name: /Approve|Reject/ })).toHaveCount(0);
      await expect(main.getByLabel('Reason')).toHaveCount(0);
      await expect(main.getByRole('radio')).toHaveCount(0);
      await clean(page);
    });

    test('8105 rejected: the reviewer, the reason in quotes and the observe form again; no Correct, no re-check', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/8105');
      await expect(main.getByText('Ada Okafor rejected it: “The screenshot shows JE-7714, not JE-7741.”')).toBeVisible();
      await expect(main.getByRole('button', { name: 'Record observation' })).toBeVisible();
      await expect(main.getByText(GONE)).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await shot(page, 'rejected');
      await clean(page);
    });

    test('8106 verified: Posting performed No, Authenticity certified No, Reference recorded Yes; no Completeness, no amount', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/8106');
      await expect(main.getByText('Posting performed')).toBeVisible();
      await expect(main.locator('dt', { hasText: 'Posting performed' }).locator('xpath=following-sibling::dd[1]')).toHaveText('No');
      await expect(main.locator('dt', { hasText: 'Authenticity certified' }).locator('xpath=following-sibling::dd[1]')).toHaveText('No');
      await expect(main.locator('dt', { hasText: 'Reference recorded' }).locator('xpath=following-sibling::dd[1]')).toContainText('Yes');
      await expect(main.getByText(GONE)).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await shot(page, 'verified');
      await clean(page);
    });

    test('8108 nulls read Not recorded', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/8108');
      await expect(main.getByText('Not recorded').first()).toBeVisible();
      await expect(main.getByText('Not recorded')).toHaveCount(3);
    });

    test('8109 is unavailable', async ({ page }) => {
      await page.goto('/work/8109');
      await expect(page.getByText('This record is unavailable.').first()).toBeVisible();
    });

    test('8110: the first write answers 409; the page says it changed and sends nothing more by itself', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/8110');
      await expect(main.getByText('Record what you found')).toBeVisible();
      await main.getByRole('combobox', { name: 'What you found' }).click();
      await page.getByRole('option', { name: 'Found', exact: true }).click();
      await main.locator('input[type=file]').setInputFiles(PNG);
      await main.getByRole('button', { name: 'Record observation' }).click();
      await expect(main.getByText('This changed while you were working. Showing the latest version.')).toBeVisible();
      await page.waitForTimeout(1500);
      expect(t.writes()).toHaveLength(1);
    });

    test('a lost evidence answer or a 403 forbidden: "You can’t do this." and never the server’s words', async ({ page, context }) => {
      await context.addCookies([{ name: 'psl_mock_scenario', value: 'w403', url: test.info().project.use.baseURL! }]);
      const main = page.locator('main#main');
      await page.goto('/work/8103');
      await main.getByRole('radio', { name: /QuickBooks verification/ }).check();
      await main.getByLabel('Reason').fill('Matches the proof.');
      await main.getByRole('button', { name: 'Approve reference' }).click();
      await expect(main.getByText('You can’t do this.')).toBeVisible();
      await expect(main.getByText(/independent reviewer can do this/)).toHaveCount(0);
    });
  });
}
