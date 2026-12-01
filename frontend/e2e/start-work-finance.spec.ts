import AxeBuilder from '@axe-core/playwright';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';

// F-141: the six Finance lines start from the drawer (project, then the line's own records) against the mock, at 1440 and 390.
const DESKTOP = { width: 1440, height: 900 };
const PHONE = { width: 390, height: 844 };
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;

const dialog = (page: Page) => page.getByRole('dialog');
const chooserButton = (page: Page, phone: boolean) =>
  phone ? page.locator('.shell-phone').getByRole('button', { name: 'Start work' }) : page.locator('nav.psl-nav').getByRole('button', { name: 'Start work' }).first();

async function openMyWork(page: Page, context: BrowserContext) {
  await page.request.post(`${MOCK}/__mock/reset`);
  const url = test.info().project.use.baseURL!;
  await context.addCookies([{ name: 'psl_mock_persona', value: 'pm', url }]);
  await page.goto('/my-work');
  await expect(page.getByRole('heading', { level: 1, name: 'My work' })).toBeVisible();
}

async function openLine(page: Page, phone: boolean, line: RegExp, heading: string) {
  await chooserButton(page, phone).click();
  await dialog(page).getByRole('radio', { name: line }).check();
  await dialog(page).getByRole('button', { name: 'Next', exact: true }).click();
  await expect(page.getByRole('dialog', { name: heading })).toBeVisible();
}

async function choose(page: Page, name: string, option: string) {
  await dialog(page).getByRole('combobox', { name }).click();
  await page.getByRole('option', { name: option }).click();
}

const sent = async (page: Page) => {
  const log = (await (await page.request.get(`${MOCK}/__mock/start-live-log`)).json()) as { requests: { body?: Record<string, unknown>; status: number }[] };
  return log.requests;
};

for (const [label, viewport, phone] of [
  ['desktop 1440', DESKTOP, false],
  ['phone 390', PHONE, true],
] as const) {
  test.describe(label, () => {
    test.use({ viewport });

    test('the chooser offers all six Finance lines as choices', async ({ page, context }) => {
      await openMyWork(page, context);
      await chooserButton(page, phone).click();
      for (const title of ['Record a ledger source', 'Income detail or schedule inventory', 'Cash forecast', 'Business-unit totals', 'Payroll \\(restricted\\)', 'Management accounts']) {
        await expect(dialog(page).getByRole('radio', { name: new RegExp(title) })).toBeVisible();
      }
      await expect(dialog(page).getByText('Not available here yet')).toHaveCount(0);
    });

    test('ledger: nothing chosen names what is missing, then a source starts the line', async ({ page, context }) => {
      await openMyWork(page, context);
      await openLine(page, phone, /Record a ledger source/, 'Record a ledger source');
      await dialog(page).getByRole('button', { name: 'Record source' }).click();
      await expect(dialog(page).getByText('Ledger source is required.').first()).toBeVisible();
      expect(await sent(page)).toHaveLength(0);
      await choose(page, 'Project', 'Project 01');
      await choose(page, 'Ledger source', 'ledger_source · 2 · #21');
      await dialog(page).getByRole('button', { name: 'Record source' }).click();
      await expect(page).toHaveURL(/\/work\/4102$/);
      const [request] = await sent(page);
      expect(request.body!.intake).toEqual({ evidence_id: 21, predecessor_id: null });
      expect(request.body).not.toHaveProperty('reference');
    });

    test('forecast: the scenario reads its months and sources, and they go back as read', async ({ page, context }) => {
      await openMyWork(page, context);
      await openLine(page, phone, /Cash forecast/, 'Cash forecast');
      await choose(page, 'Project', 'Project 01');
      await choose(page, 'Scenario', 'Base case · 4 · #7');
      await expect(dialog(page).getByText('As of 31 Oct 2026 · 6 months · 3 sources')).toBeVisible();
      await dialog(page).getByRole('radio', { name: 'Group' }).click();
      await dialog(page).getByLabel('Reference').fill('FC-2026-11');
      const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
      expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
      await dialog(page).getByRole('button', { name: 'Start forecast' }).click();
      await expect(page).toHaveURL(/\/work\/4102$/);
      const [request] = await sent(page);
      expect(request.body!.intake).toEqual({ value: { protocol: 'factory-forecast-selection/v1', scenario_id: 7, as_of: '2026-10-31', months: ['2026-11', '2026-12', '2027-01', '2027-02', '2027-03', '2027-04'], source_ids: [11, 12, 13], template_id: null, audience: 'group' } });
    });

    test('accounts: the adjustments wait for the source, then both are sent', async ({ page, context }) => {
      await openMyWork(page, context);
      await openLine(page, phone, /Management accounts/, 'Management accounts');
      await choose(page, 'Project', 'Project 01');
      await expect(dialog(page).getByText('Choose the accounts source first.')).toBeVisible();
      await choose(page, 'Accounts source', 'PSL Nigeria Ltd · 2026-11-13 08:30 · #61');
      await dialog(page).getByRole('combobox', { name: 'Adjustments (optional)' }).click();
      await page.getByRole('option', { name: 'ADJ-0001 · 1 · #71' }).click();
      await page.keyboard.press('Escape');
      await dialog(page).getByLabel('Reference').fill('October accounts');
      await dialog(page).getByRole('button', { name: 'Start accounts' }).click();
      await expect(page).toHaveURL(/\/work\/4102$/);
      const [request] = await sent(page);
      expect(request.body!.intake).toEqual({ source_id: 61, adjustment_ids: [71] });
      expect(request.body!.reference).toBe('October accounts');
    });

    test('business units: staff mode starts from a payroll match and its rules', async ({ page, context }) => {
      await openMyWork(page, context);
      await openLine(page, phone, /Business-unit totals/, 'Business-unit totals');
      await choose(page, 'Project', 'Project 01');
      await dialog(page).getByRole('radio', { name: 'Staff' }).click();
      await choose(page, 'Payroll staff match', 'PAY-0010 · #51');
      await dialog(page).getByRole('combobox', { name: 'Exception rules (optional)' }).click();
      await page.getByRole('option', { name: 'Contractors · 1 · #71' }).click();
      await page.keyboard.press('Escape');
      await dialog(page).getByLabel('Description').fill('October staff cost by BU');
      await dialog(page).getByRole('button', { name: 'Start BU totals' }).click();
      await expect(page).toHaveURL(/\/work\/4102$/);
      const [request] = await sent(page);
      expect(request.body!.intake).toEqual({ inputs: { mode: 'staff', payroll_id: 51, source_id: null, rule_ids: [71], comparison: null } });
    });

    test('payroll: the two accepted files are read for the request and sent with it', async ({ page, context }) => {
      await openMyWork(page, context);
      await openLine(page, phone, /Payroll \(restricted\)/, 'Payroll (restricted)');
      await choose(page, 'Project', 'Project 01');
      await choose(page, 'Payroll request', 'PAYREQ-2026-10 · 2026-10');
      await expect(dialog(page).getByText('SeamlessHR · accepted · version 1')).toBeVisible();
      await expect(dialog(page).getByText('Pension provider · accepted · version 1')).toBeVisible();
      await dialog(page).getByLabel('Reference').fill('PAY-2026-10');
      await dialog(page).getByRole('button', { name: 'Start payroll' }).click();
      await expect(page).toHaveURL(/\/work\/4102$/);
      const [request] = await sent(page);
      expect(request.body!.intake).toEqual({ request_id: 91, inputs: { input_ids: [301, 302], hr_snapshot_id: null } });
    });

    test('schedules: an inventory is sent with no mapping note and a null payload', async ({ page, context }) => {
      await openMyWork(page, context);
      await openLine(page, phone, /Income detail or schedule inventory/, 'Income detail or schedule inventory');
      await choose(page, 'Project', 'Project 01');
      await dialog(page).getByRole('radio', { name: 'Inventory' }).click();
      await choose(page, 'Proof', 'schedule_inventory · 1 · #51');
      await dialog(page).getByLabel('Reference').fill('SCH-INV-2026-10');
      await dialog(page).getByRole('button', { name: 'Start schedule' }).click();
      await expect(page).toHaveURL(/\/work\/4102$/);
      const [request] = await sent(page);
      expect(request.body!.intake).toEqual({ kind: 'inventory', parent_id: null, evidence_id: 51, payload: null });
    });
  });
}
