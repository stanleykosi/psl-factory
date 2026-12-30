// @vitest-environment jsdom
// Setup › Finance rules (design engineer, 18 Dec 2026): the page opens on the organisation's own workspace and shows every Finance rule the
// lines need in the hub's words (Ledger sources, Management accounts, Income schedules), each Set / Not set / PSL to confirm with its version
// and who set it. The ledger user and treatment are never prefilled; Chidi's draft maps keep unclear accounts unmapped with a Why?; saving
// and "Use these maps for {month}" send one request each; someone without the rights reads them. The network answers in the live shape.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { postedBy } from '@/features/ledger-source/labels';
import { FinancePageView } from '@/features/setup/FinanceRulesView';
import { SetupLayoutFrame } from '@/features/setup/SetupFrame';
import { SetupScopeProvider } from '@/features/setup/SetupScope';
import { AppShell } from '@/shell/AppShell';

import { bellFeed, isBellFeed, isRoleDashboard, roleDashboard } from './bell-feed';

vi.mock('next/navigation', () => ({
  usePathname: () => '/setup/rules/finance',
  useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => new URLSearchParams(''),
}));

const me = JSON.parse(readFileSync(join(__dirname, '../mock/fixtures/me.finance_lead.json'), 'utf8'));
const HOME = '11111111-1111-4111-8111-111111111111';
const PROJECT = '22222222-2222-4222-8222-222222222222';
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

const scopes = { organisations: [], organisation_homes: [{ organisation: 'psl', case_id: HOME }],
  workspaces: [{ case_id: PROJECT, organisation: 'psl', name: 'A project', revision: 2, can_configure: false, rules_url: '', policy_scopes_url: '' },
    { case_id: HOME, organisation: 'psl', name: 'PSL · Organisation', revision: 4, can_configure: false, rules_url: '', policy_scopes_url: '' }],
  organisation_policies: [], organisation_policies_limited: false, next_page: null };
const stamp = (title: string, anchor: string) => ({ status: 'not_set', why: null, version: null, set_by: null, set_at: null, title, anchor });
const LINES = [{ key: 'revenue', label: 'Revenue', needs_unit: true }, { key: 'opex', label: 'Operating expenses', needs_unit: true },
  { key: 'staff_cost', label: 'Staff costs', needs_unit: true }, { key: 'other', label: 'Other income and expenses', needs_unit: true },
  { key: 'asset', label: 'Assets', needs_unit: false }];
const POOLS = [{ key: 'shared-costs', label: 'Shared costs' }, { key: 'staff-costs', label: 'Staff costs' }];
const reviewers = { title: 'Who reviews Finance work', anchor: 'finance-reviewers', lead: ['Funke Adebayo'], lead_user_ids: [17], can_set: false, note: null,
  rows: [{ key: 'ledger', label: 'Ledger sources', set: true, who: ['Funke Adebayo'] }] };
const unset = {
  reviewers,
  organisation: 'psl', can_set: true, set_note: null, connection: { provider: 'QuickBooks' },
  ledger: { ...stamp('Ledger sources', 'ledger-sources'), posted_by: 'All postings in PSL’s QuickBooks', treatment: null, max_age_seconds: null,
    suggested_max_age_seconds: 2678400, ages: [{ seconds: 3600, label: '1 hour' }, { seconds: 86400, label: '1 day' }, { seconds: 2678400, label: '31 days' }],
    treatments: [{ id: 41, title: 'Postings are checked against the signed invoice', at: '2026-12-18T09:00:00Z', by: 'Funke Adebayo' }] },
  maps: { ...stamp('Management accounts', 'management-accounts'), period: null, rows: [], lines: LINES, units: ['BaaS', 'IT Services', 'SaaS', 'Core Banking'], pools: POOLS,
    months: ['2026-11', '2026-10'], carry_to: [], can_draft: true, max: 100,
    controls: { version: null, require_source_total: null, tolerance: null, bu_tolerance: null } },
  income: { ...stamp('Income schedules', 'income-schedules'), period: null, report_line: null, line_label: null, lines: [] },
  pools: { ...stamp('Business unit splits', 'business-unit-splits'), period: null,
    shared_weights: [{ unit: 'BaaS', weight: null }, { unit: 'IT Services', weight: null }, { unit: 'SaaS', weight: null }, { unit: 'Core Banking', weight: null }],
    staff_method: null, staff_method_label: null,
    staff_methods: [{ key: 'salary_weighted', label: 'Salary %' }, { key: 'headcount_weighted', label: 'Headcount %' }] },
};
const set = {
  ...unset,
  ledger: { ...unset.ledger, status: 'set', version: 2, set_by: 'Funke Adebayo', set_at: '2026-12-18T10:00:00Z', posted_by: 'All postings in PSL’s QuickBooks', max_age_seconds: 86400,
    treatment: { id: 41, title: 'Postings are checked against the signed invoice' } },
  maps: { ...unset.maps, status: 'set', version: 3, set_by: 'Funke Adebayo', set_at: '2026-12-18T10:05:00Z', period: '2026-11', carry_to: ['2026-12'],
    rows: [{ account: '4000', name: 'Sales', line: 'revenue', line_label: 'Revenue', treatment: 'direct', unit: 'SaaS', pool: null },
      { account: '1000', name: 'Bank', line: 'asset', line_label: 'Assets', treatment: 'company', unit: null, pool: null },
      { account: '6000', name: 'Rent', line: 'opex', line_label: 'Operating expenses', treatment: 'pool', unit: null, pool: 'shared-costs' },
      { account: '8000', name: 'Investment income', line: 'other', line_label: 'Other income and expenses', treatment: 'company', unit: null, pool: null }] },
  income: { ...unset.income, status: 'set', version: 1, set_by: 'Funke Adebayo', set_at: '2026-12-18T10:06:00Z', period: '2026-11', report_line: 'revenue',
    line_label: 'Revenue', lines: [{ key: 'revenue', label: 'Revenue' }] },
  pools: { ...unset.pools, status: 'set', version: 1, set_by: 'Funke Adebayo', set_at: '2026-12-18T10:07:00Z', period: '2026-11',
    shared_weights: [{ unit: 'BaaS', weight: '50' }, { unit: 'IT Services', weight: '5' }, { unit: 'SaaS', weight: '15' }, { unit: 'Core Banking', weight: '30' }],
    staff_method: 'salary_weighted', staff_method_label: 'Salary %' },
};
const why = (text: string) => `QuickBooks type “Income”: revenue. ${text}`;
const draft = { period: '2026-11', checked_at: '2026-12-18T08:00:00Z', rows: [
  { account: '4000', name: 'Sales', number: '4000', type: 'Income', line: 'revenue', treatment: null, unit: null, pool: null, suggestion: null as null | { treatment: 'direct' | 'pool' | 'company'; unit: string | null; pool: string | null }, why: why('No business unit in the name: Finance to choose.') },
  { account: '4100', name: 'BAAS REVENUE SHARE', number: '4100', type: 'Income', line: 'revenue', treatment: null, unit: null, pool: null, suggestion: { treatment: 'direct', unit: 'BaaS', pool: null }, why: why('Engineering proposal from PSL’s Notes and account names: the name says “BAAS”, so Chidi suggests BaaS. Finance to confirm.') },
  { account: '6000', name: 'Rent', number: '6000', type: 'Expense', line: 'opex', treatment: null, unit: null, pool: null, suggestion: { treatment: 'pool', unit: null, pool: 'shared-costs' }, why: 'QuickBooks type “Expense”: operating expenses. No business unit in the name. Engineering proposal from PSL’s Notes and account names: PSL’s BU sheet splits shared services, operating expenses and staff costs by unit, so Chidi suggests the shared pool “Shared costs”. How it is split is PSL to confirm.' },
  { account: '8000', name: 'Investment income', number: '8000', type: 'Other Income', line: 'other', treatment: null, unit: null, pool: null, suggestion: { treatment: 'company', unit: null, pool: null }, why: 'QuickBooks type “Other Income”: other income and expenses. Engineering proposal from PSL’s Notes and account names: PSL’s BU sheet reports investment income below unit profit, at the company level only, so Chidi suggests Company level. Finance to confirm.' },
  { account: 'qbo-9', name: 'Clearing', number: null, type: 'Suspense', line: null, treatment: null, unit: null, pool: null, suggestion: null, why: 'QuickBooks gives the type “Suspense”, which does not say which line it is. Finance to choose.' },
  { account: '1000', name: 'Bank', number: '1000', type: 'Bank', line: 'asset', treatment: 'company', unit: null, pool: null, suggestion: null, why: 'QuickBooks type “Bank”: assets. A balance-sheet account is company-wide: no business unit.' },
] };
// Nothing Chidi can suggest: the rows wait for Finance, who may fill the ones without a unit in one go.
const plain = { ...draft, rows: draft.rows.map((r) => ({ ...r, suggestion: null })) };
const rules = { revision: 4, as_of: '2026-12-18T10:00:00Z', items: [
  { label: 'Short payments (e.g. tax deducted)', area: 'Finance', component: 'D14.short_payment_rules', status: 'MISSING', version: null, value: null, details: [], roles: [], url: '/setup/rules/finance' },
  { label: 'Invoice payment terms default', area: 'Finance', component: 'D12.stage_terms', status: 'MISSING', version: null, value: null, details: [], roles: [], url: '/setup/rules/finance' },
] };

let current: unknown;
let afterSave: unknown;
let drafted: typeof draft;
let sent: unknown[];
let asked: string[];

beforeEach(() => {
  setCsrfToken('token');
  current = unset;
  afterSave = set;
  drafted = draft;
  sent = [];
  asked = [];
  vi.stubGlobal('fetch', vi.fn(async (request: Request) => {
    if (isBellFeed(request)) return bellFeed();
    if (isRoleDashboard(request)) return roleDashboard();
    const url = new URL(request.url);
    asked.push(url.pathname);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/setup/scopes') return json(200, scopes);
    if (url.pathname === '/api/v1/setup/primary-roles') return json(200, { roles: [] });
    if (url.pathname === `/api/v1/setup/${HOME}/rules`) return json(200, rules);
    if (url.pathname === `/api/v1/setup/${HOME}/finance-rules/maps-draft`) return json(200, { ...drafted, period: url.searchParams.get('period') });
    if (url.pathname === `/api/v1/setup/${HOME}/finance-rules`) {
      if (request.method === 'POST') {
        sent.push(JSON.parse(await request.text()));
        return json(201, afterSave);
      }
      return json(200, current);
    }
    return json(404, { code: 'not_found', message: 'Not found.' });
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const open = () => render(<AppShell><SetupScopeProvider><FinancePageView /></SetupScopeProvider></AppShell>);
const section = (name: string) => screen.getByRole('region', { name: new RegExp(`^${name}`) });
const choose = (combobox: string, option: string | RegExp, within_?: HTMLElement) => {
  fireEvent.click((within_ ? within(within_) : screen).getByRole('combobox', { name: combobox }));
  fireEvent.click(screen.getByRole('option', { name: option }));
};

describe('Setup › Finance rules', () => {
  it('opens on the organisation’s own workspace and shows every rule the Finance lines need', async () => {
    open();
    await screen.findByRole('heading', { name: /^Ledger sources/ });
    expect(asked).toContain(`/api/v1/setup/${HOME}/finance-rules`);
    expect(asked.some((p) => p.includes(PROJECT))).toBe(false);
    for (const name of ['Ledger sources', 'Management accounts', 'Income schedules', 'Other Finance rules']) {
      expect(await screen.findByRole('heading', { name: new RegExp(`^${name}`) })).toBeTruthy();
    }
    expect(screen.getByRole('heading', { name: /^Ledger sources\s*Not set$/ })).toBeTruthy();
    expect(screen.getByText('Short payments (e.g. tax deducted)')).toBeTruthy();
    expect(screen.getByText('Invoice payment terms default')).toBeTruthy();
    // no company and no QuickBooks user to pick: every posting is checked; the treatment is PSL's and never prefilled
    expect(screen.queryByText(/Company(?!-wide| level)/)).toBeNull();
    expect(screen.queryByRole('textbox', { name: /QuickBooks user/ })).toBeNull();
    expect(screen.getByRole('combobox', { name: 'The Finance treatment' }).textContent).toContain('Not set');
    expect(screen.getAllByText('Not set · PSL to confirm').length).toBeGreaterThan(2);
    // every posting is checked from the start (18 Dec decision), never "Not set"
    const postings = within(section('Ledger sources')).getByText('Postings checked').nextElementSibling;
    expect(postings?.textContent).toBe('All postings in PSL’s QuickBooks');
    // the page names the organisation's workspace, not its code
    expect(screen.getByText('PSL · Organisation')).toBeTruthy();
    expect(screen.queryByText('psl')).toBeNull();
  });

  it('starts how old a reading may be on our 31-day suggestion, labelled, and saves it only on save', async () => {
    open();
    const ledger = await screen.findByRole('region', { name: /^Ledger sources/ });
    const fact = within(ledger).getAllByText('How old a reading may be when you approve it').find((el) => el.tagName === 'DT');
    expect(fact?.nextElementSibling?.textContent).toBe('Not set · PSL to confirm');
    expect(within(ledger).getByRole('combobox', { name: 'How old a reading may be when you approve it' }).textContent).toContain('31 days');
    expect(within(ledger).getByText('Our suggestion: one check covers a month. PSL can change it.')).toBeTruthy();
    expect(sent).toHaveLength(0);
    choose('The Finance treatment', /^Postings are checked against the signed invoice/, ledger);
    fireEvent.click(within(ledger).getByRole('button', { name: 'Save the ledger check rules' }));
    await waitFor(() => expect(sent).toEqual([{ rule: 'ledger', version: null, treatment: 41, treatment_text: null, max_age_seconds: 2678400 }]));
  });

  it('saves the ledger check rules once, with a described treatment, and says so from the re-read', async () => {
    open();
    const ledger = await screen.findByRole('region', { name: /^Ledger sources/ });
    const save = within(ledger).getByRole('button', { name: 'Save the ledger check rules' });
    expect(save.getAttribute('aria-disabled') === 'true' || (save as HTMLButtonElement).disabled).toBe(true);
    expect(within(ledger).getByText('Choose or describe the Finance treatment first.')).toBeTruthy();
    choose('The Finance treatment', 'Describe a new treatment', ledger);
    fireEvent.change(within(ledger).getByRole('textbox', { name: 'Describe the Finance treatment' }), { target: { value: 'Each posting is checked against the invoice.' } });
    choose('How old a reading may be when you approve it', '1 day', ledger);
    fireEvent.click(within(ledger).getByRole('button', { name: 'Save the ledger check rules' }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toEqual({ rule: 'ledger', version: null, treatment: null, treatment_text: 'Each posting is checked against the invoice.', max_age_seconds: 86400 });
    expect(await screen.findByText('Ledger check rules saved.')).toBeTruthy();
    expect(within(section('Ledger sources')).getByText(/^Version 2 · set by Funke Adebayo on 18 Dec/)).toBeTruthy();
  });

  it('drafts the maps from the books, keeps unclear accounts unmapped with a Why?, and saves the rows', async () => {
    open();
    const maps = await screen.findByRole('region', { name: /^Management accounts/ });
    // the month is the latest Chidi has read, without choosing it
    expect(within(maps).getByRole('combobox', { name: 'Month' }).textContent).toContain('November 2026');
    fireEvent.click(within(maps).getByRole('button', { name: 'Draft from QuickBooks' }));
    const table = await within(maps).findByRole('table', { name: 'Account maps to save' });
    expect(within(table).getByRole('combobox', { name: 'Report line for Clearing' }).textContent).toContain('Unmapped');
    // nothing is applied before Finance accepts: every income and cost row waits, and Clearing has no line
    expect(within(table).getAllByText('Unmapped · Finance to choose')).toHaveLength(5);
    // a balance-sheet account is mapped with its line alone: company-wide, no unit to choose
    expect(within(table).getByText('Company-wide')).toBeTruthy();
    expect(within(table).queryByRole('combobox', { name: 'Business unit for Bank' })).toBeNull();
    fireEvent.click(within(table).getByRole('button', { name: 'Why? Clearing' }));
    expect(within(table).getByText(/does not say which line it is/)).toBeTruthy();
    fireEvent.click(within(table).getByRole('button', { name: 'Why? BAAS REVENUE SHARE' }));
    expect(within(table).getByText(/Engineering proposal from PSL’s Notes and account names: the name says “BAAS”/)).toBeTruthy();
    // no unit for everything: Chidi's suggestions fill only the rows they are clear for
    expect(within(maps).queryByRole('button', { name: /for all income and costs$/ })).toBeNull();
    expect(within(maps).getByText(/for 3 income and cost accounts, from PSL’s Notes and account names \(an engineering proposal\)\. The other 1 income and cost account is yours to choose\./)).toBeTruthy();
    fireEvent.click(within(maps).getByRole('button', { name: 'Accept Chidi’s suggestions' }));
    expect(within(table).getByRole('combobox', { name: 'Business unit for BAAS REVENUE SHARE' }).textContent).toContain('BaaS');
    expect(within(table).getByRole('combobox', { name: 'Business unit for Rent' }).textContent).toContain('Shared costs');
    expect(within(table).getByRole('combobox', { name: 'Business unit for Investment income' }).textContent).toContain('Company level');
    expect(within(table).getByRole('combobox', { name: 'Business unit for Sales' }).textContent).toContain('Not set');
    expect(sent).toHaveLength(0);   // Finance still saves
    // the one Chidi left holds the save until Finance chooses it
    expect(within(maps).getByText('Choose a business unit, a shared pool or Company level for 1 income and cost account, or leave it unmapped.')).toBeTruthy();
    choose('Business unit for Sales', 'Core Banking', table);
    expect(within(maps).getByText('5 of 6 accounts mapped (at most 100 in one version).', { exact: false })).toBeTruthy();
    fireEvent.click(within(maps).getByRole('button', { name: 'Save the maps for November 2026' }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toEqual({ rule: 'maps', version: null, period: '2026-11', rows: [
      { account: '4000', line: 'revenue', treatment: 'direct', unit: 'Core Banking', pool: null },
      { account: '4100', line: 'revenue', treatment: 'direct', unit: 'BaaS', pool: null },
      { account: '6000', line: 'opex', treatment: 'pool', unit: null, pool: 'shared-costs' },
      { account: '8000', line: 'other', treatment: 'company', unit: null, pool: null },
      { account: 'qbo-9', line: null, treatment: null, unit: null, pool: null },
      { account: '1000', line: 'asset', treatment: 'company', unit: null, pool: null },
    ] });
    expect(await screen.findByText('Account maps for November 2026 saved.')).toBeTruthy();
  });

  it('offers no acceptance when Chidi has no clear suggestion, and Finance can fill the rows without a unit in one go', async () => {
    drafted = plain;
    open();
    const maps = await screen.findByRole('region', { name: /^Management accounts/ });
    fireEvent.click(within(maps).getByRole('button', { name: 'Draft from QuickBooks' }));
    const table = await within(maps).findByRole('table', { name: 'Account maps to save' });
    expect(within(maps).queryByRole('button', { name: 'Accept Chidi’s suggestions' })).toBeNull();
    choose('Business unit for income and cost rows without one', 'IT Services', maps);
    fireEvent.click(within(maps).getByRole('button', { name: 'Apply to those rows' }));
    expect(within(table).getByRole('combobox', { name: 'Business unit for Rent' }).textContent).toContain('IT Services');
    expect(within(table).queryByRole('combobox', { name: 'Business unit for Bank' })).toBeNull();   // the balance sheet keeps no unit
    expect(within(maps).getByText('5 of 6 accounts mapped (at most 100 in one version).', { exact: false })).toBeTruthy();
  });

  it('opens the maps on the latest month read even when the maps in force are for an earlier one, and shows Company-wide', async () => {
    current = { ...set, maps: { ...set.maps, period: '2026-10' } };
    open();
    const maps = await screen.findByRole('region', { name: /^Management accounts/ });
    fireEvent.click(within(maps).getByText('See the 4 mapped accounts'));
    const force = within(within(maps).getByRole('table', { name: 'The account maps in force' }));
    expect([force.getByText('Company-wide'), force.getByText('Shared costs'), force.getByText('Company level')]).toHaveLength(3);
    fireEvent.click(within(maps).getByText('Change the account maps'));
    expect(within(maps).getByRole('combobox', { name: 'Month' }).textContent).toContain('November 2026');
  });

  it('uses the confirmed maps for the next month in one press', async () => {
    current = set;
    open();
    const maps = await screen.findByRole('region', { name: /^Management accounts/ });
    expect(screen.getByRole('heading', { name: /^Management accounts\s*Set$/ })).toBeTruthy();
    fireEvent.click(within(maps).getByRole('button', { name: 'Use these maps for December 2026' }));
    await waitFor(() => expect(sent).toEqual([{ rule: 'carry', version: 3, period: '2026-12' }]));
    expect(await screen.findByText('Account maps in use for December 2026.')).toBeTruthy();
  });

  it('keeps the report draft on its original version after a concurrent change and an unrelated save', async () => {
    const controls = { version: 3, require_source_total: true, tolerance: '1', bu_tolerance: null };
    current = { ...set, maps: { ...set.maps, controls } };
    afterSave = { ...set, maps: { ...set.maps, controls: { ...controls, version: 4, tolerance: '2' } } };
    open();
    const field = () => screen.getByRole('textbox', { name: 'Allowed difference' }) as HTMLInputElement;
    await screen.findByRole('textbox', { name: 'Allowed difference' });
    fireEvent.change(field(), { target: { value: '9' } });
    fireEvent.click(screen.getByRole('button', { name: 'Use these maps for December 2026' }));
    const reset = await screen.findByRole('button', { name: /Discard this draft/ });
    expect(field().value).toBe('9');
    expect(field().matches(':disabled')).toBe(true);
    expect(sent).toHaveLength(1);
    fireEvent.click(reset);
    expect(field().value).toBe('2');
    fireEvent.click(screen.getByRole('button', { name: 'Save the report checks' }));
    await waitFor(() => expect(sent[1]).toMatchObject({ version: 4, tolerance: '2' }));
  });

  it('takes the new values without a warning when nothing was typed in a section her own save changed', async () => {
    const controls = { version: 3, require_source_total: true, tolerance: '1', bu_tolerance: null };
    current = { ...set, maps: { ...set.maps, controls } };
    afterSave = { ...set, maps: { ...set.maps, controls: { ...controls, version: 4, tolerance: '2' } } };
    open();
    await screen.findByRole('textbox', { name: 'Allowed difference' });
    fireEvent.click(screen.getByRole('button', { name: 'Use these maps for December 2026' }));
    await screen.findByText('Account maps in use for December 2026.');
    const field = screen.getByRole('textbox', { name: 'Allowed difference' }) as HTMLInputElement;
    expect(field.value).toBe('2');
    expect(field.matches(':disabled')).toBe(false);
    expect(screen.queryByText(/changed while you were editing/)).toBeNull();
  });

  it('is its own Setup tab, marked as current although the Rules address is the start of its own', async () => {
    render(<AppShell><SetupScopeProvider><SetupLayoutFrame><FinancePageView /></SetupLayoutFrame></SetupScopeProvider></AppShell>);
    await screen.findByRole('heading', { name: /^Ledger sources/ });
    const current_ = within(screen.getByRole('tablist', { name: 'Setup' })).getAllByRole('tab', { selected: true });
    expect(current_.map((a) => [a.textContent, a.getAttribute('href')])).toEqual([['Finance rules', '/setup/rules/finance']]);
  });

  it('opens on the section a link names, once the page is on screen', async () => {
    const seen: [string, boolean][] = [];
    const scroll = vi.fn(function (this: Element) { seen.push([this.id, this.closest('[hidden]') !== null]); });
    vi.stubGlobal('location', Object.assign(new URL('http://localhost/setup/rules/finance#finance-reviewers'), { reload: vi.fn() }));
    const before = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = scroll;
    try {
      render(<AppShell><SetupScopeProvider><SetupLayoutFrame><FinancePageView /></SetupLayoutFrame></SetupScopeProvider></AppShell>);
      await screen.findByRole('heading', { name: /^Ledger sources/ });
      await waitFor(() => expect(seen.filter(([id]) => id === 'finance-reviewers')).toEqual([['finance-reviewers', false]]));
    } finally {
      Element.prototype.scrollIntoView = before;
    }
  });

  it('closes the Setup frame when the Finance rules read loses access', async () => {
    const answer = globalThis.fetch;
    vi.stubGlobal('fetch', vi.fn(async (request: Request) =>
      new URL(request.url).pathname === `/api/v1/setup/${HOME}/finance-rules` ? json(403, { code: 'forbidden', message: 'No.' }) : answer(request)));
    render(<AppShell><SetupScopeProvider><SetupLayoutFrame><FinancePageView /></SetupLayoutFrame></SetupScopeProvider></AppShell>);
    await waitFor(() => expect(asked).toContain('/api/v1/setup/scopes'));
    await waitFor(() => expect(screen.queryByRole('tablist', { name: 'Setup' })).toBeNull());
    expect(await screen.findByText(/access/i)).toBeTruthy();
    expect(screen.queryByRole('tablist', { name: 'Setup' })).toBeNull();
  });

  it('shows the report checks as not set and saves what Finance enters, nothing filled in for them', async () => {
    current = set;
    open();
    const maps = await screen.findByRole('region', { name: /^Management accounts/ });
    expect(within(maps).getAllByText('Not set · PSL to confirm').length).toBeGreaterThanOrEqual(2);
    const save = within(maps).getByRole('button', { name: 'Save the report checks' });
    expect((within(maps).getByRole('textbox', { name: 'Allowed difference' }) as HTMLInputElement).value).toBe('');
    expect(save.getAttribute('aria-disabled') ?? (save as HTMLButtonElement).disabled).toBeTruthy();
    fireEvent.click(within(maps).getByRole('radio', { name: 'Yes' }));
    fireEvent.change(within(maps).getByRole('textbox', { name: 'Allowed difference' }), { target: { value: '0.50' } });
    fireEvent.click(within(maps).getByRole('button', { name: 'Save the report checks' }));
    await waitFor(() => expect(sent).toEqual([{ rule: 'controls', version: null, require_source_total: true, tolerance: '0.50', bu_tolerance: null }]));
    expect(await screen.findByText('Report checks saved.')).toBeTruthy();
  });

  it('lets Finance pick the income line from the maps’ lines; the units and currency are the books’', async () => {
    current = { ...set, income: { ...unset.income, period: '2026-11', lines: [{ key: 'revenue', label: 'Revenue' }] } };
    open();
    const income = await screen.findByRole('region', { name: /^Income schedules/ });
    expect(within(income).getByText('Naira (NGN), as QuickBooks gives the books')).toBeTruthy();
    choose('The report line the income detail explains', 'Revenue', income);
    fireEvent.click(within(income).getByRole('button', { name: 'Save the income detail rules' }));
    await waitFor(() => expect(sent).toEqual([{ rule: 'income', version: null, report_line: 'revenue' }]));
  });

  it('lets Finance set the Shared Services & OPEX split and switch Other Staff Cost between Salary % and Headcount %', async () => {
    current = { ...set, pools: { ...unset.pools, period: '2026-11' } };
    open();
    const pools = await screen.findByRole('region', { name: /^Business unit splits/ });
    fireEvent.change(within(pools).getByLabelText('BaaS (%)'), { target: { value: '50' } });
    fireEvent.change(within(pools).getByLabelText('IT Services (%)'), { target: { value: '5' } });
    fireEvent.change(within(pools).getByLabelText('SaaS (%)'), { target: { value: '15' } });
    fireEvent.change(within(pools).getByLabelText('Core Banking (%)'), { target: { value: '30' } });
    fireEvent.click(within(pools).getByRole('radio', { name: 'Headcount %' }));
    fireEvent.click(within(pools).getByRole('button', { name: 'Save business unit splits' }));
    await waitFor(() => expect(sent).toEqual([{
      rule: 'pools', version: null, staff_method: 'headcount_weighted',
      shared_weights: [{ unit: 'BaaS', weight: '50' }, { unit: 'IT Services', weight: '5' },
        { unit: 'SaaS', weight: '15' }, { unit: 'Core Banking', weight: '30' }],
    }]));
    expect(await screen.findByText('Business unit splits saved.')).toBeTruthy();
  });

  it('shows the rules read only to someone who may not set them', async () => {
    current = { ...set, can_set: false, set_note: 'Only the Finance Lead or an administrator sets these rules. You can read them.' };
    open();
    await screen.findByText('Only the Finance Lead or an administrator sets these rules. You can read them.');
    expect(screen.queryByRole('button', { name: /^Save/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /^Use these maps/ })).toBeNull();
    expect(screen.getByText('All postings in PSL’s QuickBooks')).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/quickbooks-company-all|quickbooks-\d|PSL Group Ltd|Company(?!-wide| level)/);
  });

  it('lets the Admin name the Finance Lead for every review with no rule, after a second press', async () => {
    current = { ...set, reviewers: { ...reviewers, can_set: true, rows: [...reviewers.rows, { key: 'schedules', label: 'Schedules', set: false, who: ['Inventory reviewer'] }] } };
    open();
    const section = await screen.findByRole('region', { name: /^Who reviews Finance work/ });
    expect(within(section).getByText(/Inventory reviewer.*Some reviews still need a reviewer/)).toBeTruthy();
    fireEvent.click(within(section).getByRole('button', { name: 'Name the Finance Lead for all missing' }));
    expect(sent).toEqual([]);
    fireEvent.click(within(section).getByRole('button', { name: 'Confirm' }));
    await waitFor(() => expect(sent).toEqual([{ rule: 'reviewers', missing: ['schedules'], expected_lead_ids: [17] }]));
  });

  it('keeps the treatment already chosen when the rules are saved again', async () => {
    current = set;
    open();
    const ledger = await screen.findByRole('region', { name: /^Ledger sources/ });
    fireEvent.click(within(ledger).getByText('Change the ledger check rules'));
    expect(within(ledger).getByRole('combobox', { name: 'The Finance treatment' }).textContent).toContain('Postings are checked against the signed invoice');
    fireEvent.click(within(ledger).getByRole('button', { name: 'Save the ledger check rules' }));
    await waitFor(() => expect(sent).toEqual([{ rule: 'ledger', version: 2, treatment: 41, treatment_text: null, max_age_seconds: 86400 }]));
  });

  it('says “All postings in PSL’s QuickBooks” wherever a ledger reading says who posted, never the raw reference', () => {
    expect(postedBy('quickbooks-company-all')).toBe('All postings in PSL’s QuickBooks');
    expect(postedBy(null)).toBe('Not recorded');
  });

  it('mounts large account map tables lazily and paginates them when opened', async () => {
    const many = Array.from({ length: 35 }, (_, i) => ({
      account: String(4000 + i),
      name: `Account ${i + 1}`,
      line: 'revenue',
      line_label: 'Revenue',
      treatment: 'direct',
      unit: 'SaaS',
      pool: null,
    }));
    current = { ...set, maps: { ...set.maps, rows: many } };
    open();
    const maps = await screen.findByRole('region', { name: /^Management accounts/ });
    // Closed disclosures do not mount the 35-row tables or editor selects on initial render
    expect(within(maps).queryByRole('table', { name: 'The account maps in force' })).toBeNull();
    expect(within(maps).queryByRole('table', { name: 'Account maps to save' })).toBeNull();
    // Opening the read-only list renders the first 20 rows with a Show more footer
    fireEvent.click(within(maps).getByText('See the 35 mapped accounts'));
    const force = within(maps).getByRole('table', { name: 'The account maps in force' });
    expect(within(force).getByText('Account 1')).toBeTruthy();
    expect(within(force).getByText('Account 20')).toBeTruthy();
    expect(within(force).queryByText('Account 21')).toBeNull();
    expect(within(maps).getByText('20 of 35 showing')).toBeTruthy();
    fireEvent.click(within(maps).getByRole('button', { name: 'Show 15 more' }));
    expect(within(force).getByText('Account 35')).toBeTruthy();
    // Opening the editor also starts paged at 20 rows instead of mounting all 35 rows of selects at once
    fireEvent.click(within(maps).getByText('Change the account maps'));
    const editor = within(maps).getByRole('table', { name: 'Account maps to save' });
    expect(within(editor).getByText('Account 1')).toBeTruthy();
    expect(within(editor).queryByText('Account 21')).toBeNull();
  });
});
