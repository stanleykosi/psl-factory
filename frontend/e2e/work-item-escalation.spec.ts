import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

// F-121: the escalation line (SCR-51) on the live work item, on the live shapes (mock/escalation-live.mjs), at 1440 and 390.
// Sample data only.
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];

test.beforeEach(async ({ request }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
});

const track = (page: Page) => {
  const log: { method: string; path: string; body: Record<string, unknown> }[] = [];
  page.on('request', (r) => {
    if (r.url().includes('/api/')) log.push({ method: r.method(), path: new URL(r.url()).pathname, body: r.method() === 'POST' ? JSON.parse(r.postData() ?? '{}') : {} });
  });
  return { all: log, writes: () => log.filter((l) => l.method === 'POST') };
};
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
const clean = async (page: Page) => {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
};
const GONE = /Tola found|days late|Raised by|ISS-\d|asked \d+ times/i;
const scenario = (page: Page, value: string) => page.context().addCookies([{ name: 'psl_mock_scenario', value, domain: 'localhost', path: '/' }]);

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(label, () => {
    test.use({ viewport });

    test('7201 investigating: what is asked for and the next line, nothing invented, no write on load', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7201');
      await expect(main.getByText('Asked for')).toBeVisible();
      await expect(main.getByText('Escalate to the client').first()).toBeVisible();
      await expect(main.getByText('Next: Tola is gathering the facts.')).toBeVisible();
      await expect(main.getByText(GONE)).toHaveCount(0);
      await expect(main.getByRole('button', { name: /Escalate|Don’t|Return|Send for review|Approve/ })).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      expect(t.writes()).toEqual([]);
    });

    test('7202 decide: three buttons, a blank note stops the refusal and the return, approve sends once', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7202');
      await expect(main.getByRole('heading', { name: 'Decide · PMO Lead' })).toBeVisible();
      await expect(main.getByText('Escalating means a formal message to the client’s sponsor, reviewed before it is sent.')).toBeVisible();
      await expect(main.getByRole('button', { name: 'Escalate to the client' })).toBeEnabled();
      await expect(main.getByRole('button', { name: 'Don’t escalate' })).toBeDisabled();
      await expect(main.getByRole('button', { name: 'Return for rework' })).toBeDisabled();
      await expect(main.getByText('Add a note to return or refuse').first()).toBeVisible();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      expect(t.writes()).toEqual([]);
      await main.getByRole('button', { name: 'Escalate to the client' }).dblclick();
      await expect(main.getByText(/Done\. This item is now/)).toBeVisible();
      expect(t.writes()).toHaveLength(1);
      expect(t.writes()[0].path).toBe('/api/v1/work/7202/escalation');
      expect(t.writes()[0].body).toEqual({ action: 'decide_client_action', expected_revision: 8, case_revision: 41, request_id: 8800, role: 'PMO Lead', verdict: 'approve', note: '', delegated: false });
      await expect(main.getByText('Message v1')).toBeVisible();
      await expect(main.getByText(/Delivery recorded|Delivered|verified/i)).toHaveCount(0);
    });

    test('7202 decide: a note lets Don’t escalate send reject', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7202');
      await main.getByLabel('Note (needed to return or refuse)').fill('  Not now.  ');
      await main.getByRole('button', { name: 'Don’t escalate' }).click();
      await expect(main.getByText(/decided not to escalate on/)).toBeVisible();
      expect(t.writes()).toHaveLength(1);
      expect(t.writes()[0].body).toMatchObject({ verdict: 'reject', note: 'Not now.' });
      await expect(main.getByRole('button', { name: /Escalate to the client|Don’t escalate|Return for rework/ })).toHaveCount(0);
    });

    test('7209 no decision rights: none of the decision controls', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/7209');
      await expect(main.getByText('Asked for')).toBeVisible();
      await expect(main.getByRole('button', { name: /Escalate to the client|Don’t escalate|Return for rework/ })).toHaveCount(0);
      await expect(main.getByText('Decide ·')).toHaveCount(0);
    });

    test('7203 declined and 7204 rework: the right words, the note in quotes, no decide buttons', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/7203');
      await expect(main.getByText(/PMO Lead decided not to escalate on .*“Their new lead starts Monday\. Ask them directly first\.”/).first()).toBeVisible();
      await expect(main.getByRole('button', { name: /Escalate to the client|Don’t escalate/ })).toHaveCount(0);
      await expect(main.getByText(GONE)).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await page.goto('/work/7204');
      await expect(main.getByText(/PMO Lead returned this for rework on/).first()).toBeVisible();
      await expect(main.getByText(/not to escalate/)).toHaveCount(0);
    });

    test('7205 drafted: the message as given, send for review sends the version', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7205');
      await expect(main.getByText('Message v1')).toBeVisible();
      await expect(main.getByText('The signed data-access form for the Lagoon Health migration.')).toBeVisible();
      await expect(main.getByText('Recipients: Amara Nwosu (sponsor), Ifeanyi Obi (finance contact)')).toBeVisible();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await main.getByRole('button', { name: 'Send for review' }).click();
      await expect(main.getByText(/Done\. This item is now/)).toBeVisible();
      expect(t.writes()).toHaveLength(1);
      expect(t.writes()[0].body).toEqual({ action: 'request_communication_review', expected_revision: 8, case_revision: 41, version_id: 9101 });
      await expect(main.getByRole('button', { name: 'Approve and send' })).toBeVisible();
    });

    test('7210 recipients not available: said, none invented', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/7210');
      await expect(main.getByText('Recipients not available to you.')).toBeVisible();
      await expect(main.getByText('Amara')).toHaveCount(0);
    });

    test('7206 review: approve posts a document review and never says sent; return needs a note', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7206');
      await expect(main.getByText('Message v1 · to Amara Nwosu (sponsor), Ifeanyi Obi (finance contact)')).toBeVisible();
      await expect(main.getByRole('button', { name: 'Return with a note' })).toBeDisabled();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await main.getByRole('button', { name: 'Approve and send' }).click();
      await expect(main.getByText(/Done\. This item is now/)).toBeVisible();
      expect(t.writes()).toHaveLength(1);
      expect(t.writes()[0].path).toBe('/api/v1/work/7206/reviews');
      expect(t.writes()[0].body).toEqual({ kind: 'document', expected_revision: 8, case_revision: 41, version_id: 9101, verdict: 'approve', note: '' });
      await expect(main.getByText(/Delivery recorded|Delivered|\bSent\b|verified/i)).toHaveCount(0);
    });

    test('7206 review: a note lets the return through', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7206');
      await main.getByLabel('Note (needed to return or refuse)').fill('Shorten the second part.');
      await main.getByRole('button', { name: 'Return with a note' }).click();
      await expect(main.getByText(/Done\. This item is now/)).toBeVisible();
      expect(t.writes()[0].body).toMatchObject({ verdict: 'return', note: 'Shorten the second part.' });
    });

    test('7207 delivery recorded: one row, the board sentence, verified from the state', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7207');
      await expect(main.getByText(/Delivery recorded 27 Nov/)).toHaveCount(1);
      await expect(main.getByText('This records that the message was received; it doesn’t resolve the issue.')).toBeVisible();
      await expect(main.getByText('Message v1')).toBeVisible();
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      expect(t.writes()).toEqual([]);
    });

    test('7208 uncertain: the job with Retry and Cancel, a reason is needed, cancel asks first, check is drawn', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7208');
      await expect(main.getByRole('button', { name: 'Check original delivery' })).toBeVisible();
      await expect(main.getByRole('button', { name: 'Retry' })).toBeDisabled();
      await expect(main.getByText(/Delivery recorded/)).toHaveCount(0);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
      await main.getByLabel('Reason (needed to retry or cancel)').fill('The provider was down.');
      await main.getByRole('button', { name: 'Cancel', exact: true }).click();
      expect(t.writes()).toEqual([]);
      await main.getByRole('button', { name: 'No' }).click();
      await main.getByRole('button', { name: 'Retry' }).click();
      await expect(main.getByText(/Done\. This item is now/)).toBeVisible();
      expect(t.writes()).toHaveLength(1);
      expect(t.writes()[0].body).toEqual({ action: 'recover_delivery', expected_revision: 8, case_revision: 41, job_id: 9401, operation: 'retry', reason: 'The provider was down.' });
    });

    test('7208 check original delivery posts the lookup', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7208');
      await main.getByRole('button', { name: 'Check original delivery' }).click();
      await expect(main.getByText(/Done\. This item is now/)).toBeVisible();
      expect(t.writes()[0].body).toEqual({ action: 'check_original_delivery', expected_revision: 8, case_revision: 41 });
    });

    test('7211 stale: the page re-reads, says it changed, keeps the note, sends once', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await page.goto('/work/7211');
      await main.getByLabel('Note (needed to return or refuse)').fill('My unsent note');
      await main.getByRole('button', { name: 'Return for rework' }).click();
      await expect(main.getByText('This changed while you were working. Showing the latest version.')).toBeVisible();
      await expect(main.getByLabel('Note (needed to return or refuse)')).toHaveValue('My unsent note');
      expect(t.writes()).toHaveLength(1);
    });

    test('7212 forbidden: You can’t do this with the server message', async ({ page }) => {
      const main = page.locator('main#main');
      await page.goto('/work/7212');
      await main.getByRole('button', { name: 'Escalate to the client' }).click();
      await expect(main.getByText('You can’t do this.')).toBeVisible();
    });

    test('a lost answer locks the button and says so', async ({ page }) => {
      const t = track(page);
      const main = page.locator('main#main');
      await scenario(page, 'wdrop0');
      await page.goto('/work/7202');
      await main.getByRole('button', { name: 'Escalate to the client' }).click();
      await expect(main.getByText('We couldn’t confirm that this happened. Check the page before trying again.')).toBeVisible();
      await expect(main.getByRole('button', { name: 'Escalate to the client' })).toBeDisabled();
      expect(t.writes()).toHaveLength(1);
    });

    test('a panel read 500 says so and the page still loads', async ({ page }) => {
      const main = page.locator('main#main');
      await page.route('**/api/v1/work/7202/escalation', (route) => route.fulfill({ status: 500, contentType: 'application/json', body: '{"code":"server_error","message":"Something broke."}' }));
      await page.goto('/work/7202');
      await expect(main.getByText('We couldn’t load this part of the page.')).toBeVisible();
      await expect(main.getByText('Escalation for Lagoon Health').first()).toBeVisible();
    });
  });
}
