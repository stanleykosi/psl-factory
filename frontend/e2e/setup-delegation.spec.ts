import AxeBuilder from '@axe-core/playwright';
import { expect, test, type BrowserContext, type Locator, type Page } from '@playwright/test';

import { choose } from './controls';

// F-74: Setup delegation on the live shapes (mock/setup-live.mjs): the list, and adding a delegation as a draft with its proof, at 1440 and 390.
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
const ALPHA = '00000000-0000-4000-8000-000000007301';
const PDF = { name: 'decision.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4 signed decision') };
const DRAFT_TEXT = 'Saved as a draft. It does not take effect until it has been reviewed and put in force.';

test.use({ timezoneId: 'Africa/Lagos' });
test.beforeEach(async ({ request }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
});

async function as(context: BrowserContext, cookies: Record<string, string> = {}) {
  const url = test.info().project.use.baseURL!;
  await context.addCookies(Object.entries({ psl_mock_persona: 'admin', ...cookies }).map(([name, value]) => ({ name, value, url })));
}
const track = (page: Page) => {
  const log: { method: string; path: string; body: string }[] = [];
  page.on('request', (r) => {
    const url = new URL(r.url());
    if (url.pathname.startsWith('/api/') && r.method() !== 'GET') log.push({ method: r.method(), path: url.pathname, body: r.postData() ?? '' });
  });
  return log;
};
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
const clean = async (page: Page) => {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
};
const main = (page: Page) => page.locator('main#main');

/** The add form, wherever this viewport draws it: the panel on desktop, the sheet on a phone. */
async function fillForm(form: Locator, proof: 'upload' | 'existing') {
  await choose(form, 'Role', 'Finance lead');
  await expect(form.getByRole('combobox', { name: 'From' })).toBeEnabled();
  await choose(form, 'From', 'Ada Okafor');
  await choose(form, 'To', 'Tunde Bello');
  await form.getByLabel('Starts').fill('01 Dec 2026');
  await form.getByLabel('Starts').press('Tab');
  await form.getByLabel('Ends').fill('03 Dec 2026');
  await form.getByLabel('Ends').press('Tab');
  await form.getByLabel('Reason').fill('Training');
  if (proof === 'existing') {
    await choose(form, 'Proof', 'Recorded decision 41');
    return;
  }
  await choose(form, 'Proof', 'Upload a new signed decision');
  await form.locator('input[type=file]').setInputFiles(PDF);
  await form.getByLabel('Decision reference').fill('MD-2026-11');
}

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(label, () => {
    test.use({ viewport });
    const phone = viewport.width < 720;
    const open = async (page: Page) => {
      await page.getByRole('button', { name: 'Add delegation' }).click();
      return phone ? page.getByRole('dialog', { name: 'Add a delegation' }) : page.getByRole('complementary', { name: 'Add a delegation' });
    };

    test('the list: role, from, to, dates, reason and status; a missing name and a missing reason are not invented', async ({ page, context }) => {
      await as(context);
      await page.goto('/setup/delegation');
      await expect(page).toHaveURL(/company=PSL(\+|%20)Nigeria/);
      if (phone) {
        const cards = main(page).locator('.setup-phone .setup-card');
        await expect(cards).toHaveCount(2);
        await expect(cards.nth(0)).toContainText('Ada Okafor → Person not listed');
        await expect(cards.nth(0)).toContainText('Upcoming');
        await expect(cards.nth(1)).toContainText('Active');
      } else {
        const rows = main(page).locator('.setup-desktop table tbody tr');
        await expect(rows).toHaveCount(2);
        await expect(rows.nth(0).locator('td')).toHaveText(['Finance lead', 'Ada Okafor', 'Person not listed', '01 Dec', '08 Dec', 'Leave cover', 'Upcoming']);
        await expect(rows.nth(1).locator('td')).toHaveText(['Head of PMO', 'Chidi Eze', 'Ada Okafor', '20 Nov', '30 Nov', '', 'Active']);
      }
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('add: the file, the proof, then the draft in order; it is a draft, waits for review and the list is unchanged', async ({ page, context }) => {
      await as(context);
      await page.goto('/setup/delegation');
      const log = track(page);
      const form = await open(page);
      await fillForm(form, 'upload');
      await form.getByRole('button', { name: 'Save as draft' }).click();
      // the proof needs the person's own tick
      await expect(form.getByText('Tick to confirm you checked it.')).toBeVisible();
      expect(log).toEqual([]);
      await form.getByLabel('I checked this is the signed decision.').check();
      await form.getByRole('button', { name: 'Save as draft' }).click();
      await expect(main(page).getByText(DRAFT_TEXT)).toBeVisible();
      expect(log.map((l) => `${l.method} ${l.path}`)).toEqual([`POST /api/v1/cases/${ALPHA}/files`, `POST /api/v1/setup/${ALPHA}/decision-proofs`, `POST /api/v1/setup/${ALPHA}/delegations/drafts`]);
      expect(JSON.parse(log[1].body)).toEqual({ revision: 11, upload_id: 8001, checked: true, decision_reference: 'MD-2026-11' });
      const draft = JSON.parse(log[2].body);
      expect(draft).toMatchObject({ revision: 12, source_configuration: 600, role: 'Finance lead', principal: 11, delegate: 12, evidence: 41, reason: 'Training' });
      expect(draft.submission_key).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/);
      expect(draft.effective).toBe(draft.starts);
      expect(draft.starts).toBe('2026-12-01T00:00:00+01:00');
      expect(draft.ends).toBe('2026-12-03T23:59:59+01:00');
      const waiting = main(page).getByRole('region', { name: 'Waiting for review' });
      await expect(waiting.getByRole('button', { name: 'Mark reviewed' })).toBeVisible();
      await expect(waiting.getByRole('button')).toHaveCount(1);
      // not in force: the list still has only the two rows it had
      if (phone) await expect(main(page).locator('.setup-phone .setup-card')).toHaveCount(2);
      else await expect(main(page).locator('.setup-desktop table tbody tr')).toHaveCount(2);
      expect(await noSideScroll(page)).toBe(true);
    });

    test('a failed save and its retry carry the same submission key and make one draft; the proof is not recorded twice', async ({ page, context }) => {
      await as(context);
      await page.goto('/setup/delegation');
      const log = track(page);
      let failed = false;
      await page.route(`**/api/v1/setup/${ALPHA}/delegations/drafts`, (route) => {
        if (failed) return route.continue();
        failed = true;
        return route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ code: 'server_error', message: 'Something broke.' }) });
      });
      const form = await open(page);
      await fillForm(form, 'upload');
      await form.getByLabel('I checked this is the signed decision.').check();
      await form.getByRole('button', { name: 'Save as draft' }).click();
      await expect(form.getByText('We couldn’t confirm that this happened. Check the page before trying again.').first()).toBeVisible();
      // locked until the page has been read again
      await expect(form.getByRole('button', { name: 'Save as draft' })).toBeDisabled();
      await form.getByRole('button', { name: 'Check again' }).click();
      await form.getByRole('button', { name: 'Save as draft' }).click();
      await expect(main(page).getByText(DRAFT_TEXT)).toBeVisible();
      const drafts = log.filter((l) => l.path.endsWith('/delegations/drafts'));
      expect(drafts).toHaveLength(2);
      expect(JSON.parse(drafts[0].body).submission_key).toBe(JSON.parse(drafts[1].body).submission_key);
      expect(log.filter((l) => l.path.endsWith('/decision-proofs'))).toHaveLength(1);
      expect(log.filter((l) => l.path.endsWith('/files'))).toHaveLength(1);
    });

    test('a 422 marks the named field and keeps the entries; an unsupported or oversized file shows the file message', async ({ page, context }) => {
      await as(context);
      await page.goto('/setup/delegation');
      await page.route(`**/api/v1/setup/${ALPHA}/delegations/drafts`, (route) =>
        route.fulfill({ status: 422, contentType: 'application/json', body: JSON.stringify({ code: 'invalid_input', message: 'Check the delegation fields.', fields: [{ name: 'delegate', message: 'Choose a different person.' }] }) }),
      );
      const form = await open(page);
      await fillForm(form, 'existing');
      await form.getByRole('button', { name: 'Save as draft' }).click();
      await expect(form.getByText('Check this field: To.')).toBeVisible();
      await expect(form.getByText('Choose a different person.')).toBeVisible();
      await expect(form.getByLabel('Reason')).toHaveValue('Training');
      await expect(form.getByRole('combobox', { name: 'From' })).toContainText('Ada Okafor');
      await page.unroute(`**/api/v1/setup/${ALPHA}/delegations/drafts`);
      // a file the server refuses
      await as(context, { psl_mock_scenario: '413' });
      await choose(form, 'Proof', 'Upload a new signed decision');
      await form.locator('input[type=file]').setInputFiles(PDF);
      await form.getByLabel('Decision reference').fill('MD-2026-11');
      await form.getByLabel('I checked this is the signed decision.').check();
      await form.getByRole('button', { name: 'Save as draft' }).click();
      await expect(form.getByText('That file can’t be used. Choose a PDF within the size limit.')).toBeVisible();
    });
  });
}

test.describe('no permission', () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test('Add delegation is disabled with its reason and sends nothing', async ({ page, context }) => {
    await as(context, { psl_mock_setup: 'readonly' });
    await page.goto('/setup/delegation');
    const log = track(page);
    const add = main(page).getByRole('button', { name: 'Add delegation' }).first();
    await expect(add).toBeDisabled();
    await expect(main(page).getByText('You don’t have permission to change this setting.').first()).toBeVisible();
    await add.click({ force: true });
    await expect(page.getByRole('combobox', { name: 'Role' })).toHaveCount(0);
    expect(log).toEqual([]);
  });
});
