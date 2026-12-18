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
const LINES = [{ key: 'revenue', label: 'Revenue' }, { key: 'opex', label: 'Operating expenses' }, { key: 'staff_cost', label: 'Staff costs' }];
const unset = {
  organisation: 'psl', can_set: true, set_note: null, connection: { provider: 'QuickBooks' },
  ledger: { ...stamp('Ledger sources', 'ledger-sources'), posted_by: null, treatment: null, max_age_seconds: null,
    ages: [{ seconds: 3600, label: '1 hour' }, { seconds: 86400, label: '1 day' }],
    treatments: [{ id: 41, title: 'Postings are checked against the signed invoice', at: '2026-12-18T09:00:00Z', by: 'Funke Adebayo' }] },
  maps: { ...stamp('Management accounts', 'management-accounts'), period: null, rows: [], lines: LINES, units: ['SaaS', 'Studio'],
    months: ['2026-11', '2026-10'], carry_to: [], can_draft: true, max: 100 },
  income: { ...stamp('Income schedules', 'income-schedules'), period: null, report_line: null, line_label: null, lines: [] },
};
const set = {
  ...unset,
  ledger: { ...unset.ledger, status: 'set', version: 2, set_by: 'Funke Adebayo', set_at: '2026-12-18T10:00:00Z', posted_by: 'All postings in PSL’s QuickBooks', max_age_seconds: 86400,
    treatment: { id: 41, title: 'Postings are checked against the signed invoice' } },
  maps: { ...unset.maps, status: 'set', version: 3, set_by: 'Funke Adebayo', set_at: '2026-12-18T10:05:00Z', period: '2026-11', carry_to: ['2026-12'],
    rows: [{ account: '4000', name: 'Sales', line: 'revenue', line_label: 'Revenue', treatment: 'direct', unit: 'SaaS', pool: null }] },
  income: { ...unset.income, status: 'set', version: 1, set_by: 'Funke Adebayo', set_at: '2026-12-18T10:06:00Z', period: '2026-11', report_line: 'revenue',
    line_label: 'Revenue', lines: [{ key: 'revenue', label: 'Revenue' }] },
};
const draft = { period: '2026-11', checked_at: '2026-12-18T08:00:00Z', rows: [
  { account: '4000', name: 'Sales', number: '4000', type: 'Income', line: 'revenue', treatment: null, unit: null, pool: null, why: 'QuickBooks type “Income”: revenue. No business unit in the name: Finance to choose.' },
  { account: '4100', name: 'SaaS subscriptions', number: '4100', type: 'Income', line: 'revenue', treatment: 'direct', unit: 'SaaS', pool: null, why: 'QuickBooks type “Income”: revenue. The name names the business unit “SaaS”.' },
  { account: 'qbo-9', name: 'Clearing', number: null, type: 'Suspense', line: null, treatment: null, unit: null, pool: null, why: 'QuickBooks gives the type “Suspense”, which does not say which line it is. Finance to choose.' },
] };
const rules = { revision: 4, as_of: '2026-12-18T10:00:00Z', items: [
  { label: 'Short payments (e.g. tax deducted)', area: 'Finance', component: 'D14.short_payment_rules', status: 'MISSING', version: null, value: null, details: [], roles: [], url: '/setup/rules/finance' },
  { label: 'Invoice payment terms default', area: 'Finance', component: 'D12.stage_terms', status: 'MISSING', version: null, value: null, details: [], roles: [], url: '/setup/rules/finance' },
] };

let current: unknown;
let sent: unknown[];
let asked: string[];

beforeEach(() => {
  setCsrfToken('token');
  current = unset;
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
    if (url.pathname === `/api/v1/setup/${HOME}/finance-rules/maps-draft`) return json(200, { ...draft, period: url.searchParams.get('period') });
    if (url.pathname === `/api/v1/setup/${HOME}/finance-rules`) {
      if (request.method === 'POST') {
        sent.push(JSON.parse(await request.text()));
        return json(201, set);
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
const choose = (combobox: string, option: string, within_?: HTMLElement) => {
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
    expect(screen.queryByText(/Company/)).toBeNull();
    expect(screen.queryByRole('textbox', { name: /QuickBooks user/ })).toBeNull();
    expect(screen.getByRole('combobox', { name: 'The Finance treatment' }).textContent).toContain('Not set');
    expect(screen.getAllByText('Not set · PSL to confirm').length).toBeGreaterThan(2);
  });

  it('saves the ledger check rules once, with a described treatment, and says so from the re-read', async () => {
    open();
    const ledger = await screen.findByRole('region', { name: /^Ledger sources/ });
    const save = within(ledger).getByRole('button', { name: 'Save the ledger check rules' });
    expect(save.getAttribute('aria-disabled') === 'true' || (save as HTMLButtonElement).disabled).toBe(true);
    expect(within(ledger).getByText('Choose or describe the Finance treatment first.')).toBeTruthy();
    choose('The Finance treatment', 'Describe a new treatment', ledger);
    fireEvent.change(within(ledger).getByRole('textbox', { name: 'Describe the Finance treatment' }), { target: { value: 'Each posting is checked against the invoice.' } });
    choose('How long a confirmed check stays current', '1 day', ledger);
    fireEvent.click(within(ledger).getByRole('button', { name: 'Save the ledger check rules' }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toEqual({ rule: 'ledger', version: null, treatment: null, treatment_text: 'Each posting is checked against the invoice.', max_age_seconds: 86400 });
    expect(await screen.findByText('Ledger check rules saved.')).toBeTruthy();
    expect(within(section('Ledger sources')).getByText(/^Version 2 · set by Funke Adebayo on 18 Dec/)).toBeTruthy();
  });

  it('drafts the maps from the books, keeps unclear accounts unmapped with a Why?, and saves the rows', async () => {
    open();
    const maps = await screen.findByRole('region', { name: /^Management accounts/ });
    choose('Month', 'November 2026', maps);
    fireEvent.click(within(maps).getByRole('button', { name: 'Draft from QuickBooks' }));
    const table = await within(maps).findByRole('table', { name: 'Account maps to save' });
    expect(within(table).getByRole('combobox', { name: 'Report line for Clearing' }).textContent).toContain('Unmapped');
    expect(within(table).getAllByText('Unmapped · Finance to choose')).toHaveLength(2);   // Sales has no unit, Clearing no line
    fireEvent.click(within(table).getByRole('button', { name: 'Why? Clearing' }));
    expect(within(table).getByText(/does not say which line it is/)).toBeTruthy();
    choose('Business unit for Sales', 'Studio', table);
    expect(within(maps).getByText('2 of 3 accounts mapped (at most 100 in one version).', { exact: false })).toBeTruthy();
    fireEvent.click(within(maps).getByRole('button', { name: 'Save the maps for November 2026' }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toEqual({ rule: 'maps', version: null, period: '2026-11', rows: [
      { account: '4000', line: 'revenue', treatment: 'direct', unit: 'Studio', pool: null },
      { account: '4100', line: 'revenue', treatment: 'direct', unit: 'SaaS', pool: null },
      { account: 'qbo-9', line: null, treatment: null, unit: null, pool: null },
    ] });
    expect(await screen.findByText('Account maps for November 2026 saved.')).toBeTruthy();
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

  it('lets Finance pick the income line from the maps’ lines; the units and currency are the books’', async () => {
    current = { ...set, income: { ...unset.income, period: '2026-11', lines: [{ key: 'revenue', label: 'Revenue' }] } };
    open();
    const income = await screen.findByRole('region', { name: /^Income schedules/ });
    expect(within(income).getByText('Naira (NGN), as QuickBooks gives the books')).toBeTruthy();
    choose('The report line the income detail explains', 'Revenue', income);
    fireEvent.click(within(income).getByRole('button', { name: 'Save the income detail rules' }));
    await waitFor(() => expect(sent).toEqual([{ rule: 'income', version: null, report_line: 'revenue' }]));
  });

  it('shows the rules read only to someone who may not set them', async () => {
    current = { ...set, can_set: false, set_note: 'Only the Finance Lead or an administrator sets these rules. You can read them.' };
    open();
    await screen.findByText('Only the Finance Lead or an administrator sets these rules. You can read them.');
    expect(screen.queryByRole('button', { name: /^Save/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /^Use these maps/ })).toBeNull();
    expect(screen.getByText('All postings in PSL’s QuickBooks')).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/quickbooks-company-all|quickbooks-\d|PSL Group Ltd|Company/);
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
});
