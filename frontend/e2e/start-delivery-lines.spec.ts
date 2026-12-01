import AxeBuilder from '@axe-core/playwright';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';

// F-140: the delivery lines start from the drawer against the mock, at 1440 and 390: go-live (engine form, nested inputs) and archive
// (the project's own evidence kinds).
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

const log = async (page: Page) =>
  (await (await page.request.get(`${MOCK}/__mock/start-live-log`)).json()) as { requests: { body?: Record<string, unknown>; status: number }[] };

for (const [label, viewport, phone] of [
  ['desktop 1440', DESKTOP, false],
  ['phone 390', PHONE, true],
] as const) {
  test.describe(label, () => {
    test.use({ viewport });

    test('every delivery line is a choice (a radio exists only for a startable line)', async ({ page, context }) => {
      await openMyWork(page, context);
      await chooserButton(page, phone).click();
      for (const title of ['Release gates', 'Hypercare', 'Go-live acceptance', 'Handover to Support', 'Closure', 'Archive']) {
        await expect(dialog(page).getByRole('radio', { name: new RegExp(title) })).toBeVisible();
      }
    });

    test('go-live: the delivery record starts it with the optional evidence left null, and opens the work item', async ({ page, context }) => {
      await openMyWork(page, context);
      await openLine(page, phone, /Go-live acceptance/, 'Go-live acceptance');
      await dialog(page).getByRole('button', { name: 'Start go-live' }).click();
      await expect(dialog(page).getByRole('alert')).toContainText('3 things to fix');
      expect((await log(page)).requests).toHaveLength(0);
      await choose(page, 'Project', 'Project 01');
      await choose(page, 'Delivery record', 'DLV-0007');
      await choose(page, 'Rollback plan', 'rollback_plan · 2');
      await dialog(page).getByLabel('Reference').fill('Go-live for the demo');
      const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
      expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
      await dialog(page).getByRole('button', { name: 'Start go-live' }).click();
      await expect(page).toHaveURL(/\/work\/14003$/);
      const [sent] = (await log(page)).requests;
      expect(sent.body!.intake).toEqual({ dossier_id: 7, inputs: { template_id: null, checklist: null, incident_reporting: null, rollback: 75 } });
    });

    test('archive: the project\'s evidence kinds are drawn, and an empty one is sent as null', async ({ page, context }) => {
      await openMyWork(page, context);
      await openLine(page, phone, /Archive/, 'Archive the project');
      await choose(page, 'Project', 'Project 01');
      await expect(dialog(page).getByRole('combobox', { name: 'Test results (optional)' })).toBeVisible();
      await choose(page, 'Delivery record', 'DLV-0006');
      await choose(page, 'Test results (optional)', 'test_results · 2');
      await dialog(page).getByLabel('Reference').fill('Archive the delivery');
      await dialog(page).getByRole('button', { name: 'Start archive' }).click();
      await expect(page).toHaveURL(/\/work\/14006$/);
      const [sent] = (await log(page)).requests;
      expect(sent.body!.intake).toEqual({ dossier_id: 6, inventory: { project_artifact: null, technical_document: null, test_results: 103 } });
    });
  });
}
