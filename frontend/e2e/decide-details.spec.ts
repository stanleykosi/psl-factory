import { expect, test } from '@playwright/test';

// F-124: the details API 1.24.0+ serves, on the mock's live decision desk (cookie psl_mock_decide=chain for the review
// steps and the change list; task 42 is not yours and carries a hold code).
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;
const cookie = (page: import('@playwright/test').Page, name: string, value: string) => page.context().addCookies([{ name, value, domain: 'localhost', path: '/' }]);

test.beforeEach(async ({ request }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
});

for (const viewport of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
  test.describe(`${viewport.width}px`, () => {
    test.use({ viewport });

    test('the deciding board shows basis, change list, preparer and the review steps; nothing is chosen', async ({ page }) => {
      await cookie(page, 'psl_mock_decide', 'chain');
      await page.goto('/work/17/decide?task=41');
      await expect(page.getByText('Getting this decision ready…')).toHaveCount(0);
      await expect(page.getByText('Milestone 3 certificate')).toBeVisible();
      await expect(page.getByText('Prepared by')).toBeVisible();
      await expect(page.getByText('Amount: ₦4,000,000.00 to ₦4,250,000.00')).toBeVisible();
      await expect(page.getByRole('region', { name: 'Review steps' })).toContainText('Finance review');
      await expect(page.getByRole('radio', { checked: true })).toHaveCount(0);
      await expect(page.getByRole('button', { name: /^Approve v2/ })).toBeDisabled();
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    });

    test('the not-yours board gives the served reason and no controls', async ({ page }) => {
      await page.goto('/work/18/decide?task=42');
      await expect(page.getByText('It is assigned to other people.')).toBeVisible();
      await expect(page.getByText('Basis')).toBeVisible();
      await expect(page.getByRole('button', { name: /^Approve|^Return|^Reject/ })).toHaveCount(0);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    });
  });
}
