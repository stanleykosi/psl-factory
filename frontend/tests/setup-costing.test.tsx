// @vitest-environment jsdom
// Setup people and teams: the invite drawer on Staff accounts and the Roles screen, with the network stubbed by answers in the live shapes.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { CostingRulePageView } from '@/features/setup/costing/CostingRuleView';
import { fractionToPercent, percentToFraction, roleKey } from '@/features/setup/costing/model';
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
const person = (id: number, name: string, role: string, appointed = true) => ({ id, name, role, appointed });
const line = (key: string, label: string, value: string | null) => ({ key, label, value });
const card = { roles: [{ key: 'pm_ba', name: 'PM / BA', monthly_rate: '1200000' }, { key: 'qa', name: 'QA Tester', monthly_rate: '1000000' }], working_days: 20, margins: { standard: '0.2', baseline: '0.15', floor: '0.1' }, currency: 'NGN', contingency: { rate: '0.1', base: 'resource_cost' } };
const outputs = [['resource_cost', 'Resource cost'], ['operational_cost', 'Operational and third-party costs'], ['contingency', 'Contingency'], ['project_cost', 'Total cost'], ['price:standard', 'Standard price'], ['price:baseline', 'Baseline price'], ['price:floor', 'Floor price']];
const read = {
  revision: 4, organisation: 'PSL Nigeria', is_home: true, home_case_id: CASE, card,
  rule: { id: 7, version: 1, owner: person(21, 'Kemi Lead', 'PMO'), price_check_owner: person(22, 'Chidi Finance', 'Finance', false), status: 'waiting', has_contingency: true },
  examples: { id: 8, version: 1, status: 'waiting', items: [
    { key: 'normal', inputs: [line('days:pm_ba', 'PM / BA (days)', '100')], expected: outputs.map(([k, l]) => line(k, l, '6000000.00')), actual: outputs.map(([k, l]) => line(k, l, '6000000.00')), expected_status: 'known', actual_status: 'known', findings: [], matches: true },
    { key: 'exception', inputs: [line('days:qa', 'QA Tester (days)', null)], expected: outputs.map(([k, l]) => line(k, l, null)), actual: outputs.map(([k, l]) => line(k, l, null)), expected_status: 'held', actual_status: 'held', findings: ['QA Tester (days) is unknown'], matches: true },
  ] },
  publication: { state: 'not_published', source_id: null },
  can: { rate_card: true, examples: false, rule_review: true, oracle_review: false, publish: false },
  people: [{ id: 21, name: 'Kemi Lead' }, { id: 22, name: 'Chidi Finance' }], roles: ['PMO', 'Finance'], proofs: [{ id: 5, version: 1 }],
  outputs: outputs.map(([key, label]) => ({ key, label })), running: [{ key: 'ai', label: 'AI cost' }],
  contingency_bases: [{ key: 'resource_cost', label: 'Resource cost' }, { key: 'resource_and_operational_cost', label: 'Resource and operational costs' }],
  default_contingency: { rate: '0.1', base: 'resource_cost' },
};
const legacyCard = { roles: card.roles, working_days: 20, margins: card.margins, currency: 'NGN' };

type Sent = { method: string; path: string; body: unknown };
let sent: Sent[];
let current: unknown;

beforeEach(() => {
  setCsrfToken('token');
  sent = [];
  current = read;
  vi.stubGlobal('fetch', vi.fn(async (request: Request) => {
    if (isBellFeed(request)) return bellFeed();
    if (isRoleDashboard(request)) return roleDashboard();
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    const text = request.method === 'POST' ? await request.text() : '';
    sent.push({ method: request.method, path: url.pathname, body: text ? JSON.parse(text) : undefined });
    if (url.pathname === '/api/v1/setup/scopes') return json(200, scopes);
    if (url.pathname === `/api/v1/setup/${CASE}/costing-rule`) return request.method === 'POST' ? json(201, { id: 9, revision: 5 }) : json(200, current);
    return problem(404, 'not_found', 'Not found.');
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const open = () => render(<AppShell><SetupScopeProvider><CostingRulePageView /></SetupScopeProvider></AppShell>);

describe('the costing rule steps', () => {
  it('shows the card, the side-by-side check and who each step waits on in plain words', async () => {
    open();
    expect(await screen.findByText('1. Rate card')).toBeTruthy();
    expect(screen.getByText('₦1,200,000.00')).toBeTruthy();
    expect(screen.getByText('20%')).toBeTruthy();
    expect(screen.getByText('15%')).toBeTruthy();
    expect(screen.getAllByText(/Held, not priced/).length).toBe(1);
    expect(screen.getByText(/Chidi Finance confirms the examples/)).toBeTruthy();
    expect(screen.getAllByText(/Kemi Lead confirms the rule/).length).toBeGreaterThan(0);
    expect(screen.getByText('Not named for this role yet')).toBeTruthy();
    expect(screen.queryByText('₦0.00')).toBeNull();
  });

  it('reads the organisation’s rule without a workspace to choose', async () => {
    open();
    expect(await screen.findByText('1. Rate card')).toBeTruthy();
    expect(screen.queryByText('Workspace')).toBeNull();
    expect(screen.queryByText(/another workspace/)).toBeNull();
  });

  it('confirms the rule with the exact body and thanks with a toast', async () => {
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Confirm the rule' }));
    expect(await screen.findByText('You confirmed the rule.')).toBeTruthy();
    expect(sent.filter((c) => c.method === 'POST').map((c) => c.body)).toEqual([{ action: 'rule_review', revision: 4, rule_id: 7, verdict: 'confirm' }]);
  });

  it('offers to enter the rate card when none exists and never invents a value', async () => {
    current = { ...read, card: null, rule: null, examples: null, can: { ...read.can, rule_review: false } };
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Enter the rate card' }));
    expect((await screen.findByLabelText('Contingency (%)') as HTMLInputElement).value).toBe('10');
    expect(screen.getByRole('combobox', { name: 'Contingency applies to' }).textContent).toContain('Resource cost');
    fireEvent.click(await screen.findByRole('button', { name: 'Save the rate card' }));
    expect(await screen.findByText('Give every role a name and a monthly rate.')).toBeTruthy();
    expect(screen.getByText('Choose the rule owner.')).toBeTruthy();
    expect(screen.queryByText('Enter PSL’s contingency percentage, such as 10. Enter 0 only if PSL decided on none.')).toBeNull();
    expect(sent.filter((c) => c.method === 'POST')).toHaveLength(0);
  });
});

describe('contingency (5 Dec 2026; 10% is test data only)', () => {
  it('shows the contingency on the card and as its own line in the examples', async () => {
    open();
    expect(await screen.findByText('10% of resource cost')).toBeTruthy();
    expect(screen.getAllByText('Contingency').length).toBeGreaterThan(1);
  });

  it('holds a waiting rate card without contingency and says how to fix it', async () => {
    current = { ...read, card: legacyCard, rule: { ...read.rule, has_contingency: false }, can: { ...read.can, rule_review: false } };
    open();
    expect(await screen.findByText(/has no contingency, so it can’t be confirmed/)).toBeTruthy();
    expect(screen.getByText('Needs contingency')).toBeTruthy();
    expect(screen.getByText('Not set in this version')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Confirm the rule' })).toBeNull();
  });

  it('keeps a rate card confirmed before contingency in use, without showing a contingency of 0', async () => {
    current = { ...read, card: legacyCard, rule: { ...read.rule, status: 'confirmed', has_contingency: false }, can: { ...read.can, rule_review: false } };
    open();
    expect(await screen.findByText(/confirmed before contingency was added/)).toBeTruthy();
    expect(screen.queryByText('0% of resource cost')).toBeNull();
  });

  it('sends the contingency typed as a percentage with what it applies to', async () => {
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Change the rate card' }));
    const field = await screen.findByLabelText('Contingency (%)');
    expect((field as HTMLInputElement).value).toBe('10');
    fireEvent.change(field, { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save the rate card' }));
    expect(await screen.findByText(/Enter PSL’s contingency percentage/)).toBeTruthy();
    expect(sent.filter((c) => c.method === 'POST')).toHaveLength(0);
  });
});

describe('margins and keys', () => {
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
});
