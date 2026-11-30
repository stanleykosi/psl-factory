import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

// All exceptions (SCR-10) and Verified outputs (SCR-14) on the live work list against the contract mock, at 390 and 1440.
const DESKTOP = { width: 1440, height: 900 };
const PHONE = { width: 390, height: 844 };
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];

test.use({ timezoneId: 'Africa/Lagos' });

// The shell itself closes for a person with no sections, so the empty and closed lists are answered at the list request.
const answer = (page: Page, status: number, body: unknown) =>
  page.route('**/api/v1/work?*', (route) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) }));
const EMPTY = { items: [], page: 1, next_page: null, as_of: '2026-11-23T11:00:00Z', page_size: 10, total: null, total_coverage: 'incomplete', limited: false, lines: [], evaluated: 0, deferred: [], payroll_questions: [] };
const noAxeViolations = async (page: Page) => {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
};
const loaded = (page: Page) => expect(page.getByText(/^Loading /)).toHaveCount(0);
const shot = (page: Page, name: string) => page.screenshot({ path: test.info().outputPath(`${name}.png`), fullPage: true });
const scrollWidth = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth);

for (const [label, viewport] of [['desktop 1440', DESKTOP], ['phone 390', PHONE]] as const) {
  test.describe(label, () => {
    test.use({ viewport });
    const phone = viewport.width < 720;

    test('exceptions: 10 rows, Show more adds the next page, coverage lines, rows per page, since and station', async ({ page }) => {
      const lists: string[] = [];
      page.on('request', (request) => {
        if (request.url().includes('/api/v1/')) lists.push(`${request.method()} ${new URL(request.url()).pathname}${new URL(request.url()).search}`);
      });
      await page.goto('/exceptions');
      await loaded(page);
      await expect(page.getByRole('heading', { level: 1 })).toHaveText('All exceptions');
      await expect(page).toHaveTitle('All exceptions · PSL Factory');
      await expect(page.locator(phone ? '.exc-card' : 'tbody tr')).toHaveCount(10);
      await expect(page.getByText('10+ OPEN')).toBeVisible();
      await expect(page.getByText(/^Since \d\d \w{3} \d\d:\d\d$/).first()).toBeVisible();
      await expect(page.getByText(/^Station \d of 5 · /).first()).toBeVisible();
      await expect(page.getByText('This list may be incomplete. Some work could not be checked yet.')).toBeVisible();
      await expect(page.getByRole('radio', { name: '50' })).toHaveCount(1);
      await shot(page, `exceptions-${viewport.width}`);
      await noAxeViolations(page);
      await page.getByRole('button', { name: 'Show more' }).click();
      await expect(page.locator(phone ? '.exc-card' : 'tbody tr')).toHaveCount(20);
      expect(await scrollWidth(page)).toBeLessThanOrEqual(viewport.width);
      expect(lists.filter((l) => l.includes('/api/v1/work?'))).toEqual(['GET /api/v1/work?queue=exceptions&page=1&limit=10', 'GET /api/v1/work?queue=exceptions&page=2&limit=10']);
      expect(lists.some((l) => l.includes('/api/v1/exceptions') || !l.startsWith('GET'))).toBe(false);
    });

    test('exceptions: an empty list says so, a closed list says it is not open to the role', async ({ page }) => {
      await answer(page, 200, EMPTY);
      await page.goto('/exceptions');
      await expect(page.getByRole('heading', { level: 2, name: 'No exceptions right now.' })).toBeVisible();
      await shot(page, `exceptions-${viewport.width}-empty`);
      await page.unroute('**/api/v1/work?*');
      await answer(page, 403, { code: 'queue_not_open', message: 'No.' });
      await page.goto('/exceptions');
      await expect(page.getByText('This list isn’t open to your role.')).toBeVisible();
    });

    test('verified: rows, station, proof on a row with and without an output, month filter, empty state', async ({ page }) => {
      await page.goto('/verified');
      await loaded(page);
      await expect(page.getByRole('heading', { level: 1 })).toHaveText('Verified outputs');
      await expect(page.locator(phone ? '.ver-card' : 'tbody tr')).toHaveCount(10);
      await expect(page.getByText('10+ VERIFIED')).toBeVisible();
      await expect(page.getByText('All 5 stations done').first()).toBeVisible();
      await expect(page.getByRole('button', { name: 'Open output' }).first()).toBeVisible();
      await shot(page, `verified-${viewport.width}`);
      await noAxeViolations(page);
      expect(await scrollWidth(page)).toBeLessThanOrEqual(viewport.width);
      // The mock's id 413 has no output (ids are listed in mock/live-work.mjs).
      await page.getByRole('button', { name: 'Show more' }).click();
      const none = page.locator(phone ? '.ver-card' : 'tbody tr').filter({ has: page.getByRole('link', { name: /INV-0386 / }) });
      await expect(none.getByText('No output file is attached. Open the item for its records.')).toBeVisible();
      await expect(none.getByRole('button', { name: 'Open output' })).toHaveCount(0);
      // The verified-month filter: October 2026 has a complete count in the mock.
      await page.getByRole('button', { name: 'Filter' }).click();
      await page.getByRole('combobox', { name: 'Verified' }).click();
      await page.getByRole('option', { name: 'October 2026' }).click();
      await page.getByRole('button', { name: 'Show results' }).click();
      await expect(page.getByText('6 VERIFIED')).toBeVisible();
      await expect(page.getByRole('button', { name: 'Remove Verified filter' })).toBeVisible();
      await shot(page, `verified-${viewport.width}-october`);
      await answer(page, 200, EMPTY);
      await page.goto('/verified');
      await expect(page.getByRole('heading', { level: 2, name: 'Nothing has been verified yet.' })).toBeVisible();
      await shot(page, `verified-${viewport.width}-empty`);
    });
  });
}
