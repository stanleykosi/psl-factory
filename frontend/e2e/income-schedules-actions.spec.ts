import { expect, test, type Page } from '@playwright/test';

// F-101B: the income schedule's three writes and the adjustment page, on the live shapes (mock/income-schedules-actions-live.mjs).
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;

test.beforeEach(async ({ request }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
});

const writes = (page: Page) => {
  const sent: { path: string; body: Record<string, unknown> }[] = [];
  page.on('request', (r) => {
    if (r.method() !== 'GET' && r.url().includes('/api/')) sent.push({ path: new URL(r.url()).pathname, body: JSON.parse(r.postData() ?? '{}') });
  });
  return sent;
};
const noOverflow = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(label, () => {
    test.use({ viewport });
    const phone = label.startsWith('phone');

    test('8411 returned: a form per row, nothing chosen, one body per press', async ({ page }) => {
      const sent = writes(page);
      const main = page.locator('main#main');
      await page.goto('/work/8411');
      await expect(main.getByText('Currently: Disaggregation')).toBeVisible();
      await expect(main.getByText('Currently: Additive')).toBeVisible();
      const buttons = main.getByRole('button', { name: 'Correct and resubmit' });
      await expect(buttons).toHaveCount(2);
      await expect(buttons.first()).toBeDisabled();
      expect(sent).toEqual([]);
      const reclass = main.getByRole('radio', { name: 'Reclassification' }).first();
      if (phone) expect((await reclass.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      await reclass.click();
      if (phone) expect((await buttons.first().boundingBox())!.height).toBeGreaterThanOrEqual(44);
      await buttons.first().click();
      await expect(buttons).toHaveCount(1);
      expect(sent).toEqual([{ path: '/api/v1/work/8411/finance-schedule', body: { action: 'resubmit_row', expected_revision: 7, case_revision: 20, schedule_id: 12, return_id: 40, row_key: 'row-12', relationship: 'reclassification' } }]);
      expect(await noOverflow(page)).toBe(true);
    });

    test('8410 held: rows to resolve, the gate, then one body', async ({ page }) => {
      const sent = writes(page);
      const main = page.locator('main#main');
      await page.goto('/work/8410');
      await expect(main.getByRole('heading', { name: 'Rows to resolve' })).toBeVisible();
      const block = main.getByRole('region', { name: 'Duplicates' });
      await expect(block.getByText('Unknown')).toBeVisible();
      await expect(block.getByText('Evidence 61')).toBeVisible();
      const save = main.getByRole('button', { name: 'Save and prepare again' });
      await expect(save).toBeDisabled();
      await block.getByRole('radio', { name: 'Already in the accounts' }).first().click();
      await block.getByRole('radio', { name: 'Separately justified' }).nth(1).click();
      await main.getByRole('combobox', { name: /Evidence/ }).click();
      await page.getByRole('option', { name: /^document/ }).click();
      await expect(save).toBeDisabled();
      await main.getByLabel(/^Reason/).fill('Checked against the ledger.');
      if (phone) expect((await save.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      await save.click();
      await expect(save).toHaveCount(0);
      expect(sent).toEqual([{ path: '/api/v1/work/8410/finance-schedule', body: { action: 'resolve_duplicates', expected_revision: 7, case_revision: 20, schedule_id: 12, decisions: [{ key: 'row-36', treatment: 'already_represented' }, { key: 'row-37', treatment: 'separately_justified' }], evidence_id: 61, reason: 'Checked against the ledger.' } }]);
      expect(await noOverflow(page)).toBe(true);
    });

    test('8412 export: kind, rows, the read’s total, then the list and the adjustment page', async ({ page }) => {
      const sent = writes(page);
      const main = page.locator('main#main');
      await page.goto('/work/8412');
      const block = main.getByRole('region', { name: 'Export as an adjustment' });
      await expect(block).toBeVisible();
      const exportButton = main.getByRole('button', { name: 'Export adjustment' });
      await expect(exportButton).toBeDisabled();
      await block.getByRole('radio', { name: 'Reclassification' }).click();
      await expect(block.getByText('row-21')).toBeVisible();
      await expect(block.getByText('row-20')).toHaveCount(0);
      await expect(block.getByText(/Total from the schedule: Unknown/)).toBeVisible();
      await main.getByRole('combobox', { name: /Evidence/ }).click();
      await page.getByRole('option', { name: /^note/ }).click();
      if (phone) expect((await exportButton.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      await exportButton.click();
      const link = main.getByRole('link', { name: 'View adjustment 71' });
      await expect(link).toBeVisible();
      await expect(main.getByRole('button', { name: 'Export adjustment' })).toHaveCount(0);
      expect(sent).toEqual([{ path: '/api/v1/work/8412/finance-schedule', body: { action: 'export_adjustment', expected_revision: 7, case_revision: 20, schedule_id: 12, kind: 'reclassification', evidence_id: 62 } }]);
      // on the phone the toast sits over the link; follow the link's own address
      await page.goto((await link.getAttribute('href'))!);
      await expect(page.getByText('ADJ-0071')).toBeVisible();
      await expect(page.getByText('Not reviewed yet')).toBeVisible();
      await expect(page.getByRole('link', { name: 'Back to the work item' })).toBeVisible();
      expect(await noOverflow(page)).toBe(true);
    });

    test('8413 exported: the list and no export form; 8415 no evidence: messages and no buttons; no write on load', async ({ page }) => {
      const sent = writes(page);
      const main = page.locator('main#main');
      await page.goto('/work/8413');
      await expect(main.getByRole('link', { name: 'View adjustment 71' })).toBeVisible();
      await expect(main.getByText('Export as an adjustment')).toHaveCount(0);
      await page.goto('/work/8415');
      await expect(main.getByText('There is no evidence on this schedule to cite, so it can’t be exported yet.')).toBeVisible();
      await expect(main.getByText('There is no evidence on this schedule to cite, so duplicates can’t be settled yet.')).toBeVisible();
      await expect(main.getByRole('button', { name: /Export adjustment|Save and prepare again/ })).toHaveCount(0);
      await page.goto('/work/8410');
      await expect(main.getByRole('heading', { name: 'Rows to resolve' })).toBeVisible();
      expect(sent).toEqual([]);
    });

    test('adjustments 72 and 73', async ({ page }) => {
      const case_ = '00000000-0000-4000-8000-000000008412';
      await page.goto(`/projects/${case_}/accounting-adjustments/72`);
      await expect(page.getByText('Approved')).toBeVisible();
      await page.goto(`/projects/${case_}/accounting-adjustments/73`);
      await expect(page.getByText('This record is unavailable.')).toBeVisible();
      await expect(page.getByRole('heading')).toHaveCount(0);
    });
  });
}
