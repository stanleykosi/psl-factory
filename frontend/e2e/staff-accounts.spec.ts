import AxeBuilder from '@axe-core/playwright';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';

// F-76: staff accounts, read-only (mock/staff.mjs), at 1440 and 390.
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];

async function as(context: BrowserContext, persona = 'admin') {
  const url = test.info().project.use.baseURL!;
  await context.addCookies([{ name: 'psl_mock_persona', value: persona, url }]);
}
const scenario = (page: Page, value: string) =>
  page.route('**/api/v1/staff**', (route) => route.continue({ headers: { ...route.request().headers(), 'x-mock-scenario': value } }));
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
const clean = async (page: Page) => {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
};
const main = (page: Page) => page.locator('main#main');

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(label, () => {
    test.use({ viewport });
    const phone = viewport.width < 720;

    test('the list shows people, counts, states and the invited group, and pages on', async ({ page, context }) => {
      await as(context);
      const writes: string[] = [];
      page.on('request', (r) => r.url().includes('/api/') && r.method() !== 'GET' && writes.push(`${r.method()} ${r.url()}`));
      await page.goto('/setup/staff');
      await expect(main(page).getByText('31 people')).toBeVisible();
      await expect(page.getByRole('tab', { name: 'Staff accounts' })).toHaveAttribute('aria-selected', 'true');
      await expect(main(page).getByRole('link', { name: 'Ada Okafor' })).toBeVisible();
      await expect(main(page).getByText('Never signed in').first()).toBeVisible();
      await expect(main(page).getByText('Invite sent 2 days ago').or(main(page).getByText(/Invite sent \d+ days? ago/).first()).first()).toBeVisible();
      expect(await noSideScroll(page)).toBe(true);
      await page.screenshot({ path: test.info().outputPath(`list-${viewport.width}.png`), fullPage: true });
      await clean(page);
      await main(page).getByRole('button', { name: 'Show more' }).first().click();
      await expect(main(page).getByRole('link', { name: 'Queen Ibe' })).toBeVisible();
      await expect(main(page).getByText('31 people')).toBeVisible();
      expect(writes).toEqual([]);
    });

    test('a person page shows access by workspace and goes back to the list', async ({ page, context }) => {
      await as(context);
      await page.goto('/setup/staff');
      await main(page).getByRole('link', { name: 'Ada Okafor' }).click();
      await expect(main(page).getByRole('heading', { name: 'Ada Okafor' })).toBeVisible();
      await expect(main(page).getByText('Lagoon Health')).toBeVisible();
      await expect(main(page).getByText('No primary role set')).toBeVisible();
      await expect(page.getByRole('tab', { name: 'Staff accounts' })).toHaveAttribute('aria-selected', 'true');
      expect(await noSideScroll(page)).toBe(true);
      await page.screenshot({ path: test.info().outputPath(`person-${viewport.width}.png`), fullPage: true });
      await clean(page);
      if (phone) await page.getByRole('link', { name: /Staff accounts/ }).last().click();
      else await main(page).getByRole('link', { name: 'Staff accounts' }).click();
      await expect(main(page).getByText('31 people')).toBeVisible();
    });

    test('403 shows the not-open state and drops the frame; a non-numeric id makes no staff call', async ({ page, context }) => {
      await as(context);
      await scenario(page, '403');
      await page.goto('/setup/staff');
      await expect(main(page).getByText(/isn.t open to your role/)).toBeVisible();
      await expect(main(page).getByRole('table')).toHaveCount(0);
      await page.unroute('**/api/v1/staff**');
      const staffCalls: string[] = [];
      page.on('request', (r) => new URL(r.url()).pathname.startsWith('/api/v1/staff') && staffCalls.push(r.url()));
      await page.goto('/setup/staff/abc');
      await expect(main(page).getByText(/isn.t open to your role/)).toBeVisible();
      expect(staffCalls).toEqual([]);
    });

    test('a failed read shows the error card and Try again reads again', async ({ page, context }) => {
      await as(context);
      await scenario(page, '503');
      await page.goto('/setup/staff');
      await expect(main(page).getByText('We couldn’t load the staff accounts. Your work is safe; nothing was changed.')).toBeVisible();
      await page.unroute('**/api/v1/staff**');
      await main(page).getByRole('button', { name: 'Try again' }).click();
      await expect(main(page).getByText('31 people')).toBeVisible();
    });
  });
}
