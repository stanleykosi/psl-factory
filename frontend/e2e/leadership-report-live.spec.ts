import AxeBuilder from '@axe-core/playwright';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';

// F-122: the leadership report (SCR-52) on the live work item and its start form, on the live shapes (mock/leadership-live.mjs), at 1440
// and 390. Sample data only.
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];

test.beforeEach(async ({ request }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
});

const track = (page: Page) => {
  const log: { method: string; path: string; csrf: string | undefined; body: Record<string, unknown> }[] = [];
  page.on('request', (r) => {
    if (r.url().includes('/api/')) log.push({ method: r.method(), path: new URL(r.url()).pathname, csrf: r.headers()['x-csrftoken'], body: r.method() === 'POST' ? JSON.parse(r.postData() ?? '{}') : {} });
  });
  return { all: log, writes: () => log.filter((l) => l.method === 'POST') };
};
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
const clean = async (page: Page) => {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
};

const dialog = (page: Page) => page.getByRole('dialog');
async function setCookies(context: BrowserContext, cookies: Record<string, string>) {
  const url = test.info().project.use.baseURL!;
  await context.addCookies(Object.entries(cookies).map(([name, value]) => ({ name, value, url })));
}
async function openLeadership(page: Page, context: BrowserContext, phone: boolean, cookies: Record<string, string> = {}) {
  await setCookies(context, { psl_mock_persona: 'pm', ...cookies });
  await page.goto('/my-work');
  await expect(page.getByRole('heading', { level: 1, name: 'My work' })).toBeVisible();
  const open = phone ? page.locator('.shell-phone').getByRole('button', { name: 'Start work' }) : page.locator('nav.psl-nav').getByRole('button', { name: 'Start work' }).first();
  await open.click();
  await dialog(page).getByRole('radio', { name: /Leadership report/ }).check();
  await dialog(page).getByRole('button', { name: 'Next', exact: true }).click();
  await expect(page.getByRole('dialog', { name: 'Leadership report' })).toBeVisible();
}
async function fill(page: Page, project: string, kind: string) {
  await dialog(page).getByRole('combobox', { name: 'Project' }).click();
  await page.getByRole('option', { name: project }).click();
  await dialog(page).getByRole('radio', { name: kind }).click();
  const range = dialog(page).locator('[data-field="period"]');
  await range.getByLabel('From').fill('01 Nov 2026');
  await range.getByLabel('From').blur();
  await range.getByLabel('To').fill('07 Nov 2026');
  await range.getByLabel('To').blur();
  await dialog(page).getByLabel('Reference').fill('RPT-2026-11');
}

for (const [label, viewport, phone] of [
  ['desktop 1440', { width: 1440, height: 900 }, false],
  ['phone 390', { width: 390, height: 844 }, true],
] as const) {
  test.describe(label, () => {
    test.use({ viewport });

    test('start: a Tuesday report sends the exact body with the CSRF header and lands on the work item', async ({ page, context }) => {
      const t = track(page);
      await openLeadership(page, context, phone);
      await fill(page, 'Project 01', 'Internal Tuesday');
      await expect(dialog(page).getByText('The report covers every project your role may report on. The factory chooses the project list.')).toBeVisible();
      await expect(dialog(page).getByText('Test template v1')).toBeVisible();
      await expect(dialog(page).getByText('Internal', { exact: true }).first()).toBeVisible();
      await clean(page);
      await dialog(page).getByRole('button', { name: 'Start report' }).click();
      await expect(page).toHaveURL(/\/work\/7101$/);
      const starts = t.writes().filter((w) => w.path.endsWith('/leadership-report-intake'));
      expect(starts).toHaveLength(1);
      expect(starts[0].csrf).toBeTruthy();
      expect(Object.keys(starts[0].body).sort()).toEqual(['action', 'background', 'case_revision', 'key', 'reference', 'sections', 'selection']);
      expect(starts[0].body).toMatchObject({ action: 'start', case_revision: 4, reference: 'RPT-2026-11', background: false, sections: null });
      expect(starts[0].body.selection).toMatchObject({ template_id: 3, kind: 'internal_tuesday', audience: 'internal', scope: { domains: ['meetings', 'actions', 'milestones', 'issues', 'changes', 'escalations'] } });
      expect(Object.keys(starts[0].body.selection as object).sort()).toEqual(['audience', 'end_at', 'kind', 'scope', 'start_at', 'template_id']);
    });

    test('start: with own projects only, the other sentence and "No template", and monthly waits for an audience', async ({ page, context }) => {
      const t = track(page);
      await openLeadership(page, context, phone);
      await fill(page, 'Project 02', 'Monthly executive');
      await expect(dialog(page).getByText('You can only include the projects you have access to. This report will cover your own projects.')).toBeVisible();
      await expect(dialog(page).getByText('No template')).toBeVisible();
      await dialog(page).getByRole('button', { name: 'Start report' }).click();
      await expect(dialog(page).getByText('Audience is required.').first()).toBeVisible();
      expect(t.writes()).toEqual([]);
      await dialog(page).getByRole('radio', { name: 'Management' }).click();
      await dialog(page).getByRole('button', { name: 'Start report' }).click();
      await expect(page).toHaveURL(/\/work\/7101$/);
      expect(t.writes()[0].body.selection).toMatchObject({ template_id: null, kind: 'monthly_executive', audience: 'management' });
      await expect(page).toHaveURL(/\/work\/7101$/);
    });

    test('start: a reference the server refuses is shown beside Reference', async ({ page, context }) => {
      await openLeadership(page, context, phone, { psl_mock_scenario: 'start_422' });
      await fill(page, 'Project 01', 'Internal Tuesday');
      await dialog(page).getByRole('button', { name: 'Start report' }).click();
      await expect(dialog(page).getByText('This reference is already used.').first()).toBeVisible();
    });

    test('7101: drafting shows the state, the activity and the left-out sentence and nothing more', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/7101');
      await expect(main.getByText('Drafting the monthly report').first()).toBeVisible();
      await expect(main.getByText('Some projects are left out of this report for the sources you can’t see: Kora Logistics.')).toBeVisible();
      await expect(main.getByText(/step \d|Send for leadership review|Ask Tola|Milestones|Invoices/i)).toHaveCount(0);
      await expect(main.getByRole('button', { name: /Approve|Return|Refuse|Edit the report/ })).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('7102: the review reads from the readback; Approve sends one request with the readback tokens', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7102');
      await expect(main.getByText('What the report covers')).toBeVisible();
      for (const h of ['Delivery health', 'Risks', 'Performance', 'Escalations', 'Critical incidents']) await expect(main.getByText(h, { exact: true }).first()).toBeVisible();
      await expect(main.getByText('41 in this report')).toBeVisible();
      await expect(main.getByText('Not recorded', { exact: true })).toHaveCount(2);
      await expect(main.getByText('All PSL projects')).toBeVisible();
      await expect(main.getByText('Kora Logistics: issues and changes not available to you.')).toBeVisible();
      await expect(main.getByText(/Invoices|\bof 5\b/)).toHaveCount(0);
      await expect(main.getByRole('link', { name: /Open the output/ })).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      const buttons = main.getByRole('button', { name: /Approve and send|Return with a note|Refuse/ });
      await expect(buttons).toHaveText(['Approve and send', 'Return with a note', 'Refuse']);
      if (phone) for (const b of await buttons.all()) expect((await b.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      await main.getByRole('button', { name: 'Approve and send' }).dblclick();
      await expect(main.getByRole('button', { name: 'Approve and send' })).toHaveCount(0);
      expect(t.writes()).toHaveLength(1);
      expect(t.writes()[0]).toMatchObject({ path: '/api/v1/work/7102/reviews', body: { kind: 'document', expected_revision: 7, case_revision: 12, version_id: 9001, verdict: 'approve', note: '' } });
    });

    test('7107 and 7108: one verdict, and none', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/7107');
      await expect(main.getByRole('button', { name: 'Approve and send' })).toBeVisible();
      await expect(main.getByRole('button', { name: /Return with a note|Refuse/ })).toHaveCount(0);
      await page.goto('/work/7108');
      await expect(main.getByText('What the report covers')).toBeVisible();
      await expect(main.getByRole('button', { name: /Approve and send|Return with a note|Refuse|Edit the report/ })).toHaveCount(0);
      await expect(main.getByText('Your review')).toHaveCount(0);
      await clean(page);
    });

    test('7102: editing sends the readback tokens and every section', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7102');
      await main.getByRole('button', { name: 'Edit the report' }).click();
      await main.getByLabel('Risks').fill('Three vendor risks stay open.');
      await main.getByLabel('Reason for the change').fill('A third risk was recorded.');
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await main.getByRole('button', { name: 'Save changes' }).click();
      await expect(main.getByText('Three vendor risks stay open.')).toBeVisible();
      expect(t.writes()).toHaveLength(1);
      expect(t.writes()[0].path).toBe('/api/v1/work/7102/leadership-report');
      expect(Object.keys(t.writes()[0].body.sections as object)).toHaveLength(5);
    });

    test('7103: Tuesday has no decide card or "no review" wording, one receipt is missing, and Check what happened sends one reconcile', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7103');
      for (const h of ['Progress', 'Risks', 'Blockers', 'Dependencies']) await expect(main.getByText(h, { exact: true }).first()).toBeVisible();
      await expect(main.getByText(/no review|published without review|review required|Received by every recipient/i)).toHaveCount(0);
      await expect(main.getByText('2 recipients')).toBeVisible();
      await expect(main.getByText('No receipt yet')).toBeVisible();
      await expect(main.getByText('Receipt recorded')).toBeVisible();
      await expect(main.getByRole('button', { name: /Approve|Return|Refuse/ })).toHaveCount(0);
      await expect(main.getByText(/Resend|Send again|Try sending/)).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await main.getByRole('button', { name: /Check what happened/ }).click();
      await expect.poll(() => t.writes().length).toBe(1);
      expect(t.writes()[0]).toMatchObject({ path: '/api/v1/work/7103/actions', body: { expected_revision: 5, action: 'reconcile' } });
    });

    test('7104: received by every recipient, with the link only from the work item', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/7104');
      await expect(main.getByText('Received by every recipient')).toBeVisible();
      await expect(main.getByRole('button', { name: /Check what happened/ })).toHaveCount(0);
      await expect(main.getByRole('link', { name: /Open the output/ })).toBeVisible();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('7105: with no item revision the decide buttons are held with their reason', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7105');
      await expect(main.getByRole('button', { name: 'Approve and send' })).toBeDisabled();
      await expect(main.getByText('This report can’t be decided right now.').first()).toBeVisible();
      expect(t.writes()).toEqual([]);
    });

    test('7106 and an unknown id read exactly "This record is unavailable."', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/7106');
      await expect(main.getByText('This record is unavailable.').first()).toBeVisible();
      await page.goto('/work/7190');
      await expect(main.getByText('This record is unavailable.').first()).toBeVisible();
    });

    test('a signed-out reader gets the sign-in state', async ({ page, context }) => {
      await setCookies(context, { psl_mock_scenario: '401' });
      await page.goto('/work/7102');
      await expect(page.getByRole('main').getByRole('link', { name: 'Sign in' })).toHaveAttribute('href', '/sign-in?next=%2Fwork%2F7102');
    });
  });
}
