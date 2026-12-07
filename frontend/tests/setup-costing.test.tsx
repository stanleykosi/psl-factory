// @vitest-environment jsdom
// Setup, costing rule (7 Dec 2026, SETUP-costing-f): daily rates, margins and contingency saved as a new draft on change, the
// server's sample check, the PMO Lead's and Finance's confirmations and Use for PSL, with the network stubbed by answers in the
// live shape (contract 1.70.0).
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import type { CostingRuleRead } from '@/features/setup/costing/api';
import { CostingRulePageView } from '@/features/setup/costing/CostingRuleView';
import { cardFrom, draftFrom, fractionToPercent, naira, percentToFraction, roleKey, ruleStatus, sameCard } from '@/features/setup/costing/model';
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
const confirmation = (key: 'pmo_lead' | 'finance', more: Partial<CostingRuleRead['confirmations'][number]> = {}) => ({
  key, role: key === 'pmo_lead' ? 'PMO Lead' : 'Finance', status: 'waiting' as const, by: null, at: null,
  people: [key === 'pmo_lead' ? 'Kosi Alimba' : 'Temisan Agbeyegbe'], yours: false, can: false, reason: null, ...more,
});
const read: CostingRuleRead = {
  revision: 4, organisation: 'PSL Nigeria', is_home: true, home_case_id: CASE, card,
  rule: { id: 7, version: 1, state: 'draft', saved_by: 'Ada Admin', saved_at: '2026-12-06T15:40:00Z' }, in_use: null,
  confirmations: [confirmation('pmo_lead', { status: 'confirmed', by: 'Kosi Alimba', at: '2026-12-06T16:05:00Z' }), confirmation('finance', { reason: 'Only Finance, someone other than whoever changed or confirmed the rule, confirms the sample check.' })],
  sample: {
    lines: [{ key: 'developer', name: 'Developer', days: '10', daily_rate: '100000', cost: '1000000.00' }, { key: 'qa', name: 'QA Tester', days: '5', daily_rate: '50000', cost: '250000.00' }],
    team_cost: '1250000.00', contingency_rate: '0.1', contingency: '125000.00', total_cost: '1375000.00',
    prices: [{ key: 'standard', margin: '0.2', value: '1650000.00' }, { key: 'baseline', margin: '0.15', value: '1581250.00' }, { key: 'floor', margin: '0.1', value: '1512500.00' }],
  },
  can: { edit: true, use: false }, edit_reason: null, use_reason: 'Turns on when both have confirmed.',
  default_contingency: { rate: '0.1', base: 'resource_cost' },
  history: [{ at: '2026-12-06T16:05:00Z', by: 'Kosi Alimba', text: 'Version 1 confirmed as PMO Lead' }, { at: '2026-12-06T15:40:00Z', by: 'Ada Admin', text: 'Version 1 saved' }],
};
// 7 Dec 2026: Finance and the PMO Lead change the values; a member who only reads sees them read-only with the reason.
const asFinance: CostingRuleRead = { ...read, confirmations: [read.confirmations[0], confirmation('finance', { yours: true, can: true })] };
const asMember: CostingRuleRead = { ...read, can: { edit: false, use: false }, edit_reason: 'Only the PMO Lead or Finance changes the costing rule.' };

type Sent = { method: string; path: string; body: unknown };
let sent: Sent[];
let current: CostingRuleRead;
let answer: () => Response;

beforeEach(() => {
  setCsrfToken('token');
  sent = [];
  current = read;
  answer = () => json(201, { id: 9, revision: 5 });
  vi.stubGlobal('fetch', vi.fn(async (request: Request) => {
    if (isBellFeed(request)) return bellFeed();
    if (isRoleDashboard(request)) return roleDashboard();
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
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
});

const open = () => render(<AppShell><SetupScopeProvider><CostingRulePageView /></SetupScopeProvider></AppShell>);
const posts = () => sent.filter((c) => c.method === 'POST').map((c) => c.body);

describe('the costing rule page', () => {
  it('shows the daily rates, margins, the server’s sample check and who has confirmed', async () => {
    open();
    expect(((await screen.findByLabelText('Daily rate for Developer')) as HTMLInputElement).value).toBe('100,000');
    expect((screen.getByLabelText('Baseline margin') as HTMLInputElement).value).toBe('15');
    expect((screen.getByLabelText('Contingency percent') as HTMLInputElement).value).toBe('10');
    expect(screen.getByText('Lowest the PM may offer alone')).toBeTruthy();
    expect(screen.getByText('Developer · 10 days × ₦100,000')).toBeTruthy();
    expect(screen.getByText('₦1,375,000')).toBeTruthy();
    expect(screen.getByText('₦1,581,250')).toBeTruthy();
    expect(screen.getByText('Contingency · 10% of team cost')).toBeTruthy();
    expect(screen.getByText(/✓ Confirmed by Kosi Alimba/)).toBeTruthy();
    expect(screen.getByText('Temisan Agbeyegbe')).toBeTruthy();
    expect(screen.getByText('WAITING FOR FINANCE')).toBeTruthy();
    expect(screen.getByText('DRAFT · NOT IN USE YET')).toBeTruthy();
    const use = screen.getByRole('button', { name: 'Use for PSL' }) as HTMLButtonElement;
    expect(use.disabled).toBe(true);
    expect(document.getElementById(use.getAttribute('aria-describedby')!)!.textContent).toContain('Turns on when both have confirmed.');
    expect(screen.queryByRole('button', { name: 'Confirm as Finance' })).toBeNull();   // not this reader's role
    expect(screen.queryByText(/working days/i)).toBeNull();
    expect(screen.getByRole('tab', { name: 'Overview' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'More actions' })).toBeTruthy();
  });

  it('saves a changed rate as a new draft with the exact card, then says so from the re-read', async () => {
    open();
    const rate = await screen.findByLabelText('Daily rate for Developer');
    fireEvent.change(rate, { target: { value: '110000' } });
    fireEvent.blur(rate);
    expect(await screen.findByText('Saved as a new draft. Both confirmations are needed again.')).toBeTruthy();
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
    await screen.findByText('Saved as a new draft. Both confirmations are needed again.');
    expect((posts()[0] as { card: typeof card }).card.roles[3]).toEqual({ key: 'data_engineer', name: 'Data Engineer', daily_rate: '90000' });
  });

  it('removes a role at once', async () => {
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Remove PM/BA' }));
    await screen.findByText('Saved as a new draft. Both confirmations are needed again.');
    expect((posts()[0] as { card: typeof card }).card.roles.map((r) => r.key)).toEqual(['developer', 'qa']);
  });

  it('lets Finance change a value (a new draft) and confirm with the exact body', async () => {
    current = asFinance;
    open();
    const rate = (await screen.findByLabelText('Daily rate for Developer')) as HTMLInputElement;
    expect(rate.readOnly).toBe(false);
    fireEvent.change(rate, { target: { value: '105000' } });
    fireEvent.blur(rate);
    await screen.findByText('Saved as a new draft. Both confirmations are needed again.');
    fireEvent.click(screen.getByRole('button', { name: 'Confirm as Finance' }));
    expect(await screen.findByText('You confirmed the sample check as Finance.')).toBeTruthy();
    expect(posts()).toEqual([
      { action: 'save', revision: 4, predecessor_id: 7, card: { ...card, roles: [card.roles[0], { ...card.roles[1], daily_rate: '105000' }, card.roles[2]] } },
      { action: 'confirm', revision: 4, rule_id: 7, as: 'finance' },
    ]);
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

  it('keeps Finance’s button off until the PMO Lead has confirmed, and says why', async () => {
    current = { ...asFinance, confirmations: [confirmation('pmo_lead'), confirmation('finance', { yours: true, reason: 'Finance confirms after the PMO Lead.' })] };
    open();
    const button = (await screen.findByRole('button', { name: 'Confirm as Finance' })) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    expect(document.getElementById(button.getAttribute('aria-describedby')!)!.textContent).toBe('Finance confirms after the PMO Lead.');
    expect(screen.getByText('WAITING FOR PMO LEAD')).toBeTruthy();
  });

  it('lets Finance use the rule for PSL once both have confirmed', async () => {
    current = { ...asFinance, confirmations: asFinance.confirmations.map((c) => ({ ...c, status: 'confirmed' as const, can: false, by: c.key === 'finance' ? 'Temisan Agbeyegbe' : 'Kosi Alimba', at: '2026-12-07T09:00:00Z' })), can: { edit: true, use: true }, use_reason: null };
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Use for PSL' }));
    expect(await screen.findByText('PSL now uses this costing rule.')).toBeTruthy();
    expect(posts()).toEqual([{ action: 'use', revision: 4, rule_id: 7 }]);
  });

  it('lists who changed, confirmed and used the rule under History', async () => {
    open();
    fireEvent.click(await screen.findByRole('tab', { name: 'History' }));
    const list = screen.getByRole('list', { name: 'History, newest first' });
    expect(within(list).getAllByRole('listitem').map((li) => li.textContent)).toEqual([expect.stringContaining('Version 1 confirmed as PMO Lead'), expect.stringContaining('Version 1 saved')]);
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
