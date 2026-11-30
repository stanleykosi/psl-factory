import { expect, test, type BrowserContext, type Page } from '@playwright/test';

// F-109: SCR-37 payroll corrections against the contract mock (mock/payroll-corrections.mjs), at 1440 and 390.
const CASE = '00000000-0000-4000-8000-000000009300';
const PATH = `/finance/payroll/corrections/${CASE}`;
const DESKTOP = { width: 1440, height: 900 };
const PHONE = { width: 390, height: 844 };
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;

test.beforeEach(async ({ request }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
});

async function as(context: BrowserContext, baseURL: string, persona: string, scenario?: string) {
  await context.addCookies([
    { name: 'psl_mock_persona', value: persona, url: `${baseURL}/` },
    ...(scenario ? [{ name: 'psl_mock_scenario', value: scenario, url: `${baseURL}/` }] : []),
  ]);
}
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);


test.describe('desktop 1440', () => {
  test.use({ viewport: DESKTOP });

  test('HR Lead lists, decides and sees the re-read', async ({ page, context, baseURL }) => {
    await as(context, baseURL!, 'hr_lead');
    const writes: unknown[] = [];
    const rowReads: string[] = [];
    page.on('request', (r) => {
      if (r.method() === 'POST') writes.push(r.postDataJSON());
      if (/snapshots|finance-acknowledgement/.test(r.url())) rowReads.push(r.url());
    });
    await page.goto(PATH);
    await expect(page.getByRole('heading', { name: 'Payroll corrections' })).toBeVisible();
    await expect(page.getByText('Requested 10 Nov')).toBeVisible();
    await expect(page.getByText('Requested 08 Nov')).toBeVisible();
    await expect(page.getByText('Waiting for you')).toHaveCount(2);
    const body = await page.locator('main#main').innerText();
    for (const banned of ['S-●●●', '3 corrections', 'Note', 'HR says']) expect(body).not.toContain(banned);
    await page.screenshot({ path: process.env.SHOTS ? `${process.env.SHOTS}/desktop-list.png` : undefined });

    await page.getByRole('button', { name: /Correction #14/ }).click();
    await expect(page.getByText('PSL-NG')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Record decision' })).toBeDisabled();
    await page.getByRole('radio', { name: 'Approve' }).check();
    await page.getByRole('combobox', { name: /Proof/ }).click();
    await page.getByRole('option', { name: /Evidence 301/ }).click();
    await page.screenshot({ path: process.env.SHOTS ? `${process.env.SHOTS}/desktop-panel.png` : undefined });
    await page.getByRole('button', { name: 'Record decision' }).click();
    await expect(page.getByText('Decision recorded: Approved')).toBeVisible();
    expect(writes).toHaveLength(1);
    expect(writes[0]).toMatchObject({ action: 'decide_correction', revision: 7, request_id: 14, verdict: 'approve', successor_id: null, evidence_id: 301 });
    await expect(page.getByRole('button', { name: /Correction #14/ })).toHaveCount(0);
    expect(rowReads).toEqual([]);
    await expect(page.getByRole('button', { name: 'Confirm receipt' })).toHaveCount(0);
  });

  test('a 409 keeps the verdict', async ({ page, context, baseURL }) => {
    await as(context, baseURL!, 'hr_lead', 'stale');
    await page.goto(PATH);
    await page.getByRole('button', { name: /Correction #14/ }).click();
    await page.getByRole('radio', { name: 'Return' }).check();
    await page.getByRole('combobox', { name: /Proof/ }).click();
    await page.getByRole('option', { name: /Evidence 301/ }).click();
    await page.getByRole('button', { name: 'Record decision' }).click();
    await expect(page.getByText('This changed while you were looking. Check it and decide again.')).toBeVisible();
    await expect(page.getByRole('radio', { name: 'Return' })).toBeChecked();
    await expect(page.getByText(/Decision recorded/)).toHaveCount(0);
  });

  test('a person without HR authority sees one sentence and the same for a direct contract address', async ({ page, context, baseURL }) => {
    await as(context, baseURL!, 'pm');
    await page.goto(PATH);
    await expect(page.getByRole('heading', { name: 'This isn’t available to you.' })).toBeVisible();
    const text = await page.locator('main#main').innerText();
    for (const word of ['PSL-NG', '2026-10', 'Correction #', 'Employee ID']) expect(text).not.toContain(word);
    const status = await page.evaluate(async (c) => (await fetch(`/api/v1/projects/${c}/hr-disclosures/999`)).status, CASE);
    expect([403, 404]).toContain(status);
  });

  test('the named Finance reader sees the rows, nothing restricted leaks, and confirms receipt', async ({ page, context, baseURL }) => {
    await as(context, baseURL!, 'finance_lead');
    const writes: unknown[] = [];
    page.on('request', (r) => r.method() === 'POST' && writes.push(r.postDataJSON()));
    await page.goto(PATH);
    await expect(page.getByText('HR export awaiting your confirmation')).toBeVisible();
    await expect(page.getByText('Partial')).toBeVisible();
    await expect(page.getByText('30 rows')).toBeVisible();
    await expect(page.getByRole('table').getByRole('row')).toHaveCount(26);
    await expect(page.getByRole('table').getByText('Not recorded')).toHaveCount(1);
    await page.getByRole('button', { name: 'Next page' }).click();
    await expect(page.getByRole('table').getByRole('row')).toHaveCount(6);
    expect(page.url()).not.toMatch(/E-0|PSL-NG|201/);
    expect(await page.title()).not.toMatch(/PSL-NG|201|E-0/);
    const stored = await page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }]));
    expect(stored).not.toMatch(/PSL-NG|E-0|450000/);
    await page.screenshot({ path: process.env.SHOTS ? `${process.env.SHOTS}/desktop-finance.png` : undefined, fullPage: true });
    await page.getByRole('button', { name: 'Confirm receipt' }).click();
    await expect(page.getByText('Receipt recorded').first()).toBeVisible();
    expect(writes).toEqual([{ snapshot_id: 201, revision: 3 }]);
  });

  test('refused rows show the sentence in the section only', async ({ page, context, baseURL }) => {
    await as(context, baseURL!, 'finance_lead', 'rows403');
    await page.goto(PATH);
    await expect(page.getByText('HR export awaiting your confirmation')).toBeVisible();
    await expect(page.getByText('This isn’t available to you.')).toBeVisible();
    await expect(page.getByRole('table')).toHaveCount(0);
  });
});

test.describe('phone 390', () => {
  test.use({ viewport: PHONE });

  test('the list, then the decision as its own view, with no sideways scroll', async ({ page, context, baseURL }) => {
    await as(context, baseURL!, 'hr_lead');
    await page.goto(PATH);
    await expect(page.getByText('Requested 10 Nov')).toBeVisible();
    expect(await noSideScroll(page)).toBe(true);
    await page.screenshot({ path: process.env.SHOTS ? `${process.env.SHOTS}/phone-list.png` : undefined, fullPage: true });
    await page.getByRole('button', { name: /Correction #14/ }).click();
    await expect(page.getByText('PSL-NG')).toBeVisible();
    await expect(page.getByText('Requested 08 Nov')).toBeHidden();
    await expect(page.getByRole('radio', { name: 'Reject' })).toBeVisible();
    expect(await noSideScroll(page)).toBe(true);
    await page.screenshot({ path: process.env.SHOTS ? `${process.env.SHOTS}/phone-panel.png` : undefined, fullPage: true });
    await page.getByRole('button', { name: '← Back to the list' }).click();
    await expect(page.getByText('Requested 08 Nov')).toBeVisible();
  });

  test('the Finance rows do not widen the page', async ({ page, context, baseURL }) => {
    await as(context, baseURL!, 'finance_lead');
    await page.goto(PATH);
    await expect(page.getByRole('table')).toBeVisible();
    expect(await noSideScroll(page)).toBe(true);
    await page.screenshot({ path: process.env.SHOTS ? `${process.env.SHOTS}/phone-finance.png` : undefined, fullPage: true });
  });
});
