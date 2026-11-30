import AxeBuilder from '@axe-core/playwright';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';

import { choose } from './controls';

// F-74: Setup templates on the live shapes (mock/setup-live.mjs): the catalogue and replacing a version with its proof, at 1440 and 390.
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
const ALPHA = '00000000-0000-4000-8000-000000007301';
const GAMMA = '00000000-0000-4000-8000-000000007303';
const DOCX = { name: 'minutes.docx', mimeType: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', buffer: Buffer.from('new template') };
const PDF = { name: 'decision.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4 signed decision') };

test.beforeEach(async ({ request }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
});

async function as(context: BrowserContext, cookies: Record<string, string> = {}) {
  const url = test.info().project.use.baseURL!;
  await context.addCookies(Object.entries({ psl_mock_persona: 'admin', ...cookies }).map(([name, value]) => ({ name, value, url })));
}
const track = (page: Page) => {
  const log: { method: string; path: string; query: string }[] = [];
  page.on('request', (r) => {
    const url = new URL(r.url());
    if (url.pathname.startsWith('/api/')) log.push({ method: r.method(), path: url.pathname, query: url.search });
  });
  return log;
};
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
    const scope = (page: Page) => main(page).locator(phone ? '.setup-phone' : '.setup-desktop');
    const rowOf = (page: Page, name: string) => (phone ? scope(page).locator('.setup-card', { hasText: name }) : scope(page).locator('table tbody tr:not(.cmp-expanded)', { hasText: name }));

    test('the catalogue: name, version, kind, who and when, the test tag and banner, a download only where there is one; page two uses the first cursor', async ({ page, context }) => {
      await as(context);
      const log = track(page);
      await page.goto('/setup/templates');
      const minutes = rowOf(page, 'Minutes of meeting');
      await expect(minutes).toContainText('Version 2 · Minutes');
      await expect(minutes).toContainText('Updated by Ada Okafor, 20 Nov');
      await expect(minutes.getByRole('link', { name: 'Download Minutes of meeting' })).toHaveAttribute('href', /download$/);
      await expect(minutes.getByText('TEST TEMPLATE')).toHaveCount(0);
      const report = rowOf(page, 'Weekly status report');
      await expect(report).toContainText('Version 1 · Status report');
      await expect(report).toContainText('Updated by Tunde Bello, 18 Nov');
      await expect(report.getByText('TEST TEMPLATE')).toBeVisible();
      await expect(report.getByRole('link', { name: /Download/ })).toHaveCount(0);
      await expect(scope(page).getByText(/Some documents use a test template/)).toBeVisible();
      await expect(main(page).getByText(/^USED BY LINE$|versions$/)).toHaveCount(0);
      const reads = log.filter((l) => l.method === 'GET' && l.path.endsWith('/templates'));
      expect(reads.map((l) => l.query)).toEqual(['', '?templates=t2']);
      expect(await noSideScroll(page)).toBe(true);
      await clean(page);
    });

    test('replace: the multipart fields, then the re-read shows the new version', async ({ page, context, request }) => {
      await as(context);
      await page.goto('/setup/templates');
      await expect(rowOf(page, 'Minutes of meeting')).toBeVisible();
      const log = track(page);
      await rowOf(page, 'Minutes of meeting').getByRole('button', { name: 'Upload new version' }).click();
      const section = main(page).locator('section.setup-upload:visible');
      await section.locator('input[type=file]').first().setInputFiles(DOCX);
      await choose(section, 'Proof', 'Upload a new signed decision');
      await section.locator('input[type=file]').nth(1).setInputFiles(PDF);
      await section.getByLabel('Decision reference').fill('MD-2026-11');
      await section.getByLabel('I checked this is the signed decision.').check();
      await section.getByRole('button', { name: 'Upload version' }).click();
      await expect(rowOf(page, 'Minutes of meeting')).toContainText('Version 3 · Minutes');
      const writes = log.filter((l) => l.method === 'POST');
      expect(writes.map((l) => l.path)).toEqual([`/api/v1/cases/${ALPHA}/files`, `/api/v1/setup/${ALPHA}/decision-proofs`, `/api/v1/projects/${ALPHA}/templates/replacements`]);
      // the mock read the multipart fields (the browser cannot read a streamed multipart body back)
      const [sent, ...others] = (await (await request.get(`${MOCK}/__mock/setup-live-replacements`)).json()) as Record<string, string>[];
      expect(others).toEqual([]);
      expect(sent).toMatchObject({ previous: '301', proof: '41', revision: '12', file: 'minutes.docx' });
      expect(sent.request_key).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/);
    });

    test('a 409 on the replacement shows the message and re-reads, keeping the original', async ({ page, context }) => {
      await as(context, { psl_mock_scenario: 'w409' });
      await page.goto('/setup/templates');
      const log = track(page);
      await rowOf(page, 'Minutes of meeting').getByRole('button', { name: 'Upload new version' }).click();
      const section = main(page).locator('section.setup-upload:visible');
      await section.locator('input[type=file]').first().setInputFiles(DOCX);
      await choose(section, 'Proof', 'Recorded decision 41');
      await section.getByRole('button', { name: 'Upload version' }).click();
      await expect(section.getByText('The workspace changed. Reload and try again.')).toBeVisible();
      await expect.poll(() => log.filter((l) => l.method === 'GET' && l.path.endsWith('/templates')).length).toBeGreaterThan(0);
      await expect(rowOf(page, 'Minutes of meeting')).toContainText('Version 2 · Minutes');
    });
  });
}

test.describe('no permission', () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test('Upload new version is disabled with its reason and sends nothing', async ({ page, context }) => {
    await as(context, { psl_mock_setup: 'two' });
    await page.goto(`/setup/templates?workspace=${GAMMA}`);
    const log = track(page);
    const button = main(page).locator('.setup-desktop').getByRole('button', { name: 'Upload new version' }).first();
    await expect(button).toBeDisabled();
    await expect(main(page).getByText('You don’t have permission to change templates.').first()).toBeVisible();
    await button.click({ force: true });
    expect(log.filter((l) => l.method === 'POST')).toEqual([]);
    await expect(main(page).locator('section.setup-upload')).toHaveCount(0);
  });
});
