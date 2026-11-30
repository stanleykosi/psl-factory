import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

// F-102B: the fixed asset writes on the live shapes (ids 8301 to 8312, mock/assets-reviews-live.mjs), at 1440 and 390. Sample data only.
// The multipart parts are read back from the mock's own log, because the browser spec is where a real File can be inspected.
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
const SHOTS = process.env.F102B_SHOTS;
const PDF = { name: 'proof.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.1\n%%EOF\n') };

test.beforeEach(async ({ request }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
});

const track = (page: Page) => {
  const posts: { path: string; type: string; body: string }[] = [];
  page.on('request', (r) => {
    if (r.method() === 'POST' && r.url().includes('/api/')) posts.push({ path: new URL(r.url()).pathname, type: r.headers()['content-type'] ?? '', body: r.postData() ?? '' });
  });
  return posts;
};
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
const clean = async (page: Page) => {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
};
const choose = async (page: Page, form: string, label: string, option: RegExp | string) => {
  await page.getByRole('region', { name: form }).getByRole('combobox', { name: label }).click();
  await page.getByRole('option', { name: option }).click();
};
const log = async (page: Page) => (await (await page.request.get(`${MOCK}/__mock/assets-log`)).json()) as { route: string; fields: Record<string, string>; files: Record<string, { filename: string }>; contentType: string }[];
const shot = async (page: Page, name: string, width: number) => {
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}-${width}.png`, fullPage: true });
};

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(label, () => {
    test.use({ viewport });

    test('8303: the register review, off until evidence is chosen; approve sends the body once and nothing is sent on load', async ({ page }) => {
      const posts = track(page);
      await page.goto('/work/8303');
      const form = page.getByRole('region', { name: 'Review the asset register' });
      await expect(form).toBeVisible();
      for (const name of ['Approve register', 'Return with a note', 'Reject']) await expect(form.getByRole('button', { name })).toBeDisabled();
      await expect(form.getByRole('button', { name: 'Withdraw approval' })).toHaveCount(0);
      expect(posts).toEqual([]);
      expect(await noSideScroll(page)).toBe(true);
      await shot(page, '8303', viewport.width);
      await clean(page);
      await choose(page, 'Review the asset register', 'Evidence', /proof · version 2/);
      await expect(form.getByRole('button', { name: 'Approve register' })).toBeEnabled();
      await expect(form.getByRole('button', { name: 'Return with a note' })).toBeDisabled();
      await form.getByRole('button', { name: 'Approve register' }).click();
      await expect(page.getByRole('region', { name: 'Review the asset register' })).toHaveCount(0);
      expect(posts.length).toBe(1);
      expect(posts[0].path).toBe('/api/v1/work/8303/reviews');
      expect(JSON.parse(posts[0].body)).toEqual({ kind: 'asset', expected_revision: 4, case_revision: 9, target_id: 501, purpose: 'register', verdict: 'approve', evidence_id: 802, note: '' });
    });

    test('8305: the schedule review sends no purpose; Withdraw approval needs a note', async ({ page }) => {
      const posts = track(page);
      await page.goto('/work/8305');
      const form = page.getByRole('region', { name: 'Review the schedule' });
      await expect(form.getByRole('button', { name: 'Withdraw approval' })).toBeVisible();
      await shot(page, '8305', viewport.width);
      await choose(page, 'Review the schedule', 'Evidence', /register · version 1/);
      await expect(form.getByRole('button', { name: 'Withdraw approval' })).toBeDisabled();
      await form.getByRole('textbox', { name: /^Note/ }).fill('Not right');
      await form.getByRole('button', { name: 'Withdraw approval' }).click();
      await expect(form).toHaveCount(0);
      expect(posts.length).toBe(1);
      expect(JSON.parse(posts[0].body)).toEqual({ kind: 'schedule', expected_revision: 4, case_revision: 9, target_id: 504, verdict: 'revoke', evidence_id: 801, note: 'Not right' });
    });

    test('8301 and 8306: no form without a listed option; no evidence leaves the buttons off with the reason', async ({ page }) => {
      await page.goto('/work/8301');
      await expect(page.getByText('No review is open for you.').first()).toBeVisible();
      await expect(page.getByRole('heading', { name: /^Review the/ })).toHaveCount(0);
      await page.goto('/work/8306');
      await expect(page.getByRole('heading', { name: 'Review the dates' })).toBeVisible();
      await expect(page.getByText('No evidence is available to attach.').first()).toBeVisible();
      await expect(page.getByRole('button', { name: 'Approve dates' })).toBeDisabled();
    });

    test('8304: the dates go as one multipart post with a file part; a non-PDF is refused', async ({ page }) => {
      const posts = track(page);
      await page.goto('/work/8304');
      await expect(page.getByRole('heading', { name: 'Review the dates' })).toBeVisible();
      await shot(page, '8304', viewport.width);
      await choose(page, 'Record the dates', 'Asset', 'FA-002');
      await choose(page, 'Record the dates', 'How the fraction is decided', 'Reviewed in-service date');
      await choose(page, 'Record the dates', 'Evidence', /proof · version 2/);
      const dates = page.getByRole('region', { name: 'Record the dates' });
      await dates.locator('input[type=file]').setInputFiles({ name: 'photo.png', mimeType: 'image/png', buffer: Buffer.from('x') });
      await expect(dates.getByRole('button', { name: 'Record the dates' })).toBeDisabled();
      await dates.locator('input[type=file]').setInputFiles(PDF);
      await expect(dates.getByRole('button', { name: 'Record the dates' })).toBeEnabled();
      await dates.getByRole('button', { name: 'Record the dates' }).click();
      await expect.poll(async () => (await log(page)).length).toBe(1);
      expect(posts.length).toBe(1);
      expect(posts[0].type).toMatch(/^multipart\/form-data; boundary=/);
      const [entry] = await log(page);
      expect(entry).toMatchObject({ route: 'dates', fields: { case_revision: '9', evidence_id: '802', asset_id: 'FA-002', fraction_basis: 'reviewed_in_service_date' }, files: { file: { filename: 'proof.pdf' } } });
      expect(entry.fields).not.toHaveProperty('delivery_date');
    });

    test('8307: Correct and resubmit sends the return ids from the read with the reason and the file', async ({ page }) => {
      const posts = track(page);
      await page.goto('/work/8307');
      const form = page.getByRole('region', { name: 'Correct and resubmit' });
      await expect(form.getByRole('button', { name: 'Correct and resubmit' })).toBeDisabled();
      await shot(page, '8307', viewport.width);
      await clean(page);
      await form.getByRole('textbox', { name: /Why the proof is corrected/ }).fill('The new proof');
      await expect(form.getByRole('button', { name: 'Correct and resubmit' })).toBeDisabled();
      await form.locator('input[type=file]').setInputFiles(PDF);
      await form.getByRole('button', { name: 'Correct and resubmit' }).click();
      await expect.poll(async () => (await log(page)).length).toBe(1);
      expect(posts.length).toBe(1);
      expect((await log(page))[0]).toMatchObject({ route: 'opening', fields: { expected_revision: '4', case_revision: '9', target_id: '502', review_id: '77', reason: 'The new proof' }, files: { file: { filename: 'proof.pdf' } } });
      await expect(page.getByRole('region', { name: 'Correct and resubmit' })).toHaveCount(0);
    });

    test('8308 and 8309: a hold is shown as returned with no resend; a changed record says so and is not repeated', async ({ page }) => {
      const posts = track(page);
      await page.goto('/work/8308');
      await choose(page, 'Review the asset register', 'Evidence', /register · version 1/);
      await page.getByRole('button', { name: 'Approve register' }).click();
      await expect(page.getByText(/A different person has to review this register/)).toBeVisible();
      await shot(page, '8308', viewport.width);
      expect(posts.length).toBe(1);
      await page.goto('/work/8309');
      await choose(page, 'Review the asset register', 'Evidence', /register · version 1/);
      await page.getByRole('button', { name: 'Approve register' }).click();
      await expect(page.getByText(/This changed while you were working. Showing the latest version./)).toBeVisible();
      expect(posts.length).toBe(2);
    });

    test('8302 and 8310: capture sends the reference and evidence; a server 422 keeps what was typed', async ({ page }) => {
      const posts = track(page);
      await page.goto('/work/8310');
      await choose(page, 'Capture the register', 'Evidence', /register · version 1/);
      await page.getByRole('textbox', { name: /Register reference/ }).fill('REG-1');
      await page.getByRole('button', { name: 'Capture the register' }).click();
      await expect(page.getByText(/That reference is already used/)).toBeVisible();
      await expect(page.getByRole('textbox', { name: /Register reference/ })).toHaveValue('REG-1');
      await page.goto('/work/8302');
      await choose(page, 'Capture the register', 'Evidence', /proof · version 2/);
      await page.getByRole('textbox', { name: /Register reference/ }).fill('REG-2');
      await page.getByRole('button', { name: 'Capture the register' }).click();
      await expect(page.getByText('No register has been captured yet.')).toHaveCount(0);
      expect(JSON.parse(posts[1].body)).toEqual({ case_revision: 9, reference: 'REG-2', evidence_id: 802 });
      expect(posts[1].path).toMatch(/^\/api\/v1\/projects\/.+\/asset-registers$/);
    });

    test('8311: a held schedule shows no zero beside the review', async ({ page }) => {
      await page.goto('/work/8311');
      await expect(page.getByRole('heading', { name: 'Review the asset register' })).toBeVisible();
      await expect(page.getByText(/^0(\.00)?$/)).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });
  });
}
