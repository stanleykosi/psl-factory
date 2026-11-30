import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

// F-112B: steps 2 to 5 of a change on the live work item (mock/change-live.mjs, ids 7701 to 7711).
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
const SHOTS = process.env.F112B_SHOTS;

test.beforeEach(async ({ request }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
});

const loaded = async (page: Page, id: number, ready: string) => {
  await page.goto(`/work/${id}`);
  await expect(page.locator('main#main').getByText(ready).first()).toBeVisible();
};
/** Every write the page makes, as "METHOD path body". */
const writes = (page: Page) => {
  const sent: string[] = [];
  page.on('request', (r) => {
    if (r.method() !== 'GET' && r.url().includes('/api/')) sent.push(`${r.method()} ${new URL(r.url()).pathname} ${r.postData() ?? ''}`);
  });
  return sent;
};
const shot = async (page: Page, name: string, width: number) => {
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}-${width}.png`, fullPage: true });
};
/** A sent body as an object. */
const bodyOf = (line: string) => JSON.parse(line.slice(line.indexOf('{'))) as Record<string, unknown>;

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(label, () => {
    test.use({ viewport });

    test('7701 notice: Not delivered yet, the job as served, three verdicts, no Delivered text; approve sends one exact body', async ({ page }) => {
      const sent = writes(page);
      await loaded(page, 7701, 'Change notice');
      const main = page.locator('main#main');
      await expect(main).toContainText('Not delivered yet');
      await expect(main).toContainText('queued');
      await expect(main).not.toContainText(/Delivered|Published|Ask Tola|TEST TEMPLATE/);
      expect(sent).toEqual([]);
      await shot(page, '7701', viewport.width);
      const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
      expect(results.violations).toEqual([]);
      await main.getByLabel('Change notice review note').fill('Checked with the client.');
      await main.getByRole('button', { name: 'Return the change notice' }).click();
      await page.getByRole('alertdialog').getByRole('button', { name: 'Cancel' }).click();
      expect(sent).toEqual([]);
      await main.getByRole('button', { name: 'Approve the change notice' }).click();
      await expect(main.getByRole('button', { name: 'Approve the change notice' })).toHaveCount(0);
      expect(sent).toHaveLength(1);
      expect(sent[0].startsWith('POST /api/v1/work/7701/change ')).toBe(true);
      expect(bodyOf(sent[0])).toEqual({ action: 'document_review', expected_revision: 6, case_revision: 41, change_version_id: 21, version_id: 8101, verdict: 'approve', note: 'Checked with the client.' });
    });

    test('7702 delivered by receipt, no review control; 7703 failed job has Retry and Cancel', async ({ page }) => {
      await loaded(page, 7702, 'Change notice');
      const main = page.locator('main#main');
      await expect(main).toContainText('Delivered');
      await expect(main).toContainText('Receipt 501');
      await expect(main.getByRole('button', { name: /^(Approve|Return|Reject)/ })).toHaveCount(0);
      await loaded(page, 7703, 'Change notice');
      await expect(main.getByRole('button', { name: 'Retry job 9103' })).toBeVisible();
      await expect(main.getByRole('button', { name: 'Cancel job 9103' })).toBeVisible();
      await shot(page, '7703', viewport.width);
    });

    test('7704 execution form sends one exact body; 7705 is off with its words; 7701 and 7706 have no execution form', async ({ page }) => {
      const sent = writes(page);
      await loaded(page, 7704, 'Record execution evidence');
      const main = page.locator('main#main');
      await shot(page, '7704', viewport.width);
      await main.getByRole('combobox', { name: 'Which step' }).click();
      await page.getByRole('option', { name: 'Testing validated' }).click();
      await main.getByLabel('What was done').fill('Regression passed.');
      await main.getByRole('combobox', { name: 'Proof' }).click();
      await expect(page.getByRole('option')).toHaveCount(3);
      await page.getByRole('option').nth(1).click();
      await main.getByRole('button', { name: 'Record evidence' }).click();
      await expect.poll(() => sent.length).toBe(1);
      expect(bodyOf(sent[0])).toEqual({ action: 'execution', expected_revision: 6, case_revision: 41, change_version_id: 24, kind: 'testing_validated', evidence: 7902, note: 'Regression passed.', scope_items: null, dossier_id: null, candidate_id: null });
      await loaded(page, 7705, 'Record execution evidence');
      await expect(main).toContainText('No proof file is recorded for this case yet');
      await expect(main.getByRole('button', { name: 'Record evidence' })).toBeDisabled();
      for (const id of [7701, 7706]) {
        await loaded(page, id, id === 7701 ? 'Change notice' : 'Go-live note');
        await expect(main.getByText('Record execution evidence')).toHaveCount(0);
      }
    });

    test('7708 close form, owner applicability: confirm step, client fields null; then Closed from the re-read with no names or dates', async ({ page }) => {
      const sent = writes(page);
      await loaded(page, 7708, 'Go-live note');
      const main = page.locator('main#main');
      await main.getByRole('button', { name: 'Record signatures' }).click();
      await shot(page, '7708', viewport.width);
      await main.getByRole('combobox', { name: 'How it is signed' }).click();
      await page.getByRole('option', { name: /^Owner applicability/ }).click();
      await expect(main.getByText(/Client’s signature/)).toHaveCount(0);
      await main.getByRole('combobox', { name: 'Receipt' }).click();
      await expect(page.getByRole('option')).toHaveText(['Receipt 502', 'Receipt 501']);
      await page.getByRole('option').first().click();
      await main.getByRole('combobox', { name: 'PM signature proof' }).click();
      await page.getByRole('option').nth(2).click();
      await main.getByLabel('PM source system').fill('DocuSign');
      await main.getByLabel('PM source reference').fill('ENV-1');
      await main.getByLabel('PM decision id').fill('D-1');
      await main.getByLabel('PM decision version').fill('1');
      await main.getByLabel('PM signer').fill('pm');
      await main.getByRole('button', { name: /PM signed at/ }).click();
      await page.getByRole('button', { name: 'Use now' }).click();
      await main.getByLabel('Closing note').fill('Signed off.');
      await main.getByRole('button', { name: 'Close the change' }).click();
      const dialog = page.getByRole('alertdialog');
      await expect(dialog).toContainText('This closes the change without a client signature.');
      expect(sent).toEqual([]);
      await dialog.getByRole('button', { name: 'Close the change' }).click();
      await expect(main).toContainText('Closure 77');
      expect(sent).toHaveLength(1);
      const body = bodyOf(sent[0]);
      expect(body).toMatchObject({ client_signature_id: null, client_signature: null, mode: 'owner_applicability', receipt_id: 502 });
      expect(body.operation_key).toMatch(/^[0-9a-f-]{36}$/);
      await expect(main).not.toContainText(/verified|Milestone 3|Open milestones/i);
      await shot(page, '7708-closed', viewport.width);
    });

    test('7709 and 7711 are read only; 7710 restarts after a confirm; 7799 is unavailable; load makes no write', async ({ page }) => {
      const sent = writes(page);
      const main = page.locator('main#main');
      await loaded(page, 7709, 'Go-live note');
      await expect(main.getByRole('button', { name: /Record signatures|Close the change|Restart/ })).toHaveCount(0);
      await loaded(page, 7711, 'Closure');
      await expect(main.getByRole('button', { name: 'Restart' })).toHaveCount(0);
      await loaded(page, 7710, 'Closure');
      await expect(main).toContainText('Closure 77');
      await shot(page, '7710', viewport.width);
      expect(sent).toEqual([]);
      await main.getByLabel('Why restart').fill('Scope changed.');
      await main.getByRole('button', { name: 'Restart' }).click();
      await expect(page.getByRole('alertdialog')).toContainText('This restarts the change from the beginning of its approvals. It cannot be undone here.');
      await page.getByRole('alertdialog').getByRole('button', { name: 'Restart' }).click();
      await expect(main.getByRole('button', { name: 'Restart' })).toHaveCount(0);
      expect(sent).toHaveLength(1);
      await page.goto('/work/7799');
      await expect(page.getByText('This record is unavailable.').first()).toBeVisible();
    });
  });
}
