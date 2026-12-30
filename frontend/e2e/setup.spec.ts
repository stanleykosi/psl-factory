import AxeBuilder from '@axe-core/playwright';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';

import { choose } from './controls';

// F-74: Setup rules and the company choice on the live shapes (mock/setup-live.mjs), at 1440 and 390. Sample data only.
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
const ALPHA = '00000000-0000-4000-8000-000000007301';
const BETA = '00000000-0000-4000-8000-000000007302';
const GAMMA = '00000000-0000-4000-8000-000000007303';

test.beforeEach(async ({ request }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
});

async function as(context: BrowserContext, cookies: Record<string, string> = {}) {
  const url = test.info().project.use.baseURL!;
  await context.addCookies(Object.entries({ psl_mock_persona: 'admin', ...cookies }).map(([name, value]) => ({ name, value, url })));
}
const track = (page: Page) => {
  const log: { method: string; path: string; query: string; body: string }[] = [];
  page.on('request', (r) => {
    const url = new URL(r.url());
    if (url.pathname.startsWith('/api/')) log.push({ method: r.method(), path: url.pathname, query: url.search, body: r.postData() ?? '' });
  });
  return log;
};
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
const clean = async (page: Page) => {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`)).toEqual([]);
};
const main = (page: Page) => page.locator('main#main');

test.describe('desktop 1440', () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test('Rules opens on the company with no project chosen, and shows each row with its status', async ({ page, context }) => {
    await as(context);
    const log = track(page);
    await page.goto('/setup/rules');
    await expect(main(page).getByRole('table', { name: 'Rules and their current values' })).toBeVisible();
    await expect(page).toHaveURL(/\/setup\/rules\?company=PSL(\+|%20)Nigeria$/);
    const paths = log.map((l) => l.path);
    expect(paths).toContain('/api/v1/setup/scopes');
    expect(paths).toContain(`/api/v1/setup/${ALPHA}/rules`);
    expect(paths.indexOf('/api/v1/setup/scopes')).toBeLessThan(paths.indexOf(`/api/v1/setup/${ALPHA}/rules`));
    expect(log.filter((l) => l.path === '/api/v1/projects')).toEqual([]);
    // one company: its name, no selector; the company is the scope, not a project
    await expect(main(page).getByText('PSL Nigeria', { exact: true })).toBeVisible();
    await expect(main(page).getByRole('combobox')).toHaveCount(0);
    const table = main(page).getByRole('table', { name: 'Rules and their current values' });
    const rows = table.locator('tbody tr');
    await expect(rows).toHaveCount(10);
    const first = rows.nth(0);
    await expect(first).toContainText('Who may decide each action');
    await expect(first).toContainText('Finance Lead, Head of PMO, unmatched_role');
    await expect(first).toContainText('Active');
    await expect(rows.nth(2)).toContainText('Not set');
    await expect(rows.nth(3)).toContainText('Can’t be read');
    await expect(rows.nth(5)).toContainText('Can’t be read');
    await expect(rows.nth(8)).toContainText('Not valid');
    // the "not set" badge counts MISSING rows only
    await expect(page.getByRole('tab', { name: /Rules/ })).toContainText('2');
    await expect(main(page).getByText('2 rules aren’t set yet.')).toBeVisible();
    await expect(rows.nth(2).getByRole('link', { name: 'Open Costing rule' })).toHaveAttribute('href', '/setup/costing-rule');
    // no edit control, and no draft call for a rule value
    await expect(main(page).getByRole('button', { name: /^Edit|Set a rule/ })).toHaveCount(0);
    expect(log.filter((l) => l.path.includes('typed-drafts'))).toEqual([]);
    expect(await noSideScroll(page)).toBe(true);
    await clean(page);
  });

  test('tabs keep the company; Finance and Delivery list only their area', async ({ page, context }) => {
    await as(context, { psl_mock_setup: 'two' });
    await page.goto('/setup/rules');
    await expect(main(page).getByRole('combobox', { name: 'Company' })).toBeVisible();
    for (const [name, path] of [['Delegation', '/setup/delegation'], ['Rules', '/setup/rules'], ['Templates', '/setup/templates']] as const) {
      // 'Rules' also names the start of 'Finance rules'; the Rules tab may carry its count
      await page.getByRole('tab', { name: new RegExp(`^${name}`) }).click();
      await expect(page).toHaveURL(new RegExp(`${path}\\?company=PSL(\\+|%20)Nigeria`));
    }
    await page.goto('/setup/rules/finance?company=PSL+Nigeria');
    await expect(main(page).getByRole('tab', { name: 'Finance rules' })).toHaveAttribute('aria-selected', 'true');
    const finance = main(page).locator('.setup-desktop table tbody tr');
    await expect(finance).toHaveCount(3);
    await expect(main(page).locator('.setup-desktop table')).not.toContainText('Hypercare criteria');
    await page.goto('/setup/rules/delivery?company=PSL+Nigeria');
    await expect(main(page).locator('.setup-desktop table tbody tr')).toHaveCount(3);
    await expect(main(page).locator('.setup-desktop table')).toContainText('Hypercare criteria');
    await expect(main(page).locator('.setup-desktop table')).not.toContainText('Stage terms');
  });

  test('with two companies the selector shows, re-reads the tab and survives a reload', async ({ page, context }) => {
    await as(context, { psl_mock_setup: 'two' });
    const log = track(page);
    await page.goto('/setup/rules');
    await choose(main(page), 'Company', 'PSL Ghana');
    await expect(page).toHaveURL(/company=PSL(\+|%20)Ghana/);
    await expect.poll(() => log.some((l) => l.path === `/api/v1/setup/${GAMMA}/rules`)).toBe(true);
    await page.reload();
    await expect(page).toHaveURL(/company=PSL(\+|%20)Ghana/);
    await expect(main(page).getByRole('combobox', { name: 'Company' })).toContainText('PSL Ghana');
  });

  test('a company with no settings says so and reads no rules or delegations', async ({ page, context }) => {
    await as(context, { psl_mock_setup: 'nopolicy' });
    const log = track(page);
    for (const path of ['/setup/rules', '/setup/delegation']) {
      await page.goto(path);
      await expect(main(page).getByText('No company settings have been set up yet.')).toBeVisible();
    }
    expect(log.filter((l) => /\/(rules|delegations)$/.test(l.path))).toEqual([]);
  });

  test('a person with no company chooses a workspace on Rules and on Templates; a workspace they cannot open says so, with the selector usable', async ({ page, context }) => {
    await as(context, { psl_mock_setup: 'nocompany' });
    await page.goto('/setup/rules');
    await expect(main(page).getByRole('combobox', { name: 'Workspace' })).toBeVisible();
    await expect(main(page).getByRole('table', { name: 'Rules and their current values' })).toBeVisible();
    await choose(main(page), 'Workspace', 'Beta Pilot');
    await expect(page).toHaveURL(new RegExp(`workspace=${BETA}`));
    await expect(main(page).getByText('You don’t have access to this setup. Choose another.')).toBeVisible();
    await expect(main(page).getByRole('table')).toHaveCount(0);
    await expect(main(page).getByRole('combobox', { name: 'Workspace' })).toBeEnabled();
    await choose(main(page), 'Workspace', 'Alpha Rollout');
    await expect(main(page).getByRole('table', { name: 'Rules and their current values' })).toBeVisible();
    await page.getByRole('tab', { name: 'Templates' }).click();
    await expect(main(page).getByRole('combobox', { name: 'Workspace' })).toBeVisible();
  });

  test('Templates always chooses a workspace, even for a company', async ({ page, context }) => {
    await as(context);
    await page.goto('/setup/templates');
    await expect(main(page).getByRole('combobox', { name: 'Workspace' })).toBeVisible();
  });

  test('nothing to set up, a failed read and a signed-out session each have their own words', async ({ page, context }) => {
    await as(context, { psl_mock_setup: 'empty' });
    await page.goto('/setup/rules');
    await expect(main(page).getByText('Nothing to set up here yet.')).toBeVisible();
    await context.clearCookies();
    await as(context);
    await page.route(`**/api/v1/setup/${ALPHA}/rules`, (route) => route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ code: 'server_error', message: 'Something broke.' }) }));
    await page.goto('/setup/rules');
    await expect(main(page).getByText('We couldn’t load the rules.')).toBeVisible();
    await expect(main(page).getByRole('button', { name: 'Try again' })).toBeVisible();
    await expect(main(page).getByText('You don’t have access to this setup')).toHaveCount(0);
    await context.clearCookies();
    await as(context, { psl_mock_session: 'out' });
    await page.goto('/setup/rules');
    await expect(main(page).getByText('You’re signed out.')).toBeVisible();
  });

  test('versions: one button per returned action; a review asks first, posts the state, and says the result from the re-read', async ({ page, context }) => {
    await as(context);
    const log = track(page);
    await page.goto('/setup/rules');
    const table = main(page).getByRole('table', { name: 'Rules and their current values' });
    const first = table.locator('tbody tr').first();
    await first.getByRole('button', { name: 'Versions' }).click();
    const list = main(page).locator('.setup-versionlist');
    await expect(list.locator('li')).toHaveCount(2);
    await expect(list.locator('li').nth(0)).toContainText('Draft');
    await expect(list.locator('li').nth(0).getByRole('button')).toHaveText(['Mark reviewed']);
    await expect(list.locator('li').nth(1)).toContainText('In force');
    await expect(list.locator('li').nth(1).getByRole('button')).toHaveText(['Withdraw']);
    expect(log.some((l) => l.path.endsWith('/policy-configurations') && l.query.includes('component=D05.decision_action_matrix'))).toBe(true);
    // a rule with no versions has no button
    await table.locator('tbody tr', { hasText: 'Who holds each role' }).getByRole('button', { name: 'Versions' }).click();
    await expect(main(page).getByText('No versions to show.')).toBeVisible();
    // press: the confirmation names the version and the change; Cancel sends nothing
    await list.getByRole('button', { name: 'Mark reviewed' }).click();
    const dialog = page.getByRole('alertdialog');
    await expect(dialog).toContainText('Who may decide each action, version 3: mark it as reviewed.');
    await dialog.getByRole('button', { name: 'Cancel' }).click();
    expect(log.filter((l) => l.method === 'POST')).toEqual([]);
    await list.getByRole('button', { name: 'Mark reviewed' }).click();
    await page.getByRole('alertdialog').getByRole('button', { name: 'Mark reviewed' }).click();
    await expect(main(page).getByText('Version 3 of Who may decide each action is now reviewed.')).toBeVisible();
    const posts = log.filter((l) => l.method === 'POST');
    expect(posts).toHaveLength(1);
    expect(posts[0].path).toBe(`/api/v1/setup/${ALPHA}/policy-configurations/501/review`);
    expect(JSON.parse(posts[0].body)).toEqual({ case_revision: 11, state_id: 11, transition: 'validated' });
    await expect(list.locator('li').nth(0).getByRole('button')).toHaveText(['Put in force']);
  });

  for (const [scenario, text, hidden] of [
    ['w409', 'This changed since you opened it.', undefined],
    ['w403', 'You can’t do this.', 'A separate reviewer must do this.'],
    ['w422', 'Check the delegation fields.', undefined],
  ] as const) {
    test(`a review answered ${scenario} says so and leaves the version as it was`, async ({ page, context }) => {
      await as(context, { psl_mock_scenario: scenario });
      await page.goto('/setup/rules');
      const table = main(page).getByRole('table', { name: 'Rules and their current values' });
      await table.locator('tbody tr').first().getByRole('button', { name: 'Versions' }).click();
      const list = main(page).locator('.setup-versionlist');
      await list.getByRole('button', { name: 'Mark reviewed' }).click();
      await page.getByRole('alertdialog').getByRole('button', { name: 'Mark reviewed' }).click();
      await expect(main(page).getByText(text, { exact: true })).toBeVisible();
      if (hidden) await expect(main(page).getByText(hidden)).toHaveCount(0);
      await expect(list.locator('li').nth(0)).toContainText('Draft');
    });
  }
});

test.describe('phone 390', () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test('Rules read as cards with their status and no side scroll', async ({ page, context }) => {
    await as(context);
    await page.goto('/setup/rules');
    const cards = main(page).locator('.setup-phone .setup-card');
    await expect(cards).toHaveCount(10);
    await expect(cards.nth(2)).toContainText('Not set');
    await expect(main(page).getByRole('heading', { name: 'Rules · 2 not set' })).toBeVisible();
    expect(await noSideScroll(page)).toBe(true);
    await clean(page);
  });
});
