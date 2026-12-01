import { expect, test, type Page } from '@playwright/test';

// F-142: a refused start says what to do next and links to it; a change's Engineering Lead decision is recorded by staff
// on their behalf. Against the mock (mock/start-live.mjs, mock/change-live.mjs), at 1440 and 390.
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);

test.beforeEach(async ({ request }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
});

for (const [label, viewport, phone] of [['desktop 1440', { width: 1440, height: 900 }, false], ['phone 390', { width: 390, height: 844 }, true]] as const) {
  test.describe(label, () => {
    test.use({ viewport });

    test('a refused start says what is missing and the link opens that line with the project chosen', async ({ page, context }) => {
      await context.addCookies([{ name: 'psl_mock_scenario', value: 'refuse_intake', url: test.info().project.use.baseURL! }, { name: 'psl_mock_persona', value: 'pm', url: test.info().project.use.baseURL! }]);
      await page.goto('/my-work');
      const dialog = page.getByRole('dialog');
      await (phone ? page.locator('.shell-phone').getByRole('button', { name: 'Start work' }) : page.locator('nav.psl-nav').getByRole('button', { name: 'Start work' }).first()).click();
      await dialog.getByRole('radio', { name: /Chase an open issue/ }).check();
      await dialog.getByRole('button', { name: 'Next', exact: true }).click();
      await dialog.getByRole('combobox', { name: 'Project' }).click();
      await page.getByRole('option', { name: 'Project 01' }).click();
      await dialog.getByRole('combobox', { name: 'Issue' }).click();
      await page.getByRole('option', { name: 'ISS- 12' }).click();
      await dialog.getByRole('button', { name: 'Start chase' }).click();
      await expect(dialog.getByRole('alert')).toContainText('This project has no received RFP logged yet. Log the received RFP first.');
      await expect(dialog.getByText('Log this case RFP intake first')).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await dialog.getByRole('button', { name: 'Log the received RFP' }).click();
      await expect(page.getByRole('dialog', { name: 'Log a received RFP' })).toBeVisible();
    });

    test('14201: record the Engineering Lead decision with its proof; the Client step says why it is held', async ({ page }) => {
      const writes: Record<string, unknown>[] = [];
      page.on('request', (r) => {
        if (r.method() === 'POST' && r.url().endsWith('/staff-records')) writes.push(JSON.parse(r.postData() ?? '{}'));
      });
      const main = page.locator('main#main');
      await page.goto('/work/14201');
      await expect(main.getByRole('group', { name: 'Client decision' })).toContainText('No Project Manager with change decision access is assigned');
      await expect(main.getByRole('button', { name: 'Record Client’s decision' })).toHaveCount(0);
      await main.getByRole('button', { name: 'Record Engineering Lead’s decision' }).click();
      const record = main.getByRole('button', { name: 'Record decision' });
      await expect(record).toBeDisabled();
      const pick = async (name: string, option: RegExp) => {
        await main.getByRole('combobox', { name }).click();
        await page.getByRole('option', { name: option }).click();
      };
      await pick('Engineering Lead decision', /^Approve$/);
      await main.getByLabel('Who reported the Engineering Lead decision').fill('Kemi Adeyemi');
      await main.getByLabel('When they reported it').fill('2026-12-01T09:30');
      await pick('How it reached you', /^Email$/);
      await pick('Proof of the Engineering Lead decision', /security assessment/);
      await main.getByLabel('Note', { exact: true }).fill('Kemi approved it by email on 1 Dec.');
      expect(await noSideScroll(page)).toBe(true);
      await record.dblclick();
      await expect(main.getByText('Recorded by Amara Eze for Engineering Lead · 1 Dec, by email')).toBeVisible();
      await expect(main.getByRole('button', { name: 'Record Engineering Lead’s decision' })).toHaveCount(0);
      expect(writes).toHaveLength(1);
      expect(writes[0]).toMatchObject({ action: 'record_change_decision', role: 'Engineering Lead', verdict: 'approve', reported_by: 'Kemi Adeyemi', received_via: 'email', evidence_id: 7901, change_version_id: 41 });
    });

    test('14202: someone who may not record sees who can, and no button', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/14202');
      await expect(main.getByRole('group', { name: 'Engineering Lead decision' })).toContainText('Only Tunde Bello can record this.');
      await expect(main.getByRole('button', { name: /Record Engineering Lead/ })).toHaveCount(0);
    });
  });
}
