import AxeBuilder from '@axe-core/playwright';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';

// F-139: starting the main PMO lines from the drawer (engagement, planning, RFP response, commercial) against the mock, at 1440 and 390.
const DESKTOP = { width: 1440, height: 900 };
const PHONE = { width: 390, height: 844 };
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;

const dialog = (page: Page) => page.getByRole('dialog');
const chooserButton = (page: Page, phone: boolean) =>
  phone ? page.locator('.shell-phone').getByRole('button', { name: 'Start work' }) : page.locator('nav.psl-nav').getByRole('button', { name: 'Start work' }).first();

async function openMyWork(page: Page, context: BrowserContext, cookies: Record<string, string> = {}) {
  await page.request.post(`${MOCK}/__mock/reset`);
  const url = test.info().project.use.baseURL!;
  await context.addCookies(Object.entries({ psl_mock_persona: 'pm', ...cookies }).map(([name, value]) => ({ name, value, url })));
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

const log = async (page: Page) =>
  (await (await page.request.get(`${MOCK}/__mock/start-live-log`)).json()) as {
    requests: { body?: Record<string, unknown>; minutes?: { parts: string[]; file: string | null; fields: Record<string, string> }; status: number }[];
    started: unknown[];
  };

for (const [label, viewport, phone] of [
  ['desktop 1440', DESKTOP, false],
  ['phone 390', PHONE, true],
] as const) {
  test.describe(label, () => {
    test.use({ viewport });

    test('the chooser offers the four lines', async ({ page, context }) => {
      await openMyWork(page, context);
      await chooserButton(page, phone).click();
      for (const title of ['Log an engagement', 'Plan a project', 'Prepare an RFP response', 'Prepare a commercial submission']) {
        await expect(dialog(page).getByRole('radio', { name: new RegExp(title) })).toBeVisible();
      }
    });

    test('planning: a project, a packet and a reference start the line and open the work item', async ({ page, context }) => {
      await openMyWork(page, context);
      await openLine(page, phone, /Plan a project/, 'Plan a project');
      await choose(page, 'Project', 'Project 01');
      await choose(page, 'Planning packet', 'planning_packet · 3 · #81');
      await dialog(page).getByLabel('Reference').fill('PLAN-1');
      await dialog(page).getByRole('button', { name: 'Start planning' }).click();
      await expect(page).toHaveURL(/\/work\/13902$/);
      const [sent] = (await log(page)).requests;
      expect(sent.body!.intake).toEqual({ packet_id: 81 });
    });

    test('engagement: a project with none yet takes a route and a source record', async ({ page, context }) => {
      await openMyWork(page, context);
      await openLine(page, phone, /Log an engagement/, 'Log an engagement');
      await choose(page, 'Project', 'Project 01');
      await choose(page, 'Route', 'Route B · direct engagement, backed by evidence on the same case');
      await choose(page, 'Source record', 'Engagement source, version 2 (record 50)');
      await dialog(page).getByLabel('Reference').fill('ENG-1');
      const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
      expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
      await dialog(page).getByRole('button', { name: 'Start engagement' }).click();
      await expect(page).toHaveURL(/\/work\/13901$/);
      expect((await log(page)).requests[0].body!.intake).toEqual({ route: 'B', evidence_id: 50 });
    });

    test('RFP response: a matrix row is sent as one object inside the payload', async ({ page, context }) => {
      await openMyWork(page, context);
      await openLine(page, phone, /Prepare an RFP response/, 'Prepare an RFP response');
      await choose(page, 'Project', 'Project 01');
      await dialog(page).getByRole('button', { name: 'Add a matrix row' }).click();
      await dialog(page).getByLabel('Requirement key').fill('R-1');
      await choose(page, 'Source record', 'requirements · 2 · #71');
      await dialog(page).getByLabel('Response', { exact: true }).fill('We will.');
      await dialog(page).getByRole('radio', { name: 'Addressed' }).click();
      await dialog(page).getByLabel('Reference').fill('RFP-1');
      const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
      expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
      await dialog(page).getByRole('button', { name: 'Start response' }).click();
      await expect(page).toHaveURL(/\/work\/13903$/);
      const payload = ((await log(page)).requests[0].body!.intake as { payload: { matrix: unknown[]; sources: unknown } }).payload;
      expect(payload.matrix).toEqual([{ key: 'R-1', evidence_id: 71, response: 'We will.', disposition: 'addressed' }]);
    });
  });
}
