// @vitest-environment jsdom
// Setup, costing rule (7 Dec 2026, SETUP-costing-f): daily rates, margins and contingency saved as a new draft on change, the
// server's sample check, the PMO Lead's and Finance's confirmations and Use for PSL, with the network stubbed by answers in the
// live shape (contract 1.70.0).
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import type { CostingRuleRead } from '@/features/setup/costing/api';
import { CostingRulePageView } from '@/features/setup/costing/CostingRuleView';
import { cardFrom, draftFrom, fractionToPercent, naira, percentToFraction, roleKey, ruleStatus, sameCard } from '@/features/setup/costing/model';
import { SetupLayoutFrame } from '@/features/setup/SetupFrame';
import { SetupScopeProvider } from '@/features/setup/SetupScope';
import { AppShell } from '@/shell/AppShell';

import { bellFeed, isBellFeed, isRoleDashboard, roleDashboard } from './bell-feed';

vi.mock('next/navigation', () => ({
  usePathname: () => '/setup/costing-rule',
  useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => new URLSearchParams(''),
}));

const me = JSON.parse(readFileSync(join(__dirname, '../mock/fixtures/me.admin.json'), 'utf8'));
const CASE = '11111111-1111-4111-8111-111111111111';
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const problem = (status: number, code: string, message: string) => json(status, { code, message });

const scopes = { organisations: ['PSL Nigeria'], organisation_homes: [{ organisation: 'PSL Nigeria', case_id: CASE }], workspaces: [{ case_id: CASE, organisation: 'PSL Nigeria', name: 'PSL organisation', revision: 4, can_configure: true, rules_url: '', policy_scopes_url: '' }],
  organisation_policies: [], organisation_policies_limited: false, next_page: null };
const card = {
  roles: [{ key: 'pm_ba', name: 'PM/BA', daily_rate: '60000' }, { key: 'developer', name: 'Developer', daily_rate: '100000' }, { key: 'qa', name: 'QA Tester', daily_rate: '50000' }],
  margins: { standard: '0.2', baseline: '0.15', floor: '0.1' }, currency: 'NGN', contingency: { rate: '0.1', base: 'resource_cost' as const },
};
const confirmation = (more: Partial<CostingRuleRead['confirmations'][number]> = {}) => ({
  key: 'finance' as const, role: 'Finance', status: 'waiting' as const, by: null, at: null,
  people: ['Temisan Agbeyegbe'], yours: false, can: false, reason: 'Only Finance approves the costing rule.', ...more,
});
const read: CostingRuleRead = {
  revision: 4, organisation: 'PSL Nigeria', is_home: true, home_case_id: CASE, card,
  rule: { id: 7, version: 1, state: 'draft', saved_by: 'Ada Admin', saved_at: '2026-12-06T15:40:00Z', saved_by_you: false }, in_use: null,
  confirmations: [confirmation()],
  sample: {
    lines: [{ key: 'developer', name: 'Developer', days: '10', daily_rate: '100000', cost: '1000000.00' }, { key: 'qa', name: 'QA Tester', days: '5', daily_rate: '50000', cost: '250000.00' }],
    team_cost: '1250000.00', contingency_rate: '0.1', contingency: '125000.00', total_cost: '1375000.00',
    prices: [{ key: 'standard', margin: '0.2', value: '1650000.00' }, { key: 'baseline', margin: '0.15', value: '1581250.00' }, { key: 'floor', margin: '0.1', value: '1512500.00' }],
  },
  can: { edit: true, use: false }, edit_reason: null, use_reason: 'Waiting for Finance to approve.', can_upload_workbook: false, workbook: null,
  default_contingency: { rate: '0.1', base: 'resource_cost' },
  history: [{ at: '2026-12-06T16:05:00Z', by: 'Temisan Agbeyegbe', text: 'Version 1 approved by Finance' }, { at: '2026-12-06T15:40:00Z', by: 'Ada Admin', text: 'Version 1 saved' }],
};
// 7 Dec 2026: Finance and the PMO Lead change the values; a member who only reads sees them read-only with the reason.
const checkRow = (key: string, name: string, now: string | null, workbook: string | null) => ({ key, name, monthly_rate: workbook ? String(Number(workbook) * 20) : null, now_rate: now, daily_rate: workbook, changed: now !== workbook });
const check = {
  filename: 'PSL Costing Workbook Dec 2026.xlsx', period: 'December 2026', working_days: 20, now_working_days: 20,
  roles: [checkRow('pm_ba', 'PM/BA', '60000', '60000'), checkRow('developer', 'Developer', '100000', '105000'), checkRow('qa', 'QA Tester', '50000', '50000')],
  rates_changed: 1,
  margins: [{ key: 'standard', now: '0.2', workbook: '0.2' }, { key: 'baseline', now: '0.15', workbook: '0.15' }, { key: 'floor', now: '0.1', workbook: '0.1' }, { key: 'contingency', now: '0.1', workbook: '0.1' }],
  assumptions_same: true,
};
// the page after "Use these rates": the file in use, the card it brought and which rate changed
const afterUse: CostingRuleRead = {
  ...read, revision: 5, card: { ...card, roles: [card.roles[0], { ...card.roles[1], daily_rate: '105000' }, card.roles[2]] },
  rule: { id: 9, version: 2, state: 'in_use', saved_by: 'Temisan Agbeyegbe', saved_at: '2026-12-07T14:20:00Z', saved_by_you: true }, in_use: { id: 9, version: 2 },
  confirmations: [], can: { edit: true, use: false }, use_reason: 'This version is in use for PSL.', can_upload_workbook: true,
  workbook: { filename: 'PSL Costing Workbook Dec 2026.xlsx', download_url: `/api/v1/setup/${CASE}/costing-workbook`, period: 'December 2026', working_days: 20, monthly_rates: [], uploaded_at: '2026-12-07T13:20:00Z', uploaded_by: 'Temisan Agbeyegbe',
    changes: { rates: [{ key: 'developer', previous_rate: '100000' }], assumptions_same: true } },
};
const asFinance: CostingRuleRead = { ...read, confirmations: [confirmation({ yours: true, can: true, reason: null })], can: { edit: true, use: true }, use_reason: null };
const asMember: CostingRuleRead = { ...read, can: { edit: false, use: false }, edit_reason: 'Only the PMO Lead or Finance changes the costing rule.' };

type Sent = { method: string; path: string; body: unknown };
let sent: Sent[];
let fields: [string, string][];
let current: CostingRuleRead;
let answer: () => Response;
let checkAnswer: () => Response;
let uploadAnswer: () => Response;

beforeEach(() => {
  setCsrfToken('token');
  sent = [];
  fields = [];
  const append = FormData.prototype.append as (this: FormData, name: string, value: string | Blob) => void;
  vi.spyOn(FormData.prototype, 'append').mockImplementation(function (this: FormData, name: string, value: string | Blob) {
    fields.push([name, value instanceof File ? value.name : String(value)]);
    return append.call(this, name, value);
  } as typeof FormData.prototype.append);
  current = read;
  answer = () => json(201, { id: 9, revision: 5 });
  checkAnswer = () => json(200, check);
  uploadAnswer = () => json(201, { id: 9, revision: 5, projects_waiting: 0 });
  vi.stubGlobal('fetch', vi.fn(async (request: Request) => {
    if (isBellFeed(request)) return bellFeed();
    if (isRoleDashboard(request)) return roleDashboard();
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    // the multipart bytes are not read here (jsdom cannot); the fields are seen as the page appends them
    if (url.pathname === `/api/v1/setup/${CASE}/costing-workbook/check`) {
      sent.push({ method: 'POST', path: url.pathname, body: Object.fromEntries(fields) });
      return checkAnswer();
    }
    if (url.pathname === `/api/v1/setup/${CASE}/costing-workbook`) {
      sent.push({ method: 'POST', path: url.pathname, body: Object.fromEntries(fields) });
      return uploadAnswer();
    }
    const text = request.method === 'POST' ? await request.text() : '';
    sent.push({ method: request.method, path: url.pathname, body: text ? JSON.parse(text) : undefined });
    if (url.pathname === '/api/v1/setup/scopes') return json(200, scopes);
    if (url.pathname === `/api/v1/setup/${CASE}/costing-rule`) return request.method === 'POST' ? answer() : json(200, current);
    return problem(404, 'not_found', 'Not found.');
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const open = () => render(<AppShell><SetupScopeProvider><SetupLayoutFrame><CostingRulePageView /></SetupLayoutFrame></SetupScopeProvider></AppShell>);
const posts = () => sent.filter((c) => c.method === 'POST').map((c) => c.body);

describe('the costing rule page', () => {
  it('draws inside the Setup frame with its own tab selected and no title or crumb of its own', async () => {
    open();
    await screen.findByLabelText('Daily rate for Developer');
    expect(screen.getByText('SETUP')).toBeTruthy();
    const tab = screen.getByRole('tab', { name: 'Costing rule' });
    expect(tab.getAttribute('aria-selected')).toBe('true');
    expect(tab.getAttribute('href')).toBe('/setup/costing-rule');
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1);
    expect(screen.queryByText(/COSTING RULE · FOR ALL OF PSL/)).toBeNull();
  });

  it('shows the daily rates, margins, the server’s sample check and that Finance approves', async () => {
    open();
    expect(((await screen.findByLabelText('Daily rate for Developer')) as HTMLInputElement).value).toBe('100,000');
    expect((screen.getByLabelText('Baseline margin') as HTMLInputElement).value).toBe('15');
    expect((screen.getByLabelText('Contingency percent') as HTMLInputElement).value).toBe('10');
    expect(screen.getByText('Lowest the PM may offer alone')).toBeTruthy();
    expect(screen.getByText('Developer · 10 days × ₦100,000')).toBeTruthy();
    expect(screen.getByText('₦1,375,000')).toBeTruthy();
    expect(screen.getByText('₦1,581,250')).toBeTruthy();
    expect(screen.getByText('Contingency · 10% of team cost')).toBeTruthy();
    expect(screen.getByText('FINANCE · APPROVES')).toBeTruthy();
    expect(screen.queryByText(/PMO LEAD/)).toBeNull();                       // no PMO Lead confirmation any more
    expect(screen.getByText('Temisan Agbeyegbe')).toBeTruthy();
    expect(screen.getByText(/waiting for approval/)).toBeTruthy();
    expect(screen.getByText('WAITING FOR FINANCE')).toBeTruthy();
    expect(screen.getByText('DRAFT · NOT IN USE YET')).toBeTruthy();
    // this reader is not Finance: who it waits for and no button
    expect(screen.getByText('Waiting for Finance to approve.')).toBeTruthy();
    expect(screen.getByText(/The version in use keeps applying until then/)).toBeTruthy();
    for (const name of ['Use for PSL', 'Confirm and approve', 'Approve and use']) expect(screen.queryByRole('button', { name })).toBeNull();
    expect(screen.queryByText(/working days/i)).toBeNull();
    expect(screen.getByRole('tab', { name: 'Overview' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'More actions' })).toBeTruthy();
  });

  it('saves a changed rate as a new draft with the exact card, then says so from the re-read', async () => {
    open();
    const rate = await screen.findByLabelText('Daily rate for Developer');
    fireEvent.change(rate, { target: { value: '110000' } });
    fireEvent.blur(rate);
    expect(await screen.findByText('Saved as a new draft. Finance has to approve it again.')).toBeTruthy();
    expect(posts()).toEqual([{ action: 'save', revision: 4, predecessor_id: 7, card: { ...card, roles: [card.roles[0], { ...card.roles[1], daily_rate: '110000' }, card.roles[2]] } }]);
  });

  it('sends nothing when a value is left unchanged, and shows the server’s reason for an empty rate', async () => {
    open();
    const rate = await screen.findByLabelText('Daily rate for QA Tester');
    fireEvent.blur(rate);
    expect(posts()).toHaveLength(0);
    answer = () => problem(422, 'invalid_input', 'QA Tester: enter the daily rate. An unknown rate is never counted as zero.');
    fireEvent.change(rate, { target: { value: '' } });
    fireEvent.blur(rate);
    expect(await screen.findByText('Not saved. QA Tester: enter the daily rate. An unknown rate is never counted as zero.')).toBeTruthy();
    expect(posts()).toEqual([{ action: 'save', revision: 4, predecessor_id: 7, card: { ...card, roles: [card.roles[0], card.roles[1], { ...card.roles[2], daily_rate: '' }] } }]);
  });

  it('adds a role only once it has a name and a rate, with its own key', async () => {
    open();
    fireEvent.click(await screen.findByRole('button', { name: '+ Add a role' }));
    const names = screen.getAllByLabelText('Role name');
    fireEvent.change(names[3], { target: { value: 'Data Engineer' } });
    fireEvent.blur(names[3]);
    expect(await screen.findByText('Enter the new role’s name and daily rate to save it.')).toBeTruthy();
    expect(posts()).toHaveLength(0);
    const rate = screen.getByLabelText('Daily rate for Data Engineer');
    fireEvent.change(rate, { target: { value: '90,000' } });
    fireEvent.blur(rate);
    await screen.findByText('Saved as a new draft. Finance has to approve it again.');
    expect((posts()[0] as { card: typeof card }).card.roles[3]).toEqual({ key: 'data_engineer', name: 'Data Engineer', daily_rate: '90000' });
  });

  it('warns about refused and incomplete project rollouts', async () => {
    current = asFinance;
    answer = () => json(201, { id: 7, revision: 5, rollout_error: 'Review the rollout.', projects: [
      { status: 'refused' }, { status: 'needs_values' }, { status: 'needs_values' },
    ] });
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Approve and use' }));
    await screen.findByText(/Review the rollout.*1 refused.*2 need values/);
    expect(screen.queryByText('PSL now uses this costing rule.')).toBeNull();
  });

  it('removes a role at once', async () => {
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Remove PM/BA' }));
    await screen.findByText('Saved as a new draft. Finance has to approve it again.');
    expect((posts()[0] as { card: typeof card }).card.roles.map((r) => r.key)).toEqual(['developer', 'qa']);
  });

  it('lets Finance change a value (a new draft), then approve and use it in one press with the exact body', async () => {
    current = { ...asFinance, rule: { ...read.rule!, saved_by: 'Temisan Agbeyegbe', saved_by_you: true } };
    open();
    const rate = (await screen.findByLabelText('Daily rate for Developer')) as HTMLInputElement;
    expect(rate.readOnly).toBe(false);
    fireEvent.change(rate, { target: { value: '105000' } });
    fireEvent.blur(rate);
    await screen.findByText('Saved as a new draft. Finance has to approve it again.');
    fireEvent.click(screen.getByRole('button', { name: 'Confirm and approve' }));   // Finance saved it too: no second person, no second press
    expect(await screen.findByText('PSL now uses this costing rule.')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Use for PSL' })).toBeNull();
    expect(posts()).toEqual([
      { action: 'save', revision: 4, predecessor_id: 7, card: { ...card, roles: [card.roles[0], { ...card.roles[1], daily_rate: '105000' }, card.roles[2]] } },
      { action: 'use', revision: 4, rule_id: 7 },
    ]);
  });

  it('offers Finance "Approve and use" on a draft someone else saved, and the PMO Lead only the wait', async () => {
    current = asFinance;
    const { unmount } = open();
    expect(await screen.findByRole('button', { name: 'Approve and use' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Confirm and approve' })).toBeNull();
    unmount();
    current = { ...read, rule: { ...read.rule!, saved_by: 'Kosi Alimba', saved_by_you: true } };   // the PMO Lead saved it
    open();
    expect(await screen.findByText('Waiting for Finance to approve.')).toBeTruthy();
    for (const name of ['Use for PSL', 'Confirm and approve', 'Approve and use']) expect(screen.queryByRole('button', { name })).toBeNull();
  });

  it('shows a member the values read-only with the reason and sends nothing', async () => {
    current = asMember;
    open();
    const rate = (await screen.findByLabelText('Daily rate for Developer')) as HTMLInputElement;
    expect(rate.readOnly).toBe(true);
    expect(document.getElementById(rate.getAttribute('aria-describedby')!.split(' ').pop()!)!.textContent).toBe('Only the PMO Lead or Finance changes the costing rule.');
    expect((screen.getByRole('button', { name: '+ Add a role' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(rate, { target: { value: '1' } });
    fireEvent.blur(rate);
    expect(posts()).toHaveLength(0);
  });

  it('keeps Use for PSL for a draft Finance approved without using it', async () => {
    current = { ...asFinance, confirmations: [confirmation({ status: 'confirmed', can: false, yours: true, by: 'Temisan Agbeyegbe', at: '2026-12-07T09:00:00Z', reason: null })] };
    open();
    expect(await screen.findByText(/✓ Approved by Temisan Agbeyegbe/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Use for PSL' }));
    expect(await screen.findByText('PSL now uses this costing rule.')).toBeTruthy();
    expect(posts()).toEqual([{ action: 'use', revision: 4, rule_id: 7 }]);
  });

  it('lists who changed, confirmed and used the rule under History', async () => {
    open();
    fireEvent.click(await screen.findByRole('tab', { name: 'History' }));
    const list = screen.getByRole('list', { name: 'History, newest first' });
    expect(within(list).getAllByRole('listitem').map((li) => li.textContent)).toEqual([expect.stringContaining('Version 1 approved by Finance'), expect.stringContaining('Version 1 saved')]);
  });

  it('offers the first daily rates when there is no rule yet and never invents a value', async () => {
    current = { ...read, card: null, rule: null, confirmations: [], sample: null, use_reason: 'Enter the daily rates first.' };
    open();
    expect(await screen.findByText('The sample check works itself out once the daily rates are entered.')).toBeTruthy();
    expect((screen.getByLabelText('Contingency percent') as HTMLInputElement).value).toBe('10');
    expect((screen.getByLabelText('Standard margin') as HTMLInputElement).value).toBe('');
    expect(screen.queryByText('₦0')).toBeNull();
  });
});

describe('the workbook upload (concept B: check before use)', () => {
  const choose = async (name = 'PSL Costing Workbook Dec 2026.xlsx') => {
    fireEvent.change(screen.getByLabelText('Costing workbook'), { target: { files: [new File(['x'], name)] } });
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 50)); });
  };
  const uploader = { ...read, can_upload_workbook: true };

  it('offers no Upload workbook to someone who may not upload', async () => {
    open();
    await screen.findByLabelText('Daily rate for Developer');
    expect(screen.queryByRole('button', { name: 'Upload workbook' })).toBeNull();
  });

  it('offers Upload workbook to someone who may, and keeps the editing page', async () => {
    current = uploader;
    open();
    expect(await screen.findByRole('button', { name: 'Upload workbook' })).toBeTruthy();
    expect(screen.getByLabelText('Daily rate for Developer')).toBeTruthy();      // the editing page stays
  });

  it('checks the file in a side panel beside the rates in use and sends nothing to use until Use these rates', async () => {
    current = uploader;
    open();
    await screen.findByRole('button', { name: 'Upload workbook' });
    await choose();
    await screen.findByText('Check the workbook');
    const panel = screen.getByRole('dialog', { name: 'Check the workbook' });
    expect(within(panel).getByText('PSL Costing Workbook Dec 2026.xlsx · rates for December 2026')).toBeTruthy();
    expect(within(panel).getByText('1 of 3 daily rates change. Margins, contingency and working days are the same.')).toBeTruthy();
    const row = within(panel).getByRole('row', { name: /Developer/ });
    expect(row.textContent).toBe('Developer100,000105,000');
    expect(row.className).toContain('crule-check__changed');
    expect(within(panel).getByRole('row', { name: /QA Tester/ }).className).not.toContain('crule-check__changed');
    expect(within(panel).getByText('Working days per month')).toBeTruthy();
    expect(within(panel).getByText('These rates go straight into use. No second confirmation. We record you and this exact file.')).toBeTruthy();
    expect(sent.find((c) => c.path.endsWith('/costing-workbook/check'))?.body).toEqual({ file: 'PSL Costing Workbook Dec 2026.xlsx' });
    expect(sent.some((c) => c.path.endsWith('/costing-workbook'))).toBe(false);
    fireEvent.click(within(panel).getByRole('button', { name: 'Cancel' }));
    await vi.waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(sent.some((c) => c.path.endsWith('/costing-workbook'))).toBe(false);
  });

  it('uses the same file with the revision read, then shows the green line and marks the changed rate', async () => {
    current = uploader;
    uploadAnswer = () => {
      current = afterUse;
      return json(201, { id: 9, revision: 5, projects_waiting: 0 });
    };
    open();
    await screen.findByRole('button', { name: 'Upload workbook' });
    await choose();
    await screen.findByText('Check the workbook');
    const panel = screen.getByRole('dialog', { name: 'Check the workbook' });
    fireEvent.click(within(panel).getByRole('button', { name: 'Use these rates' }));
    const line = await screen.findByText(/In use from PSL Costing Workbook Dec 2026\.xlsx/);
    expect(sent.find((c) => c.path.endsWith('/costing-workbook'))?.body).toEqual({ file: 'PSL Costing Workbook Dec 2026.xlsx', revision: '4' });
    expect(line.parentElement!.textContent).toContain('uploaded by Temisan Agbeyegbe');
    expect(screen.getByText('1 rate changed · margins and contingency the same')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Download file' }).getAttribute('href')).toBe(`/api/v1/setup/${CASE}/costing-workbook`);
    expect(screen.getByText('Changed')).toBeTruthy();
    expect(screen.getByText('100,000').tagName).toBe('S');                        // the old rate, struck through
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(screen.getByText('IN USE FOR PSL')).toBeTruthy();
  });

  it('shows no markers when the replaced rates are not recorded', async () => {
    current = { ...afterUse, workbook: { ...afterUse.workbook!, changes: null } };
    open();
    expect(await screen.findByText(/In use from PSL Costing Workbook Dec 2026\.xlsx/)).toBeTruthy();
    expect(screen.queryByText('Changed')).toBeNull();
    expect(screen.queryByText(/rates? changed/)).toBeNull();
    expect(screen.getByRole('link', { name: 'Download file' })).toBeTruthy();
  });

  it('says the rule changed meanwhile and turns Use these rates off', async () => {
    current = uploader;
    uploadAnswer = () => problem(409, 'stale_version', 'The costing setup changed. Refresh it before replacing the workbook.');
    open();
    await screen.findByRole('button', { name: 'Upload workbook' });
    await choose();
    await screen.findByText('Check the workbook');
    const panel = screen.getByRole('dialog', { name: 'Check the workbook' });
    fireEvent.click(within(panel).getByRole('button', { name: 'Use these rates' }));
    expect(await within(panel).findByText(/The costing setup changed\. Refresh it before replacing the workbook\./)).toBeTruthy();
    expect((within(panel).getByRole('button', { name: 'Use these rates' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('refuses a file that is not an Excel workbook before asking the server, and shows the server’s refusal', async () => {
    current = uploader;
    open();
    await screen.findByRole('button', { name: 'Upload workbook' });
    await choose('rates.csv');
    expect(await screen.findByText('Choose PSL’s Excel costing workbook (.xlsx, up to 5 MiB).')).toBeTruthy();
    expect(sent.some((c) => c.path.endsWith('/check'))).toBe(false);
    checkAnswer = () => problem(422, 'invalid_input', 'Choose the official rate period in Project Cost Calculator cell B8.');
    await choose();
    expect(await screen.findByText('Choose the official rate period in Project Cost Calculator cell B8.')).toBeTruthy();
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});

describe('the model', () => {
  it('moves the decimal point exactly', () => {
    expect(fractionToPercent('0.2')).toBe('20');
    expect(fractionToPercent('0.175')).toBe('17.5');
    expect(fractionToPercent('0')).toBe('0');
    expect(percentToFraction('20')).toBe('0.2');
    expect(percentToFraction('17.5%')).toBe('0.175');
    expect(percentToFraction('7')).toBe('0.07');
    expect(percentToFraction('abc')).toBeNull();
    expect(percentToFraction('120')).toBeNull();
  });
  it('makes unique role keys', () => {
    expect(roleKey('QA Tester', [])).toBe('qa_tester');
    expect(roleKey('QA Tester', ['qa_tester'])).toBe('qa_tester_2');
  });
  it('writes naira as the board does, never inventing a value', () => {
    expect(naira('1375000.00')).toBe('₦1,375,000');
    expect(naira('47619.19')).toBe('₦47,619.19');
    expect(naira('218750')).toBe('₦218,750');
    expect(naira(null)).toBe('Unknown');
  });
  it('turns a draft into the card it sends and compares cards by value', () => {
    const draft = draftFrom(card, '0.1');
    const built = cardFrom(draft, card, 'resource_cost');
    expect('card' in built && sameCard(built.card, card)).toBe(true);
    expect(sameCard(card, { ...card, roles: card.roles.map((r) => ({ ...r, daily_rate: `${r.daily_rate}.00` })) })).toBe(true);
    expect(cardFrom({ ...draft, standard: 'twenty' }, card, 'resource_cost')).toEqual({ wait: 'Enter the standard margin as a percentage, such as 10.' });
  });
  it('names where the rule stands', () => {
    expect(ruleStatus(read).tag).toBe('WAITING FOR FINANCE');
    expect(ruleStatus({ ...read, in_use: { id: 3, version: 2 } }).sentence).toBe('Draft: not in use yet, waiting for Finance. Version 2 stays in use until then.');
    expect(ruleStatus({ ...read, rule: { ...read.rule!, state: 'in_use' } }).tag).toBe('IN USE');
  });
});
