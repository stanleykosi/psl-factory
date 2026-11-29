import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

// F-105: management accounts (SCR-53) on the live shapes (mock/accounts.mjs), at 1440 and 390. Sample data only. The intake page
// lists, holds and confirms; the work page draws the accounting boards. Nothing here posts or moves money.
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
const CASE = '00000000-0000-4000-8000-000000007450';

test.beforeEach(async ({ request }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
});

const track = (page: Page) => {
  const log: { method: string; path: string; type: string; body: Record<string, unknown>; raw: string }[] = [];
  page.on('request', (r) => {
    if (!r.url().includes('/api/') || r.method() !== 'POST') return;
    const type = r.headers()['content-type'] ?? '';
    const raw = r.postData() ?? '';
    log.push({ method: r.method(), path: new URL(r.url()).pathname, type, raw, body: type.startsWith('application/json') ? JSON.parse(raw || '{}') : {} });
  });
  return log;
};
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
const clean = async (page: Page) => {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
};
const GONE = /WHAT'S WRONG|File held until corrected|Period is 2026-09, you declared|Ada Okafor|\b412 rows\b|Control total ₦0/i;

async function chooseOption(page: Page, scope: ReturnType<Page['locator']>, name: string | RegExp, option: RegExp) {
  await scope.getByRole('combobox', { name }).click();
  await page.getByRole('option', { name: option }).click();
}

async function fillSubmit(page: Page) {
  const form = page.getByRole('form', { name: 'Submit a trial balance' });
  await form.getByLabel('Reference').fill('TB October');
  await form.getByLabel('Entity').fill('PSL Ltd');
  await form.getByLabel('Period').fill('2026-10');
  await form.getByLabel('Currency').fill('NGN');
  await form.getByLabel('Accounting basis').fill('IFRS');
  await form.getByRole('button', { name: /Extracted at/ }).click();
  await page.getByRole('button', { name: 'Use now' }).click();
  await form.getByRole('radio', { name: 'Partial' }).check();
  await chooseOption(page, form, 'Evidence for the trial balance', /Evidence 301/);
  await chooseOption(page, form, 'Source evidence', /Evidence 302/);
  return form;
}

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(label, () => {
    test.use({ viewport });

    test('the list is newest first; the held file shows its findings with lines and no row table; the legacy one shows its text', async ({ page }) => {
      await page.goto(`/projects/${CASE}/accounts`);
      const main = page.locator('main#main');
      await expect(main.getByRole('heading', { name: 'Submission 9001' })).toBeVisible();
      const titles = await main.getByRole('heading', { level: 3 }).allTextContents();
      expect(titles).toEqual(['Submission 9004', 'Submission 9003', 'Submission 9002', 'Submission 9001']);
      const held = main.locator('#submission-9001');
      await expect(held.getByText('The file wasn’t accepted.')).toBeVisible();
      await expect(held.getByText('2 findings. Nothing has started.')).toBeVisible();
      await expect(held.getByText('period_mismatch')).toBeVisible();
      await expect(held.getByText('Line 88')).toBeVisible();
      await expect(held.getByText('Line 212')).toBeVisible();
      await expect(main.locator('#submission-9004').getByText('Control total did not match')).toBeVisible();
      await expect(main.getByText(GONE)).toHaveCount(0);
      await expect(main.getByText('Not posted to the ledger.')).toBeVisible();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('the unit group has nothing chosen; Confirm waits for unit, note and evidence; it sends the live body and the first reads Replaced', async ({ page }) => {
      const log = track(page);
      await page.goto(`/projects/${CASE}/accounts`);
      const units = page.getByRole('form', { name: 'Confirm the units of submission 9002' });
      await expect(units.getByRole('radio', { name: 'Whole units' })).not.toBeChecked();
      await expect(units.getByRole('radio', { name: 'Thousands' })).not.toBeChecked();
      await expect(units.getByRole('radio', { name: 'Millions' })).not.toBeChecked();
      await expect(units.getByText('This is a new submission of the same file; the first one stays held.')).toBeVisible();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      const confirm = units.getByRole('button', { name: 'Confirm units' });
      await expect(confirm).toBeDisabled();
      await units.getByRole('radio', { name: 'Millions' }).check();
      await units.getByLabel('Note').fill('The total matches the source');
      await expect(confirm).toBeDisabled();
      await chooseOption(page, units, /^Evidence/, /Evidence 301/);
      await expect(confirm).toBeEnabled();
      await confirm.dblclick();
      await expect(page.locator('#submission-9002').getByText(/Replaced by a newer submission/)).toBeVisible();
      expect(log.filter((l) => /accounting-intake\/9002$/.test(l.path))).toHaveLength(1);
      expect(log[0].body).toEqual({ action: 'confirm_units', case_revision: 7, unit: 'millions_currency', evidence_id: 301, note: 'The total matches the source' });
      await expect(page.locator('#submission-9005')).toBeVisible();
      await expect(page.locator('#submission-9002').getByRole('button')).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
    });

    test('an accepted source starts the line once with an empty adjustment list and links to the work', async ({ page }) => {
      const log = track(page);
      await page.goto(`/projects/${CASE}/accounts`);
      const card = page.locator('#submission-9003');
      await card.getByRole('button', { name: 'Start management accounts' }).dblclick();
      await expect(card.getByRole('link', { name: 'Open the work' })).toHaveAttribute('href', '/work/7410');
      const starts = log.filter((l) => l.path === '/api/v1/work');
      expect(starts).toHaveLength(1);
      expect(starts[0].body).toMatchObject({ line: 'finance-accounts/v1', case_id: CASE, case_revision: 7, intake: { source_id: 501, adjustment_ids: [] } });
      expect(typeof starts[0].body.idempotency_key).toBe('string');
      expect(typeof starts[0].body.reference).toBe('string');
    });

    test('a submit with a blank control total sends null; the form says Not given', async ({ page }) => {
      const log = track(page);
      await page.goto(`/projects/${CASE}/accounts`);
      const form = await fillSubmit(page);
      await expect(form.getByText('Not given if left empty.')).toBeVisible();
      await form.getByRole('button', { name: 'Submit trial balance' }).click();
      await expect(page.getByText('Submitted.')).toBeVisible();
      const sent = log.filter((l) => /accounting-intake$/.test(l.path));
      expect(sent).toHaveLength(1);
      expect(sent[0].body).toMatchObject({ case_revision: 7, evidence_id: 301, context: { period: '2026-10', control_total: null, completeness: 'partial', source_evidence_id: 302 } });
      expect(sent[0].raw).toContain('"control_total":null');
      expect(sent[0].raw).not.toContain('"control_total":"0');
      expect(await noSideScroll(page)).toBe(true);
    });

    test('409 says it changed and keeps the typed values; 422 shows the message beside the period', async ({ page }) => {
      await page.goto('/projects/00000000-0000-4000-8000-000000007451/accounts');
      let form = await fillSubmit(page);
      await form.getByRole('button', { name: 'Submit trial balance' }).click();
      await expect(page.getByText('This changed while you were working. Check and submit again.')).toBeVisible();
      await expect(form.getByLabel('Reference')).toHaveValue('TB October');
      await page.goto('/projects/00000000-0000-4000-8000-000000007452/accounts');
      form = await fillSubmit(page);
      await form.getByRole('button', { name: 'Submit trial balance' }).click();
      await expect(form.getByText('Period must be YYYY-MM')).toBeVisible();
      await expect(form.getByLabel('Period')).toHaveAttribute('aria-invalid', 'true');
    });

    test('7401 investigating: the heading, the finding, the mapping with the null amount as Not recorded, paging, and no review controls', async ({ page }) => {
      await page.goto('/work/7401');
      const main = page.locator('main#main');
      await expect(main.getByText('Chidi is investigating the accounts.')).toBeVisible();
      await expect(main.getByText('Investigating October’s accounts')).toBeVisible();
      await expect(main.getByText('Not recorded')).toBeVisible();
      await expect(main.getByText('Not posted to the ledger')).toBeVisible();
      await expect(main.getByRole('button', { name: /review|publish|deliver|recheck|reassess/i })).toHaveCount(0);
      await main.getByRole('button', { name: 'Show more rows' }).click();
      await expect(main.getByText('6100 Office costs')).toBeVisible();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('7402 owner needed and 7403 setup needed', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/7402');
      await expect(main.getByText('No one can review.')).toBeVisible();
      await expect(main.getByText('No one holds Finance review rights for this entity.')).toBeVisible();
      await expect(main.getByRole('link', { name: 'Open delegation' })).toHaveAttribute('href', '/setup/delegation');
      await expect(main.getByText(GONE)).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await page.goto('/work/7403');
      await expect(main.getByText('Calculation is held.')).toBeVisible();
      await expect(main.getByText('Statement contract')).toBeVisible();
      await expect(main.getByText('BU metrics for allocation')).toBeVisible();
      await expect(main.getByText('Not set')).toHaveCount(2);
      await expect(main.getByRole('link', { name: 'Open Finance rules' })).toHaveAttribute('href', '/setup/rules/finance');
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('7404 returned: the reason in quotes, the scope, and the upload sends multipart with head 77 and decision 88', async ({ page, request }) => {
      const log = track(page);
      await page.goto('/work/7404');
      const main = page.locator('main#main');
      await expect(main.getByText('Returned for rework.')).toBeVisible();
      await expect(main.getByText('“Account 4105 includes October rent twice”')).toBeVisible();
      await expect(main.getByText(GONE)).toHaveCount(0);
      const form = main.getByRole('form', { name: 'Upload a corrected extract' });
      await expect(form.getByRole('button', { name: 'Upload corrected extract' })).toBeDisabled();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await form.locator('input[type=file]').setInputFiles({ name: 'tb-corrected.csv', mimeType: 'text/csv', buffer: Buffer.from('account,amount\n4100,12') });
      await form.getByLabel('Reference').fill('TB October v2');
      await form.getByRole('button', { name: /Extracted at/ }).click();
      await page.getByRole('button', { name: 'Use now' }).click();
          await form.getByRole('radio', { name: 'Complete' }).check();
      await chooseOption(page, form, 'Source evidence', /Evidence 302/);
      await form.getByRole('button', { name: 'Upload corrected extract' }).click();
      await expect(main.getByText(/Done\./)).toBeVisible();
      const sent = log.filter((l) => /corrected-extract$/.test(l.path));
      expect(sent).toHaveLength(1);
      // the browser sets the boundary itself
      expect(sent[0].type).toMatch(/^multipart\/form-data; boundary=/);
      // the browser's multipart body, as the mock read it
      const seen = ((await (await request.get(`${MOCK}/__mock/accounts-log`)).json()) as { route: string; fields: Record<string, string>; file: string }[]).filter((l) => l.route === 'corrected');
      expect(seen).toHaveLength(1);
      expect(seen[0].fields).toMatchObject({ head_id: '77', decision_id: '88', case_revision: '7', source_evidence_id: '302', completeness: 'complete', reference: 'TB October v2' });
      expect(seen[0].fields.idempotency_key).toBeTruthy();
      expect(seen[0].fields).not.toHaveProperty('control_total');
      expect(seen[0].fields).not.toHaveProperty('action');
      expect(seen[0].file).toBe('tb-corrected.csv');
      await expect(main.getByText('Returned for rework.')).toHaveCount(0);
    });

    test('7405 offers recheck and reassess; 7401 offers neither', async ({ page }) => {
      const log = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7405');
      await expect(main.getByRole('button', { name: 'Recheck reviewers' })).toBeVisible();
      await expect(main.getByRole('button', { name: 'Reassess' })).toBeDisabled();
      await main.getByLabel('Why reassess').fill('New information');
      await main.getByRole('button', { name: 'Recheck reviewers' }).click();
      await expect(main.getByText(/Done\./)).toBeVisible();
      await main.getByRole('button', { name: 'Reassess' }).click();
      await expect.poll(() => log.filter((l) => /accounting$/.test(l.path)).length).toBe(2);
      expect(log.filter((l) => /accounting$/.test(l.path)).map((l) => l.body.action)).toEqual(['recheck_reviewers', 'reassess']);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await page.goto('/work/7401');
      await expect(main.getByText('Chidi is investigating the accounts.')).toBeVisible();
      await expect(main.getByRole('button', { name: /Recheck reviewers|Reassess/ })).toHaveCount(0);
    });

    test('7499 reads "This record is unavailable."', async ({ page }) => {
      await page.goto('/work/7499');
      await expect(page.locator('main#main').getByText('This record is unavailable.').first()).toBeVisible();
    });
  });
}
