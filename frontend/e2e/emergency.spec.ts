import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page, type Request } from '@playwright/test';

// F-69 emergency change (work ids 8001 to 8009) against the live-shaped mock: each board at 1440 and 390 with no sideways scroll and
// axe WCAG 2.2 AA clean, a form that sends nothing while invalid, and the report review answered from the re-read.
const DESKTOP = { width: 1440, height: 900 };
const PHONE = { width: 390, height: 844 };
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;

test.use({ timezoneId: 'Africa/Lagos' });

async function expectNoAxeViolations(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
}
const noHorizontalScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
const writes = (page: Page) => {
  const out: string[] = [];
  page.on('request', (r: Request) => {
    if (r.method() === 'POST' && r.url().includes('/api/v1/')) out.push(new URL(r.url()).pathname);
  });
  return out;
};

for (const [label, viewport] of [
  ['desktop 1440', DESKTOP],
  ['phone 390', PHONE],
] as const) {
  test.describe(label, () => {
    test.use({
      viewport,
      ...(viewport === PHONE ? { hasTouch: true, isMobile: true } : {}),
    });
    test.beforeEach(async () => {
      expect((await fetch(`${MOCK}/__mock/reset`, { method: 'POST' })).status).toBe(204);
    });

    for (const [id, words] of [
      [8001, 'CTO refused the preauthorisation.'],
      [8002, 'Record what happened'],
      [8003, 'Review the outcome'],
      [8004, 'Retrospective decision'],
      [8005, 'Review the report'],
      [8006, 'The emergency is closed'],
    ] as const) {
      test(`${id}: ${words}, one h1, no sideways scroll, axe clean`, async ({ page }) => {
        await page.goto(`/work/${id}`);
        await expect(page.getByText(words).first()).toBeVisible();
        await expect(page.getByRole('heading', { level: 1 })).toHaveCount(1);
        expect(await noHorizontalScroll(page)).toBe(true);
        await expectNoAxeViolations(page);
      });
    }

    test('8002: an empty record form sends nothing and shows its messages', async ({ page }) => {
      const sent = writes(page);
      await page.goto('/work/8002');
      await page.getByRole('button', { name: 'Record outcome' }).click();
      await expect(page.getByText('Say when it was implemented')).toBeVisible();
      expect(sent).toEqual([]);
    });

    test('8005: approving the report is told from the re-read', async ({ page }) => {
      const sent = writes(page);
      await page.goto('/work/8005');
      await page.getByRole('button', { name: 'Approve report' }).click();
      await expect(page.getByText('The emergency is closed')).toBeVisible();
      expect(sent).toEqual(['/api/v1/work/8005/reviews']);
    });
  });
}
