import AxeBuilder from '@axe-core/playwright';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';

import { choose, fillWhen } from './controls';

// F-100: SCR-32 Payment reminder on the live invoice reminder routes (mock/reminders-live.mjs), at 1440 and 390, axe WCAG 2.2 AA.
// Every request goes to the local mock; it sends no email and writes no money record. Invoices 7501 to 7510.
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
const GONE = /Overdue by|days overdue|Last payment|no reply in 7 days|Copy:|Kunle|84 KB/;
const at = (id: number) => `/finance/payments/00000000-0000-4000-8000-00000000${id}/invoices/${id}/reminder`;

test.use({ timezoneId: 'Africa/Lagos' });
test.beforeEach(async ({ request }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
});

const track = (page: Page) => {
  const log: { method: string; path: string; body: Record<string, unknown> }[] = [];
  page.on('request', (r) => {
    if (r.url().includes('/api/')) log.push({ method: r.method(), path: new URL(r.url()).pathname, body: r.method() === 'POST' ? JSON.parse(r.postData() ?? '{}') : {} });
  });
  return { all: log, writes: () => log.filter((l) => l.method === 'POST'), reads: () => log.filter((l) => l.method === 'GET' && /reminder$/.test(l.path)) };
};
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
const clean = async (page: Page) => {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
};
const cookies = async (context: BrowserContext, values: Record<string, string>) => {
  const url = test.info().project.use.baseURL!;
  await context.addCookies(Object.entries(values).map(([name, value]) => ({ name, value, url })));
};

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(label, () => {
    test.use({ viewport });
    const main = (page: Page) => page.locator('main#main');

    test('Payments links INV-0391 to its reminder; a row with no reminder has no link', async ({ page }) => {
      await page.goto('/finance/payments');
      const links = page.getByRole('link', { name: 'Open the reminder' });
      await expect(links).toHaveCount(2);
      await expect(links.nth(1)).toHaveAttribute('href', '/finance/payments/00000000-0000-4000-8000-000000000102/invoices/34/reminder');
      await links.nth(1).click();
      await expect(main(page).getByText('INV-0391').first()).toBeVisible();
      await expect(page).toHaveURL(/\/invoices\/34\/reminder$/);
    });

    test('7501: the live facts, the suggested text in the editor, no invented lines; Save draft posts the read’s revision then re-reads', async ({ page }) => {
      const t = track(page);
      await page.goto(at(7501));
      const m = main(page);
      await expect(m.getByText('INV-0391').first()).toBeVisible();
      await expect(m.getByText('₦6,800,000.00 outstanding')).toBeVisible();
      await expect(m.getByText('22 Oct 2026')).toBeVisible();
      await expect(m.getByText('Ngozi Obi · ngozi.obi@kora.example')).toBeVisible();
      await expect(m.getByText('None yet')).toBeVisible();
      await expect(m.getByLabel('Subject')).toHaveValue('Payment reminder: invoice INV-0391');
      await expect(m.getByText(GONE)).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await m.getByLabel('Subject').fill('Please settle INV-0391');
      await m.getByRole('button', { name: 'Save draft' }).click();
      await expect(m.getByText('Draft saved.')).toBeVisible();
      await expect(m.getByRole('button', { name: 'Send reminder' })).toBeVisible();
      await expect(m.getByText('Please settle INV-0391').first()).toBeVisible();
      expect(t.writes()).toEqual([{ method: 'POST', path: '/api/v1/projects/00000000-0000-4000-8000-000000007501/invoices/7501/reminder', body: { revision: 12, subject: 'Please settle INV-0391', message: expect.stringContaining('INV-0391'), attachment_id: null, attachment_checked: false } }]);
      // re-read after the write
      expect(t.reads().length).toBe(2);
    });

    test('7501: a 409 shows the server message and keeps the typed text; a 422 field error sits under its field', async ({ page, context }) => {
      await page.goto(at(7501));
      const m = main(page);
      await cookies(context, { psl_mock_scenario: 'w409' });
      await m.getByLabel('Subject').fill('My own subject');
      await m.getByRole('button', { name: 'Save draft' }).click();
      await expect(m.getByText('Someone changed this reminder since you opened it.')).toBeVisible();
      await expect(m.getByLabel('Subject')).toHaveValue('My own subject');
      await cookies(context, { psl_mock_scenario: 'w422' });
      await m.getByRole('button', { name: 'Save draft' }).click();
      await expect(m.getByText('The subject is not accepted.')).toBeVisible();
      await expect(m.getByLabel('Subject')).toHaveValue('My own subject');
    });

    test('7501: an empty subject sends nothing', async ({ page }) => {
      const t = track(page);
      await page.goto(at(7501));
      await main(page).getByLabel('Subject').fill('');
      await main(page).getByRole('button', { name: 'Save draft' }).click();
      await expect(main(page).getByText('Add a subject')).toBeVisible();
      expect(t.writes()).toEqual([]);
    });

    test('7502: one press sends one request; a double click sends one; the result is told from the re-read and no second Send is offered', async ({ page }) => {
      const t = track(page);
      await page.goto(at(7502));
      const m = main(page);
      await expect(m.getByText('This sends to the client.')).toBeVisible();
      await expect(m.getByRole('button', { name: 'Schedule' })).toBeVisible();
      await m.getByRole('button', { name: 'Send reminder' }).dblclick();
      await expect(m.getByText('Sent. Delivery not confirmed yet.')).toBeVisible();
      expect(t.writes()).toEqual([{ method: 'POST', path: '/api/v1/projects/00000000-0000-4000-8000-000000007502/invoices/7502/reminder/actions', body: { action: 'send', draft_id: 801, revision: 12 } }]);
      await expect(m.getByRole('button', { name: 'Send reminder' })).toHaveCount(0);
      await expect(m.getByRole('button', { name: 'Check mailbox' })).toBeVisible();
      await expect(m.getByText('Synthetic mailbox')).toBeVisible();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('7502: a send answered 503 after it ran shows Delivery not confirmed yet, offers no new Send and sends nothing again', async ({ page, context }) => {
      const t = track(page);
      await cookies(context, { psl_mock_scenario: 'w503ran' });
      await page.goto(at(7502));
      await main(page).getByRole('button', { name: 'Send reminder' }).click();
      await expect(main(page).getByText('We couldn’t confirm that this happened. Check the page before trying again.').first()).toBeVisible();
      await expect(main(page).getByText('Delivery not confirmed yet').first()).toBeVisible();
      await expect(main(page).getByRole('button', { name: 'Send reminder' })).toHaveCount(0);
      expect(t.writes()).toHaveLength(1);
    });

    test('7502: a send whose answer is lost and which did not happen stays locked', async ({ page, context }) => {
      const t = track(page);
      await cookies(context, { psl_mock_scenario: 'w503' });
      await page.goto(at(7502));
      await main(page).getByRole('button', { name: 'Send reminder' }).click();
      await expect(main(page).getByText('We couldn’t confirm that this happened. Check the page before trying again.').first()).toBeVisible();
      await expect(main(page).getByRole('button', { name: 'Send reminder' })).toBeDisabled();
      expect(t.writes()).toHaveLength(1);
    });

    test('7502: Schedule posts an ISO date-time; Cancel schedule then posts the cancel with the revision', async ({ page }) => {
      const t = track(page);
      await page.goto(at(7502));
      const m = main(page);
      await m.getByRole('button', { name: 'Schedule', exact: true }).click();
      await fillWhen(m, 'Send on', '2030-12-03T09:30');
      await m.getByRole('button', { name: 'Schedule send' }).click();
      await expect(m.getByText(/^Scheduled for 3 Dec 2030/).first()).toBeVisible();
      expect(t.writes()[0].body).toEqual({ action: 'send', draft_id: 801, revision: 12, scheduled_for: '2030-12-03T08:30:00.000Z' });
      await expect(m.getByText('Synthetic mailbox')).toBeVisible();
      await m.getByRole('button', { name: 'Cancel schedule' }).click();
      await expect(m.getByText('The schedule is cancelled.')).toBeVisible();
      expect(t.writes()[1].body).toEqual({ action: 'cancel_schedule', dispatch_id: 901, revision: 13 });
      await expect(m.getByRole('button', { name: 'Send reminder' })).toBeVisible();
    });

    test('7508: no Schedule when the server does not allow it, and no recipient disables Send with the reason', async ({ page }) => {
      await page.goto(at(7508));
      const m = main(page);
      await expect(m.getByRole('button', { name: 'Schedule', exact: true })).toHaveCount(0);
      await expect(m.getByRole('button', { name: 'Send reminder' })).toBeDisabled();
      await expect(m.getByText('No recipient is set up for this invoice').first()).toBeVisible();
      expect(await noSideScroll(page)).toBe(true);
    });

    test('7503: a hold is shown as given and Send, Schedule and Edit are off', async ({ page }) => {
      const t = track(page);
      await page.goto(at(7503));
      const m = main(page);
      await expect(m.getByText('No sender is configured for reminders').first()).toBeVisible();
      await expect(m.getByRole('button', { name: 'Send reminder' })).toBeDisabled();
      await expect(m.getByRole('button', { name: 'Edit' })).toBeDisabled();
      expect(t.writes()).toEqual([]);
      await clean(page);
    });

    test('7502: Not now needs a reason; with one it posts it and the page says nothing was sent', async ({ page }) => {
      const t = track(page);
      await page.goto(at(7502));
      const m = main(page);
      await m.getByRole('button', { name: 'Not now' }).click();
      await m.getByRole('button', { name: 'Set aside', exact: true }).click();
      await expect(m.getByText('Say why this is being set aside')).toBeVisible();
      expect(t.writes()).toEqual([]);
      await m.getByLabel('Why is this being set aside?').fill('Client is paying this week');
      await m.getByRole('button', { name: 'Set aside', exact: true }).click();
      await expect(m.getByText('Set aside, nothing was sent').first()).toBeVisible();
      expect(t.writes()).toEqual([{ method: 'POST', path: '/api/v1/projects/00000000-0000-4000-8000-000000007502/invoices/7502/reminder/actions', body: { action: 'set_aside', draft_id: 801, revision: 12, reason: 'Client is paying this week' } }]);
      await expect(m.getByRole('button', { name: 'Send reminder' })).toHaveCount(0);
    });

    test('7504: scheduled shows its time and mode, Cancel schedule and Check mailbox, and no Send', async ({ page }) => {
      await page.goto(at(7504));
      const m = main(page);
      await expect(m.getByText(/Scheduled for 30 Nov 2030/).first()).toBeVisible();
      await expect(m.getByText('Synthetic mailbox')).toBeVisible();
      await expect(m.getByRole('button', { name: 'Cancel schedule' })).toBeVisible();
      await expect(m.getByRole('button', { name: 'Check mailbox' })).toBeVisible();
      await expect(m.getByRole('button', { name: 'Send reminder' })).toHaveCount(0);
      await clean(page);
    });

    test('7505: Check mailbox posts {action, dispatch_id} and the re-read shows the delivery', async ({ page }) => {
      const t = track(page);
      await page.goto(at(7505));
      const m = main(page);
      await expect(m.getByText('Delivery not confirmed yet').first()).toBeVisible();
      await m.getByRole('button', { name: 'Check mailbox' }).click();
      await expect(m.getByText(/Delivered · MBX-0002/).first()).toBeVisible();
      expect(t.writes()).toEqual([{ method: 'POST', path: '/api/v1/projects/00000000-0000-4000-8000-000000007505/invoices/7505/reminder/actions', body: { action: 'check_mailbox', dispatch_id: 901 } }]);
    });

    test('7505: Record delivery takes the proof from the list and posts the confirm', async ({ page }) => {
      const t = track(page);
      await page.goto(at(7505));
      const m = main(page);
      await m.getByRole('button', { name: 'Record delivery' }).click();
      await m.getByRole('button', { name: 'Record delivery' }).last().click();
      await expect(m.getByText('Choose the proof').last()).toBeVisible();
      expect(t.writes()).toEqual([]);
      await choose(m, 'Proof', 'Client email reply');
      await m.getByRole('radio', { name: 'Not delivered' }).check();
      await m.getByLabel('Reference').fill('EML-77');
      await m.getByRole('button', { name: 'Record delivery' }).last().click();
      await expect(m.getByText(/Not delivered · EML-77/).first()).toBeVisible();
      expect(t.writes()).toEqual([{ method: 'POST', path: '/api/v1/projects/00000000-0000-4000-8000-000000007505/invoices/7505/reminder/actions', body: { action: 'confirm', dispatch_id: 901, revision: 12, evidence_id: 62, delivered: false, reference: 'EML-77' } }]);
    });

    test('7506: manual evidence with no right to confirm offers neither Check mailbox nor Record delivery', async ({ page }) => {
      await page.goto(at(7506));
      const m = main(page);
      await expect(m.getByText('Manual evidence')).toBeVisible();
      await expect(m.getByText('Delivery not confirmed yet').first()).toBeVisible();
      await expect(m.getByRole('button', { name: 'Check mailbox' })).toHaveCount(0);
      await expect(m.getByRole('button', { name: 'Record delivery' })).toHaveCount(0);
      await expect(m.getByRole('button', { name: 'Send reminder' })).toHaveCount(0);
    });

    test('7507: delivered, with the follow-up lines from timing and nothing invented', async ({ page }) => {
      await page.goto(at(7507));
      const m = main(page);
      await expect(m.getByText(/Delivered · MBX-0001/).first()).toBeVisible();
      await expect(m.getByText('Follow-up interval: 7 days')).toBeVisible();
      await expect(m.getByText('Earliest follow-up: 7 Dec 2026')).toBeVisible();
      await expect(m.getByText('Waiting for the original receipt')).toHaveCount(0);
      await expect(m.getByText(GONE)).toHaveCount(0);
      await clean(page);
    });

    test('7509: another currency, no due date reads Unknown, waiting for the receipt, no earliest date', async ({ page }) => {
      await page.goto(at(7509));
      const m = main(page);
      await expect(m.getByText('USD 12,000.00 outstanding')).toBeVisible();
      await expect(m.getByText('Unknown').first()).toBeVisible();
      await expect(m.getByText('Waiting for the original receipt')).toBeVisible();
      await expect(m.getByText('Earliest follow-up')).toHaveCount(0);
    });

    test('errors: 404 and 500 each show their own state; a malformed address makes no request', async ({ page, context }) => {
      const t = track(page);
      await page.goto('/finance/payments/not-a-uuid/invoices/12/reminder');
      await expect(main(page).getByText('This invoice could not be found.')).toBeVisible();
      await page.goto(`/finance/payments/00000000-0000-4000-8000-000000007501/invoices/abc/reminder`);
      await expect(main(page).getByText('This invoice could not be found.')).toBeVisible();
      expect(t.all.filter((l) => /reminder/.test(l.path))).toEqual([]);
      await page.goto('/finance/payments/00000000-0000-4000-8000-000000009999/invoices/9999/reminder');
      await expect(main(page).getByText('This invoice is not available.')).toBeVisible();
      await cookies(context, { psl_mock_scenario: '500' });
      await page.goto(at(7501));
      await expect(main(page).getByRole('button', { name: 'Try again' })).toBeVisible();
    });

    test('a person without Finance access sees no draft and no buttons', async ({ page, context }) => {
      await cookies(context, { psl_mock_persona: 'pm' });
      await page.goto(at(7502));
      await expect(main(page).getByText('You do not have access to this invoice')).toBeVisible();
      await expect(main(page).getByText('Your role does not allow this.')).toHaveCount(0);
      await expect(main(page).getByText('Payment reminder: invoice INV-0391')).toHaveCount(0);
      await expect(main(page).getByRole('button', { name: /Send|Edit|Not now|Save/ })).toHaveCount(0);
    });

    test('no request goes to the reminder rules', async ({ page }) => {
      const t = track(page);
      await page.goto(at(7507));
      await expect(main(page).getByText('INV-0391').first()).toBeVisible();
      expect(t.all.filter((l) => /payment-reminder-rules/.test(l.path))).toEqual([]);
    });
  });
}
