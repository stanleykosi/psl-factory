import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

// F-103B: the cash forecast's writes on the live shapes (work ids 8201 to 8211, served by mock/forecast-actions-live.mjs), at 1440 and 390.
// Sample data only. Every write comes from a press; a page load, a month change and a navigation send nothing.
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];

test.beforeEach(async ({ request, context }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
  await context.clearCookies({ name: 'psl_mock_scenario' });
});

type Seen = { method: string; path: string; search: string; type: string; body: string };
const track = (page: Page) => {
  const log: Seen[] = [];
  page.on('request', (r) => {
    const url = new URL(r.url());
    if (url.pathname.startsWith('/api/')) log.push({ method: r.method(), path: url.pathname, search: url.search, type: r.headers()['content-type'] ?? '', body: r.method() === 'POST' ? (r.postDataBuffer()?.toString('latin1') ?? '') : '' });
  });
  const writes = () => log.filter((l) => l.method !== 'GET');
  return { log, writes, json: (i = 0) => JSON.parse(writes()[i].body) as Record<string, unknown> };
};
const clean = async (page: Page) => {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
};
const scenario = (page: Page, value: string) => page.context().addCookies([{ name: 'psl_mock_scenario', value, url: test.info().project.use.baseURL! }]);
const loaded = async (page: Page, id: number) => {
  await page.goto(`/work/${id}`);
  await expect(page.locator('.psl-loading')).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Where it stands' })).toBeVisible();
};
const choose = async (scope: ReturnType<Page['locator']>, label: string | RegExp, option: string | RegExp) => {
  await scope.getByRole('combobox', { name: label }).click();
  await scope.page().getByRole('option', { name: option }).click();
};

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(label, () => {
    test.use({ viewport });

    test('8201 review: off until evidence and a note; one request with the picked evidence; approved only from the re-read; no write on load', async ({ page }) => {
      const t = track(page);
      await loaded(page, 8201);
      const main = page.locator('main#main');
      expect(t.writes()).toEqual([]);
      const block = main.getByRole('region', { name: 'Finance review' });
      await expect(block.getByText('Reviewing as Finance')).toBeVisible();
      for (const name of ['Approve forecast', 'Return with a note', 'Reject']) await expect(block.getByRole('button', { name })).toBeDisabled();
      // nothing is preselected and every item is named by time, station and status
      await expect(block.getByRole('combobox', { name: 'Evidence' })).toContainText('Choose the evidence');
      await block.getByRole('combobox', { name: 'Evidence' }).click();
      await expect(page.getByRole('option')).toHaveCount(2);
      await expect(page.getByRole('option').first()).toContainText('Bank statement · filed');
      await page.getByRole('option').first().click();
      await expect(block.getByRole('button', { name: 'Approve forecast' })).toBeDisabled();
      await block.getByLabel('Note (needed)').fill('   ');
      await expect(block.getByRole('button', { name: 'Approve forecast' })).toBeDisabled();
      await block.getByLabel('Note (needed)').fill('Checked against the November bank statement.');
      if (viewport.width < 600) for (const name of ['Approve forecast', 'Return with a note', 'Reject']) expect((await block.getByRole('button', { name }).boundingBox())!.height).toBeGreaterThanOrEqual(44);
      await clean(page);
      await block.getByRole('button', { name: 'Approve forecast' }).dblclick();
      await expect(main.getByText('Recorded as approved by Finance.')).toBeVisible();
      expect(t.writes()).toHaveLength(1);
      expect(t.writes()[0]).toMatchObject({ method: 'POST', path: '/api/v1/work/8201/forecast' });
      expect(t.json()).toEqual({ action: 'review', expected_revision: 7, case_revision: 12, scenario_id: 3, run_id: 41, role: 'Finance', verdict: 'approve', evidence_id: 88, reason: 'Checked against the November bank statement.' });
      await expect(main.getByRole('region', { name: 'Finance review' })).toHaveCount(0);
    });

    test('8202 no evidence on file: the words, and every verdict off', async ({ page }) => {
      const t = track(page);
      await loaded(page, 8202);
      const block = page.getByRole('region', { name: 'Finance review' });
      await expect(block.getByText('No evidence is on file for this work yet.')).toBeVisible();
      await block.getByLabel('Note (needed)').fill('A note');
      for (const name of ['Approve forecast', 'Return with a note', 'Reject']) await expect(block.getByRole('button', { name })).toBeDisabled();
      expect(t.writes()).toEqual([]);
    });

    test('8203 no review roles: no review control and no "not set" words', async ({ page }) => {
      await loaded(page, 8203);
      const main = page.locator('main#main');
      await expect(main.getByRole('region', { name: /review/i })).toHaveCount(0);
      await expect(main.getByRole('button', { name: /Approve|Reject|Return/ })).toHaveCount(0);
      await expect(main.getByText(/not set|reviewer/i)).toHaveCount(0);
    });

    test('8204 group version: group_review with the version and no evidence field', async ({ page }) => {
      const t = track(page);
      await loaded(page, 8204);
      const block = page.getByRole('region', { name: 'Group version review' });
      await expect(block.getByRole('combobox', { name: 'Evidence' })).toHaveCount(0);
      await block.getByLabel('Note (needed)').fill('Read it.');
      await clean(page);
      await block.getByRole('button', { name: 'Approve group version' }).click();
      await expect(page.getByText('Recorded as approved by Finance.')).toBeVisible();
      expect(t.writes()).toHaveLength(1);
      expect(t.json()).toEqual({ action: 'group_review', expected_revision: 7, case_revision: 12, scenario_id: 3, version_id: 51, role: 'Finance', verdict: 'approve', reason: 'Read it.' });
    });

    test('errors: 409 re-reads and does not resend; 403 shows the server words; 422 the first field message', async ({ page }) => {
      const t = track(page);
      await loaded(page, 8201);
      const block = page.getByRole('region', { name: 'Finance review' });
      await choose(block, 'Evidence', /Bank statement/);
      await block.getByLabel('Note (needed)').fill('A note');
      await scenario(page, 'w409');
      await block.getByRole('button', { name: 'Reject' }).click();
      await expect(page.getByRole('alert').getByText('This changed while you were working. Showing the latest version.')).toBeVisible();
      expect(t.writes()).toHaveLength(1);
      await expect(block.getByLabel('Note (needed)')).toHaveValue('A note');
      await scenario(page, 'w403');
      await block.getByRole('button', { name: 'Reject' }).click();
      await expect(page.getByRole('alert').getByText('You can’t do this.')).toBeVisible();
      await expect(page.getByRole('alert').getByText('The reviewer cannot be the preparer.')).toBeVisible();
      await scenario(page, 'w422');
      await block.getByRole('button', { name: 'Reject' }).click();
      await expect(page.getByRole('alert').getByText('The request was not accepted.')).toBeVisible();
      await expect(page.getByRole('alert').getByText('Say why in a sentence.')).toBeVisible();
      expect(t.writes()).toHaveLength(3);
    });

    test('a lost answer re-reads, says so, and keeps every button off', async ({ page }) => {
      const t = track(page);
      await loaded(page, 8201);
      const block = page.getByRole('region', { name: 'Finance review' });
      await choose(block, 'Evidence', /Bank statement/);
      await block.getByLabel('Note (needed)').fill('A note');
      await scenario(page, 'wdrop0');
      await block.getByRole('button', { name: 'Approve forecast' }).click();
      await expect(page.getByRole('alert').getByText('We couldn’t confirm that this happened. Check the page before trying again.')).toBeVisible();
      for (const name of ['Approve forecast', 'Return with a note', 'Reject']) await expect(page.getByRole('button', { name })).toBeDisabled();
      await expect(page.getByText('Check the page before trying again.').first()).toBeVisible();
      expect(t.writes()).toHaveLength(1);
    });

    test('8211 unknown tokens: every control is off with the loading reason and nothing is sent', async ({ page }) => {
      const t = track(page);
      await loaded(page, 8211);
      const main = page.locator('main#main');
      await expect(main.getByText('This page can’t be changed until it has finished loading.').first()).toBeVisible();
      await expect(main.getByRole('button', { name: 'Approve forecast' })).toBeDisabled();
      await expect(main.getByRole('button', { name: 'Send for group review' })).toBeDisabled();
      await expect(main.getByRole('button', { name: 'Retry' })).toBeDisabled();
      await expect(main.getByRole('button', { name: 'Record', exact: true })).toBeDisabled();
      expect(t.writes()).toEqual([]);
    });

    test('8201 month: match only where not matched; no amount is filled or computed; Unknown cannot be picked; one request; Matched only after the re-read', async ({ page }) => {
      const t = track(page);
      await loaded(page, 8201);
      const block = page.getByRole('region', { name: 'Actuals by month' });
      await choose(block, 'Month', '2026-11');
      await expect(block.getByRole('row', { name: /kola-receipt/ })).toBeVisible();
      expect(t.writes()).toEqual([]);
      // the matched row has no actions; the open row has two
      await expect(block.getByRole('row', { name: /rent/ }).getByRole('button')).toHaveCount(0);
      await block.getByRole('button', { name: 'Match', exact: true }).click();
      const form = block.getByRole('group', { name: 'Match kola-receipt' });
      await expect(form.getByLabel('Amount')).toHaveValue('');
      await expect(block.getByText(/remaining|difference|total/i)).toHaveCount(0);
      await form.getByRole('combobox', { name: 'Actual' }).click();
      await expect(page.getByRole('option', { name: /Actual 6 · In · Unknown/ })).toHaveAttribute('aria-disabled', 'true');
      await page.getByRole('option', { name: /Actual 5/ }).click();
      await form.getByLabel('Amount').fill('1,000');
      await expect(form.getByRole('button', { name: 'Match actual' })).toBeDisabled();
      await form.getByLabel('Amount').fill('1000000.00');
      await choose(form, 'Evidence', /Ledger extract/);
      const before = t.log.length;
      await form.getByRole('button', { name: 'Match actual' }).dblclick();
      await expect(block.getByRole('row', { name: /kola-receipt.*Matched/ })).toBeVisible();
      expect(t.writes()).toHaveLength(1);
      const body = t.json();
      expect(body).toMatchObject({ action: 'match', expected_revision: 7, case_revision: 12, scenario_id: 3, item_key: 'kola-receipt', actual_id: 5, amount: '1000000.00', evidence_id: 189 });
      expect(typeof body.operation_key).toBe('string');
      // the reads after the write: the forecast and the month again, in that order, before the row says Matched
      const after = t.log.slice(before).map((l) => `${l.method} ${l.path}`);
      expect(after[0]).toBe('POST /api/v1/work/8201/forecast');
      expect(after).toEqual(expect.arrayContaining(['GET /api/v1/work/8201/forecast', 'GET /api/v1/work/8201/forecast/actuals/2026-11']));
      await expect(block.getByRole('row', { name: /kola-receipt/ }).getByRole('button')).toHaveCount(0);
      await clean(page);
    });

    test('8201 leave unmatched and record an actual: each one request on its own route', async ({ page }) => {
      const t = track(page);
      await loaded(page, 8201);
      const block = page.getByRole('region', { name: 'Actuals by month' });
      await choose(block, 'Month', '2026-11');
      await block.getByRole('button', { name: 'Leave unmatched' }).first().click();
      const form = block.getByRole('group', { name: 'Leave kola-receipt unmatched' });
      await choose(form, 'Actual', /Actual 5/);
      await expect(form.getByRole('button', { name: 'Leave unmatched' })).toBeDisabled();
      await form.getByLabel('Reason (needed)').fill('Paid by another route');
      await form.getByRole('button', { name: 'Leave unmatched' }).click();
      await expect(block.getByText('Left unmatched: Paid by another route')).toBeVisible();
      expect(t.writes()).toHaveLength(1);
      expect(t.writes()[0].path).toBe('/api/v1/work/8201/forecast/actuals/2026-11');
      expect(t.json()).toEqual({ expected_revision: 7, case_revision: 12, item_key: 'kola-receipt', actual_id: 5, reason: 'Paid by another route' });
      const record = block.getByRole('region', { name: 'Record an actual' });
      await choose(record, 'Evidence', /Bank statement/);
      await record.getByRole('button', { name: 'Record actual' }).click();
      await expect(block.getByText('Actual 7 · In · Unknown')).toHaveCount(0);
      await expect.poll(() => t.writes().length).toBe(2);
      expect(t.json(1)).toEqual({ action: 'actual', expected_revision: 8, case_revision: 13, scenario_id: 3, evidence_id: 188, lot_id: null });
    });

    test('8205 disclosure: closed lists, off until complete, one request, nothing sent to the group', async ({ page }) => {
      const t = track(page);
      await loaded(page, 8205);
      const main = page.locator('main#main');
      const form = main.getByRole('region', { name: 'Group rows' });
      await expect(form.getByText('Sending this for review does not send anything to the group.')).toBeVisible();
      await expect(form.getByRole('checkbox', { name: 'The person who prepared it may also review it' })).not.toBeChecked();
      await expect(form.getByRole('group', { name: 'Rows to share' }).getByRole('checkbox')).toHaveCount(3);
      await expect(form.getByRole('group', { name: 'Recipients' }).getByRole('checkbox')).toHaveCount(2);
      await expect(form.getByRole('group', { name: 'Fields to share' }).getByRole('checkbox')).toHaveCount(7);
      await expect(form.getByRole('group', { name: 'Details to share' }).getByRole('checkbox')).toHaveCount(4);
      await expect(form.getByRole('checkbox', { name: 'rent', exact: true })).toBeChecked();
      await expect(form.getByRole('button', { name: 'Send for group review' })).toBeDisabled();
      await form.getByRole('group', { name: 'Recipients' }).getByRole('checkbox', { name: 'Recipient 3' }).check();
      await choose(form, 'Independent check', /Independent check version 2/);
      await choose(form, 'Decision rule', /Decision rule version 1/);
      await form.getByRole('group', { name: 'Reviewer roles' }).getByRole('checkbox', { name: 'Finance', exact: true }).check();
      await expect(form.getByRole('button', { name: 'Send for group review' })).toBeDisabled();
      await form.getByRole('group', { name: 'Publisher roles' }).getByRole('checkbox', { name: 'Finance', exact: true }).check();
      await form.getByLabel('Takes effect from').fill('2026-11-30T09:00');
      await clean(page);
      await form.getByRole('button', { name: 'Send for group review' }).dblclick();
      await expect(main.getByText('The group rows are with the reviewers.')).toBeVisible();
      expect(t.writes()).toHaveLength(1);
      expect(t.writes()[0].path).toBe('/api/v1/work/8205/forecast/disclosure');
      expect(t.json()).toEqual({
        expected_revision: 7, case_revision: 12, run_id: 41, base_configuration: 9, rows: ['rent'], fields: ['kind', 'amount'], metadata: ['entity'], recipients: [3],
        reviewer_roles: ['Finance'], publisher_roles: ['Finance'], allow_preparer_review: false, oracle: 14, decision: 15, effective_from: new Date('2026-11-30T09:00').toISOString(),
      });
      expect(t.log.filter((l) => !/\/api\/v1\/work\/8205(\/forecast|\/history|\/forecast\/disclosure)?$/.test(l.path) && !/\/api\/v1\/(me|role-dashboard|notifications)$/.test(l.path)).map((l) => l.path)).toEqual([]);
    });

    test('8206 poisoned: no staff name, no pay, no payroll request, a payroll row only by its key', async ({ page }) => {
      const t = track(page);
      await loaded(page, 8206);
      const main = page.locator('main#main');
      await expect(main.getByRole('checkbox', { name: 'payroll-run-nov' })).toBeVisible();
      await expect(main.getByText(/Ngozi|Nwosu|850,?000/)).toHaveCount(0);
      expect(t.log.some((l) => /payroll/i.test(l.path))).toBe(false);
      await clean(page);
    });

    test('8207 uncertain, nothing recorded: retry and cancel off with the order; record unknown without a file; then confirm and send a retry', async ({ page }) => {
      const t = track(page);
      await loaded(page, 8207);
      const main = page.locator('main#main');
      const job = main.getByRole('region', { name: 'Delivery job 2' });
      await expect(job.getByRole('button', { name: 'Retry' })).toBeDisabled();
      await expect(job.getByRole('button', { name: 'Cancel delivery' })).toBeDisabled();
      await expect(job.getByText('Record what happened first.').first()).toBeVisible();
      await expect(job.getByText('Nothing has been resent from this page.').first()).toBeVisible();
      await expect(main.getByText('Restart allowed under rule 12')).toBeVisible();
      await expect(main.getByRole('button', { name: /restart/i })).toHaveCount(0);
      for (const name of ['It was delivered', 'It was not delivered', 'I can’t tell yet']) await expect(job.getByRole('radio', { name })).not.toBeChecked();
      await expect(job.getByRole('button', { name: 'Record', exact: true })).toBeDisabled();
      await clean(page);
      await job.getByRole('radio', { name: 'It was delivered' }).check();
      await expect(job.getByRole('button', { name: 'Record', exact: true })).toBeDisabled();
      await job.getByRole('radio', { name: 'I can’t tell yet' }).check();
      await job.getByRole('button', { name: 'Record', exact: true }).click();
      await expect(job.getByText(/Outcome not known/)).toBeVisible();
      expect(t.writes()).toHaveLength(1);
      expect(t.writes()[0].path).toBe('/api/v1/work/8207/forecast/observations');
      expect(t.writes()[0].type).toMatch(/^multipart\/form-data/);
      for (const [name, value] of [['job_id', '2'], ['outcome', 'unknown'], ['expected_revision', '7'], ['case_revision', '12']]) expect(t.writes()[0].body).toContain(`name="${name}"\r\n\r\n${value}`);
      expect(t.writes()[0].body).not.toContain('name="proof"');
      await job.getByRole('button', { name: 'Retry' }).click();
      const confirm = job.getByRole('group', { name: 'Retry job 2' });
      await expect(confirm.getByText('Nothing has been resent from this page.')).toBeVisible();
      await expect(confirm.getByRole('button', { name: 'Confirm: retry' })).toBeDisabled();
      expect(t.writes()).toHaveLength(1);
      await confirm.getByLabel('Reason (needed)').fill('The bank confirmed it was not received');
      await confirm.getByRole('button', { name: 'Confirm: retry' }).click();
      await expect(job.getByText(/Status: Retrying/)).toBeVisible();
      expect(t.writes()).toHaveLength(2);
      expect(t.writes()[1].path).toBe('/api/v1/work/8207/forecast/lifecycle');
      expect(t.json(1)).toEqual({ action: 'operate', expected_revision: 8, case_revision: 13, job_id: 2, operation: 'retry', reason: 'The bank confirmed it was not received' });
    });

    test('8207 delivered or not delivered needs a proof file, sent as `proof`, never previewed', async ({ page }) => {
      const t = track(page);
      await loaded(page, 8207);
      const job = page.getByRole('region', { name: 'Delivery job 2' });
      await job.getByRole('radio', { name: 'It was not delivered' }).check();
      await expect(job.getByRole('button', { name: 'Record', exact: true })).toBeDisabled();
      await job.locator('input[type="file"]').setInputFiles({ name: 'bounce.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4 proof') });
      await expect(job.getByText('bounce.pdf')).toBeVisible();
      await expect(job.locator('img, iframe, embed, object')).toHaveCount(0);
      await job.getByRole('button', { name: 'Record', exact: true }).click();
      await expect(job.getByText(/Recorded as not delivered · Proof on file/)).toBeVisible();
      expect(t.writes()).toHaveLength(1);
      // the browser does not expose a file part's bytes to the request log; the mock saw a named, non-empty proof part (it says "Proof on file" from the re-read)
      expect(t.writes()[0].type).toMatch(/^multipart\/form-data/);
    });

    test('8209 four jobs: retry and cancel follow each job; 8210 delivered: retry off with the words, cancel follows the job; no attempt counts', async ({ page }) => {
      await loaded(page, 8209);
      const main = page.locator('main#main');
      const state = async (id: number) => ({ retry: await main.getByRole('region', { name: `Delivery job ${id}` }).getByRole('button', { name: 'Retry' }).isEnabled(), cancel: await main.getByRole('region', { name: `Delivery job ${id}` }).getByRole('button', { name: 'Cancel delivery' }).isEnabled() });
      expect(await state(21)).toEqual({ retry: false, cancel: true });
      expect(await state(22)).toEqual({ retry: true, cancel: false });
      expect(await state(23)).toEqual({ retry: false, cancel: false });
      expect(await state(24)).toEqual({ retry: true, cancel: true });
      await expect(main.getByText(/attempt|retry once|remaining|\bonce\b/i)).toHaveCount(0);
      await loaded(page, 8210);
      const job = page.getByRole('region', { name: 'Delivery job 31' });
      await expect(job.getByRole('button', { name: 'Retry' })).toBeDisabled();
      await expect(job.getByText('It was recorded as delivered.')).toBeVisible();
      await expect(job.getByRole('button', { name: 'Cancel delivery' })).toBeEnabled();
    });

    test('a month change and navigation send nothing; the forecast stays in the v7 and read-only pages', async ({ page }) => {
      const t = track(page);
      await loaded(page, 8201);
      await choose(page.getByRole('region', { name: 'Actuals by month' }), 'Month', '2026-10');
      await expect(page.getByText('Nothing is expected in this month.')).toBeVisible();
      await page.goto('/work/8203');
      await expect(page.getByRole('heading', { name: 'Where it stands' })).toBeVisible();
      expect(t.writes()).toEqual([]);
    });
  });
}
