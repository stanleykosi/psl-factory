// F-59: password reset, against the contract mock (fixture token, no real credentials).
import AxeBuilder from '@axe-core/playwright';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';

const DESKTOP = { width: 1440, height: 900 };
const PHONE = { width: 390, height: 844 };
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;
const LINK = '/accounts/recovery/link/';
const GOOD = 'a-long-enough-password';

async function expectNoAxeViolations(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
}

async function setCookies(context: BrowserContext, cookies: Record<string, string>) {
  const url = test.info().project.use.baseURL!;
  await context.addCookies(Object.entries(cookies).map(([name, value]) => ({ name, value, url })));
}

// A person who forgot a password is signed out.
test.beforeEach(async ({ request, context }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
  await setCookies(context, { psl_mock_session: 'out' });
});

async function fillPasswords(page: Page, password = GOOD, confirm = password) {
  await page.getByLabel('New password', { exact: true }).fill(password);
  await page.getByLabel('Confirm new password').fill(confirm);
}

for (const [name, size] of [['desktop', DESKTOP], ['phone', PHONE]] as const) {
  test.describe(`ask for a link, ${name}`, () => {
    test('layout, Enter does not change the address, sent state, axe clean', async ({ page }) => {
      await page.setViewportSize(size);
      await page.goto('/accounts/recovery/');
      await expect(page).toHaveTitle('Reset your password');
      await expect(page.getByRole('heading', { level: 1, name: 'Reset your password' })).toBeVisible();
      await expect(page.getByText('Enter your work email. If it has an account, we’ll send a reset link that works for 30 minutes.')).toBeVisible();
      await expect(page.getByRole('link', { name: 'My work' })).toHaveCount(0);
      await expect(page.getByRole('navigation')).toHaveCount(0);
      if (name === 'phone') expect((await page.getByLabel('Work email').boundingBox())!.height).toBe(48);
      await expectNoAxeViolations(page);
      await page.getByLabel('Work email').fill('nope');
      await page.getByLabel('Work email').press('Enter');
      await expect(page.getByText('Enter your work email.', { exact: true })).toBeVisible();
      await expectNoAxeViolations(page);
      await page.getByLabel('Work email').fill('unknown@psl.example');
      await page.getByLabel('Work email').press('Enter');
      const heading = page.getByRole('heading', { name: 'Check your email.' });
      await expect(heading).toBeFocused();
      await expect(page.getByText('If unknown@psl.example has an account, a link is on its way.')).toBeVisible();
      expect(page.url()).toMatch(/\/accounts\/recovery\/?$/);
      await expectNoAxeViolations(page);
      await page.getByRole('button', { name: 'Use a different email' }).click();
      await expect(page.getByLabel('Work email')).toHaveValue('unknown@psl.example');
    });
  });

  test.describe(`open the link, ${name}`, () => {
    test('good link: address cleared, form, change, done, reload is unusable, axe clean', async ({ page }) => {
      await page.setViewportSize(size);
      await page.goto(`${LINK}#mock-recovery-good`);
      await expect(page.getByRole('button', { name: 'Change password' })).toBeVisible();
      await expect(page).toHaveTitle('Choose a new password');
      expect(page.url()).toMatch(/\/accounts\/recovery\/link\/?$/);
      expect(await page.locator('meta[name=referrer]').getAttribute('content')).toBe('no-referrer');
      const stored = await page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }, document.cookie]));
      expect(stored).not.toContain('mock-recovery-good');
      await expect(page.getByText('At least 12 characters')).toBeVisible();
      await expect(page.getByRole('navigation')).toHaveCount(0);
      await expectNoAxeViolations(page);
      // A reload with no fragment still shows the form while the binding is valid.
      await page.reload();
      await expect(page.getByRole('button', { name: 'Change password' })).toBeVisible();
      await fillPasswords(page, 'short');
      await page.getByRole('button', { name: 'Change password' }).click();
      await expect(page.getByText('This password is too short. It must contain at least 12 characters.')).toBeVisible();
      await expect(page.getByLabel('New password', { exact: true })).toHaveValue('');
      await expectNoAxeViolations(page);
      await fillPasswords(page);
      await page.getByRole('button', { name: 'Change password' }).click();
      await expect(page.getByRole('heading', { name: 'Your password is changed.' })).toBeFocused();
      await expect(page.getByRole('link', { name: 'Sign in' })).toHaveAttribute('href', '/sign-in');
      expect(page.url()).not.toContain('sign-in');
      await expectNoAxeViolations(page);
      await page.reload();
      await expect(page.getByText('This link can’t be used')).toBeVisible();
    });

    test('a wrong link shows the unusable state; axe clean', async ({ page }) => {
      await page.setViewportSize(size);
      await page.goto(`${LINK}#mock-recovery-expired`);
      await expect(page.getByText('This link can’t be used')).toBeVisible();
      await expect(page.getByText('It may have expired or already been used. You can ask for a new one.')).toBeVisible();
      await expect(page.getByRole('link', { name: 'Send me a new link' })).toBeVisible();
      await expectNoAxeViolations(page);
    });
  });
}

test('scenario 500 on the request shows the fixed callout', async ({ page, context }) => {
  await setCookies(context, { psl_mock_scenario: '500' });
  await page.goto('/accounts/recovery/');
  await page.getByLabel('Work email').fill('ada.okafor@psl.example');
  await page.getByRole('button', { name: 'Send reset link' }).click();
  await expect(page.locator('.psl-callout[role=alert]')).toHaveText('Reset isn’t working right now. Try again in a moment. Nothing was changed.');
  await expect(page.getByLabel('Work email')).toHaveValue('ada.okafor@psl.example');
  await expectNoAxeViolations(page);
});

test('the sign-in page links to the reset page', async ({ page }) => {
  await page.goto('/sign-in');
  await page.getByRole('link', { name: 'Forgot your password?' }).click();
  await expect(page.getByRole('heading', { level: 1, name: 'Reset your password' })).toBeVisible();
});
