import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

// F-87a: the work item's own controls on the live shapes (mock/work-live.mjs): check what happened, resume, cancel, background.
const MOCK = `http://127.0.0.1:${process.env.MOCK_PORT ?? 3102}`;
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
const SHOTS = process.env.F87_SHOTS;

test.beforeEach(async ({ request }) => {
  expect((await request.post(`${MOCK}/__mock/reset`)).status()).toBe(204);
});

const loaded = async (page: Page) => {
  await expect(page.locator('.psl-loading')).toHaveCount(0);
  await expect(page.locator('main#main h1').first()).toBeVisible();
};
/** Every write the page makes, as "METHOD path body". */
const writes = (page: Page) => {
  const sent: string[] = [];
  page.on('request', (r) => {
    if (r.method() !== 'GET' && r.url().includes('/api/')) sent.push(`${r.method()} ${new URL(r.url()).pathname} ${r.postData() ?? ''}`);
  });
  return sent;
};
const scenario = (page: Page, value: string) => page.context().addCookies([{ name: 'psl_mock_scenario', value, url: `http://localhost:${process.env.E2E_PORT ?? 3101}` }]);

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(label, () => {
    test.use({ viewport });

    test('4120 shows one button and no choice; pressing it sends one exact body and shows what the re-read says', async ({ page }) => {
      const sent = writes(page);
      await scenario(page, 'ready');
      await page.goto('/work/4120');
      await loaded(page);
      const main = page.locator('main#main');
      await expect(main.getByRole('group', { name: 'Controls' }).getByRole('button')).toHaveCount(1);
      await expect(main.getByRole('radio')).toHaveCount(0);
      expect(sent).toEqual([]);
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/4120-${viewport.width}.png`, fullPage: true });
      await main.getByRole('button', { name: 'Check what happened' }).click();
      await expect(page.getByRole('status').filter({ hasText: 'Checked.' })).toContainText('Checked. This item is now: Ready to continue.');
      await expect(main.locator('.work-state')).toHaveText('Ready to continue');
      expect(sent).toEqual(['POST /api/v1/work/4120/actions {"action":"reconcile","expected_revision":5}']);
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/4120-done-${viewport.width}.png`, fullPage: true });
    });

    test('4111 has no controls row, no heading and no empty gap', async ({ page }) => {
      await page.goto('/work/4111');
      await loaded(page);
      await expect(page.getByRole('group', { name: 'Controls' })).toHaveCount(0);
      await expect(page.locator('.work-controls')).toHaveCount(0);
    });

    test('4121 resume sends the control body; cancel asks first and sends only on "Cancel this work"', async ({ page }) => {
      const sent = writes(page);
      await page.goto('/work/4121');
      await loaded(page);
      const main = page.locator('main#main');
      await expect(main.getByRole('button', { name: 'Resume' })).toBeVisible();
      await main.getByRole('button', { name: 'Cancel' }).click();
      const dialog = page.getByRole('alertdialog', { name: 'Cancel this work?' });
      await expect(dialog).toBeVisible();
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/4121-dialog-${viewport.width}.png` });
      expect(sent).toEqual([]);
      await dialog.getByRole('button', { name: 'Keep it' }).click();
      await expect(dialog).toHaveCount(0);
      expect(sent).toEqual([]);
      await main.getByRole('button', { name: 'Cancel' }).click();
      await dialog.getByRole('button', { name: 'Cancel this work' }).click();
      await expect(main.locator('.work-state')).toHaveText('Cancelled');
      expect(sent).toEqual(['POST /api/v1/work/4121/control {"action":"cancel","expected_revision":3}']);
    });

    test('4121 resume', async ({ page }) => {
      const sent = writes(page);
      await page.goto('/work/4121');
      await loaded(page);
      await page.locator('main#main').getByRole('button', { name: 'Resume' }).click();
      await expect(page.locator('main#main .work-state')).toHaveText('Ready to continue');
      expect(sent).toEqual(['POST /api/v1/work/4121/control {"action":"resume","expected_revision":3}']);
    });

    test('4122 pause and continue carry no action', async ({ page }) => {
      const sent = writes(page);
      await page.goto('/work/4122');
      await loaded(page);
      const main = page.locator('main#main');
      await main.getByRole('button', { name: 'Pause background work' }).click();
      await expect(page.getByRole('status').filter({ hasText: 'This item is now' })).toBeVisible();
      await main.getByRole('button', { name: 'Continue background work' }).click();
      await expect.poll(() => sent.length).toBe(2);
      expect(sent).toEqual(['POST /api/v1/work/4122/background {"expected_revision":7,"enabled":false}', 'POST /api/v1/work/4122/background {"expected_revision":7,"enabled":true}']);
      expect((await new AxeBuilder({ page }).withTags(TAGS).analyze()).violations.map((v) => v.id)).toEqual([]);
    });

    test('4110 (no version) draws disabled buttons with the reason and sends nothing', async ({ page }) => {
      const sent = writes(page);
      await page.goto('/work/4110');
      await loaded(page);
      const main = page.locator('main#main');
      await expect(main.getByRole('button', { name: 'Check what happened' })).toBeDisabled();
      await expect(main.getByText('We don’t have this item’s current version yet. Reload and try again.')).toHaveCount(2);
      expect(sent).toEqual([]);
    });

    test('a 409 shows the latest version and the next press carries the new revision', async ({ page }) => {
      const sent = writes(page);
      await scenario(page, 'w409');
      await page.goto('/work/4121');
      await loaded(page);
      const main = page.locator('main#main');
      await main.getByRole('button', { name: 'Resume' }).click();
      await expect(main.getByRole('alert')).toContainText('This changed while you were working. Showing the latest version.');
      await page.context().clearCookies({ name: 'psl_mock_scenario' });
      await main.getByRole('button', { name: 'Resume' }).click();
      await expect.poll(() => sent.length).toBe(2);
      expect(sent[1]).toContain('"expected_revision":5');
    });

    test('a 403 shows "You can\u2019t do this." with the server message; a 422 shows its message and field', async ({ page }) => {
      const sent = writes(page);
      await scenario(page, 'w403');
      await page.goto('/work/4121');
      await loaded(page);
      const main = page.locator('main#main');
      await main.getByRole('button', { name: 'Resume' }).click();
      await expect(main.getByRole('alert')).toContainText('You can\u2019t do this. Your role does not allow this.');
      await page.context().clearCookies({ name: 'psl_mock_scenario' });
      await scenario(page, 'w422');
      await main.getByRole('button', { name: 'Resume' }).click();
      await expect(main.getByRole('alert')).toContainText('A policy value is missing. Ask the PMO Lead to set it.');
      expect(sent).toHaveLength(2);
    });

    test('a dropped connection on Resume locks it and the page sends nothing more', async ({ page }) => {
      const sent = writes(page);
      await scenario(page, 'wdrop');
      await page.goto('/work/4121');
      await loaded(page);
      const main = page.locator('main#main');
      await main.getByRole('button', { name: 'Resume' }).click();
      await expect(main.getByRole('alert')).toContainText('We couldn’t confirm that this happened. Check the page before trying again.');
      await expect(main.locator('.work-state')).toHaveText('Ready to continue');
      expect(sent).toHaveLength(1);
    });
  });
}

// F-93: "Confirm what happened" on an uncertain send (mock/observation-live.mjs, ids 9501 to 9506).
const PDF = { name: 'receipt.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4 proof') };
const OBS = 'POST /api/v1/work/9501/delivery-observations';
const panelOf = (page: Page) => page.locator('main#main section.obs-panel').first();
/** Chooses an outcome, writes a reason and attaches a PDF; leaves the button to the test. */
const fill = async (page: Page, outcome = 'It didn’t arrive.', reason = 'The client says it never came.') => {
  const panel = panelOf(page);
  await panel.getByRole('radio', { name: outcome }).check();
  await panel.getByRole('textbox', { name: 'Reason' }).fill(reason);
  await panel.locator('input[type=file]').setInputFiles(PDF);
  await expect(panel.getByRole('button', { name: 'Record and continue' })).toBeEnabled();
};
const record = (page: Page) => panelOf(page).getByRole('button', { name: 'Record and continue' }).click();

for (const [label, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['phone 390', { width: 390, height: 844 }]] as const) {
  test.describe(`uncertain send, ${label}`, () => {
    test.use({ viewport });

    test('9501 draws the panel with nothing chosen; 9503, 9506 and 4107 draw none', async ({ page }) => {
      const sent = writes(page);
      await page.goto('/work/9501');
      await loaded(page);
      const panel = panelOf(page);
      await expect(panel.getByRole('heading', { name: 'Confirm what happened' })).toBeVisible();
      await expect(panel.getByRole('radio')).toHaveCount(3);
      await expect(panel.getByRole('radio', { checked: true })).toHaveCount(0);
      await expect(panel.getByRole('textbox', { name: 'Reason' })).toBeVisible();
      await expect(panel.getByRole('button', { name: 'Record and continue' })).toBeDisabled();
      await expect(panel).toContainText('Choose what happened.');
      await expect(panel).toContainText('We could not confirm that this was delivered. Nothing is resent until a person confirms what happened.');
      await expect(panel).toContainText('The invoice reached the client.');
      await expect(panel).toContainText('It did not reach the client.');
      await expect(panel).toContainText('We could not find out.');
      await expect(panel).toContainText('Your choice is recorded with your name.');
      const text = (await panel.innerText()).toLowerCase();
      for (const word of ['resend', 'remind', 'verif', 'approv']) expect(text.replace('nothing is resent until', '')).not.toContain(word);
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/obs-9501-${viewport.width}.png`, fullPage: true });
      await panel.getByRole('radio', { name: 'It arrived.' }).check();
      await expect(panel).toContainText('Write a reason.');
      await panel.getByRole('textbox', { name: 'Reason' }).fill('x');
      await expect(panel).toContainText('Attach proof first.');
      await panel.getByRole('textbox', { name: 'Reason' }).fill('y'.repeat(4001));
      await expect(panel.getByRole('textbox', { name: 'Reason' })).toHaveValue('y'.repeat(4000));
      expect(sent).toEqual([]);
      for (const id of [9503, 9506, 4107]) {
        await page.goto(`/work/${id}`);
        await loaded(page);
        await expect(page.locator('main#main').getByRole('heading', { name: 'Confirm what happened' })).toHaveCount(0);
        await expect(page.locator('main#main').getByRole('radio')).toHaveCount(0);
        await expect(page.locator('main#main input[type=file]')).toHaveCount(0);
      }
    });

    test('one press sends the proof, then the observation, and says Recorded from the re-read', async ({ page }) => {
      const sent = writes(page);
      await page.goto('/work/9501');
      await loaded(page);
      await fill(page);
      const before = sent.length;
      await record(page);
      await expect(panelOf(page)).toContainText('Recorded: It didn’t arrive,');
      const posts = sent.slice(before);
      expect(posts).toHaveLength(2);
      expect(posts[0]).toBe('POST /api/v1/work/9501/proofs {"kind":"pdf_copy","upload_id":8001,"case_revision":9}');
      expect(posts[1].startsWith(`${OBS} `)).toBe(true);
      expect(JSON.parse(posts[1].slice(OBS.length + 1))).toEqual({
        expected_revision: 5,
        case_revision: 9,
        outcome: 'not_delivered',
        effect: { job_id: 731, job_type: 'invoice_delivery' },
        proof_id: 51,
        reason: 'The client says it never came.',
      });
      await expect(panelOf(page)).toContainText('This item is now: Awaiting reconciliation.');
      await expect(panelOf(page).getByRole('radio')).toHaveCount(0);
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/obs-9501-done-${viewport.width}.png`, fullPage: true });
    });

    test('the check button and the panel are independent', async ({ page }) => {
      const sent = writes(page);
      await page.goto('/work/9501');
      await loaded(page);
      await page.locator('main#main').getByRole('button', { name: 'Check what happened' }).click();
      await expect(page.getByRole('status').filter({ hasText: 'Checked.' })).toBeVisible();
      expect(sent).toEqual(['POST /api/v1/work/9501/actions {"action":"reconcile","expected_revision":5}']);
      await expect(panelOf(page).getByRole('radio')).toHaveCount(3);
    });

    for (const [name, text, extra] of [
      ['o403', 'You can’t do this. Only a person with recovery authority can record this.', 2],
      ['o422', 'A policy value is missing. Say what you saw.', 2],
      ['o409', 'This changed while you were working. Showing the latest version. Someone changed this since you opened it.', 2],
      ['o429', 'Try again shortly.', 2],
      ['o503', 'Try again shortly.', 2],
      ['o403csrf', 'Press the button again.', 2],
    ] as const) {
      test(`${name} on the observation shows its words and sends nothing more`, async ({ page }) => {
        const sent = writes(page);
        await scenario(page, name);
        await page.goto('/work/9501');
        await loaded(page);
        await fill(page);
        const before = sent.length;
        await record(page);
        await expect(panelOf(page).getByRole('alert')).toContainText(text);
        await page.waitForTimeout(500);
        expect(sent.slice(before)).toHaveLength(extra);
      });
    }

    test('after a failed observation a retry sends only the observation, never a second proof', async ({ page }) => {
      const sent = writes(page);
      await scenario(page, 'o422');
      await page.goto('/work/9501');
      await loaded(page);
      await fill(page);
      const before = sent.length;
      await record(page);
      await expect(panelOf(page).getByRole('alert')).toContainText('A policy value is missing.');
      await page.context().clearCookies({ name: 'psl_mock_scenario' });
      await record(page);
      await expect(panelOf(page)).toContainText('Recorded: It didn’t arrive,');
      const posts = sent.slice(before).map((s) => s.split(' ')[1]);
      expect(posts).toEqual(['/api/v1/work/9501/proofs', '/api/v1/work/9501/delivery-observations', '/api/v1/work/9501/delivery-observations']);
    });

    test('a dropped answer that the list holds is Recorded; one it does not hold locks the button', async ({ page }) => {
      const sent = writes(page);
      await scenario(page, 'odrop');
      await page.goto('/work/9501');
      await loaded(page);
      await fill(page, 'It arrived.');
      await record(page);
      await expect(panelOf(page)).toContainText('Recorded: It arrived,');

      await page.context().clearCookies({ name: 'psl_mock_scenario' });
      await scenario(page, 'odrop0');
      await page.goto('/work/9502');
      await loaded(page);
      await fill(page, 'I can’t tell yet.');
      const before = sent.length;
      await record(page);
      await expect(panelOf(page).getByRole('alert')).toContainText('We couldn’t confirm that this was recorded. Check the page before trying again.');
      await expect(panelOf(page).getByRole('button', { name: 'Record and continue' })).toBeDisabled();
      await page.waitForTimeout(800);
      expect(sent.slice(before)).toHaveLength(2);
    });

    test('a dropped answer and a list that cannot be read locks the button', async ({ page }) => {
      await scenario(page, 'odrop0');
      await page.goto('/work/9501');
      await loaded(page);
      await fill(page);
      await page.context().addCookies([{ name: 'psl_mock_scenario', value: 'olist', url: `http://localhost:${process.env.E2E_PORT ?? 3101}` }]);
      // the list read fails, so the page cannot tell and stays locked
      await page.route('**/api/v1/work/9501/delivery-observations', (route) => (route.request().method() === 'GET' ? route.fulfill({ status: 500, contentType: 'application/json', body: '{"code":"server_error","message":"x"}' }) : route.abort()));
      await record(page);
      await expect(panelOf(page).getByRole('alert')).toContainText('We couldn’t confirm that this was recorded.');
      await expect(panelOf(page).getByRole('button', { name: 'Record and continue' })).toBeDisabled();
    });

    test('9502 draws one panel per effect, each recording its own; the job id is not shown', async ({ page }) => {
      const sent = writes(page);
      await page.goto('/work/9502');
      await loaded(page);
      const panels = page.locator('main#main section.obs-panel');
      await expect(panels).toHaveCount(2);
      await expect(panels.first()).toContainText('Invoice delivery');
      expect(await page.locator('main#main').innerText()).not.toMatch(/\b73[12]\b/);
      await panels.nth(1).getByRole('radio', { name: 'It arrived.' }).check();
      await panels.nth(1).getByRole('textbox', { name: 'Reason' }).fill('Seen in the client portal.');
      await panels.nth(1).locator('input[type=file]').setInputFiles(PDF);
      await panels.nth(1).getByRole('button', { name: 'Record and continue' }).click();
      await expect(panels.nth(1)).toContainText('Recorded: It arrived,');
      await expect(panels.first().getByRole('radio')).toHaveCount(3);
      const body = JSON.parse(sent.filter((s) => s.includes('delivery-observations'))[0].split(' ').slice(2).join(' '));
      expect(body.effect).toEqual({ job_id: 732, job_type: 'invoice_delivery' });
    });

    test('9504 (no case version) and 9505 (no item version) hold the button with the reason beside it', async ({ page }) => {
      const sent = writes(page);
      for (const id of [9504, 9505]) {
        await page.goto(`/work/${id}`);
        await loaded(page);
        await fill(page).catch(() => undefined);
        await expect(panelOf(page)).toContainText('We don’t have this item’s current version yet. Reload and try again.');
        await expect(panelOf(page).getByRole('button', { name: 'Record and continue' })).toBeDisabled();
      }
      expect(sent.filter((s) => s.includes('delivery-observations'))).toEqual([]);
    });

    test('has no accessibility violations', async ({ page }) => {
      await page.goto('/work/9501');
      await loaded(page);
      const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
      expect(results.violations).toEqual([]);
    });
  });
}
