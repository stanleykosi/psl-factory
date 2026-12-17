// @vitest-environment jsdom
// Setup, business units (design engineer decision, 15 Dec 2026): the units in force, "Not connected yet" for a unit with no line, the
// administrator's change form and its checks, and a person who is not an administrator, with the network stubbed by answers in the live shape.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { BusinessUnitsPageView } from '@/features/setup/business-units/BusinessUnitsView';
import { SETUP_TABS, tabsFor } from '@/features/setup/SetupFrame';
import { SetupScopeProvider } from '@/features/setup/SetupScope';
import { AppShell } from '@/shell/AppShell';

import { bellFeed, isBellFeed, isRoleDashboard, roleDashboard } from './bell-feed';

vi.mock('next/navigation', () => ({
  usePathname: () => '/setup/business-units',
  useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => new URLSearchParams(''),
}));

const me = JSON.parse(readFileSync(join(__dirname, '../mock/fixtures/me.admin.json'), 'utf8'));
const CASE = '11111111-1111-4111-8111-111111111111';
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

const scopes = { organisations: ['PSL Nigeria'], organisation_homes: [{ organisation: 'PSL Nigeria', case_id: CASE }], workspaces: [{ case_id: CASE, organisation: 'PSL Nigeria', name: 'PSL organisation', revision: 4, can_configure: true, rules_url: '', policy_scopes_url: '' }],
  organisation_policies: [], organisation_policies_limited: false, next_page: null };
const lines = [{ key: 'pm-projects', title: 'PM projects', connected: true }, { key: 'baas', title: 'BaaS', connected: false }, { key: 'subscriptions', title: 'Product subscriptions', connected: false }];
const saas = { name: 'SaaS', line: 'pm-projects', line_title: 'PM projects', connected: true };
const studio = { name: 'Studio', line: null, line_title: null, connected: false };
const read = { organisation: 'psl', version: 2, confirmed: true, units: [saas, studio], lines, set_by: 'Ada Admin', set_at: '2026-12-15T09:00:00Z', can_edit: true, max_units: 12,
  history: [{ version: 2, set_by: 'Ada Admin', set_at: '2026-12-15T09:00:00Z', units: ['SaaS', 'Studio'] }, { version: 1, set_by: null, set_at: '2026-12-14T09:00:00Z', units: ['SaaS'] }] };

type Sent = { method: string; body: unknown };
let sent: Sent[];
let current: unknown;
let answer: Response | null;

beforeEach(() => {
  setCsrfToken('token');
  sent = [];
  current = read;
  answer = null;
  vi.stubGlobal('fetch', vi.fn(async (request: Request) => {
    if (isBellFeed(request)) return bellFeed();
    if (isRoleDashboard(request)) return roleDashboard();
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/setup/scopes') return json(200, scopes);
    if (url.pathname === `/api/v1/setup/${CASE}/business-units`) {
      if (request.method === 'POST') {
        sent.push({ method: 'POST', body: JSON.parse(await request.text()) });
        return answer ?? json(201, current);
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

const open = () => render(<AppShell><SetupScopeProvider><BusinessUnitsPageView /></SetupScopeProvider></AppShell>);

describe('the business units setting', () => {
  it('is a Setup tab for an administrator and not for a team lead who is not one', () => {
    expect(SETUP_TABS.map((t) => t.key)).toContain('business-units');
    expect(tabsFor({ positions: [{ role: 'admin', mode: 'lead' }] } as never).map((t) => t.key)).toContain('business-units');
    expect(tabsFor({ positions: [{ role: 'finance-lead', mode: 'lead' }] } as never).map((t) => t.key)).not.toContain('business-units');
  });

  it('shows SaaS connected to the PM projects and a unit with no line as Not connected yet, with no figure', async () => {
    open();
    const list = await screen.findByRole('list', { name: 'Business units in force' });
    expect(within(list).getByText('SaaS')).toBeTruthy();
    expect(within(list).getByText('Connected to PM projects')).toBeTruthy();
    expect(within(list).getByText('Studio')).toBeTruthy();
    expect(within(list).getByText('Not connected yet')).toBeTruthy();
    expect(screen.getAllByText('Version 2').length).toBeGreaterThan(0);
    expect(within(list).queryByText(/₦|\b0\b/)).toBeNull();
    expect(screen.getByRole('list', { name: 'Versions so far' })).toBeTruthy();
  });

  it('says plainly when nobody has confirmed the default yet', async () => {
    current = { ...read, version: null, confirmed: false, units: [saas], set_by: null, set_at: null, history: [] };
    open();
    expect(await screen.findByText('Not yet confirmed')).toBeTruthy();
    expect(screen.getByText(/the Business-unit report says “PSL to confirm” for the number of units/)).toBeTruthy();
  });

  it('refuses a blank name and a repeated name before sending anything', async () => {
    open();
    const names = await screen.findAllByRole('textbox', { name: /Unit name/ });
    fireEvent.change(names[1], { target: { value: '   ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save the business units' }));
    expect(await screen.findByText('Give every unit a name.')).toBeTruthy();
    fireEvent.change(names[1], { target: { value: 'saas' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save the business units' }));
    expect(await screen.findByText('Each unit name must be different.')).toBeTruthy();
    expect(sent).toEqual([]);
  });

  it('adds a unit and saves the whole list against the version it was looking at', async () => {
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Add a unit' }));
    const names = screen.getAllByRole('textbox', { name: /Unit name/ });
    fireEvent.change(names[2], { target: { value: '  Product   plans ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save the business units' }));
    expect(await screen.findByText('Business units saved.')).toBeTruthy();
    expect(sent).toEqual([{ method: 'POST', body: { version: 2, units: [{ name: 'SaaS', line: 'pm-projects' }, { name: 'Studio', line: null }, { name: 'Product plans', line: null }] } }]);
  });

  it('shows the server’s refusal when the units changed meanwhile', async () => {
    answer = json(409, { code: 'stale_version', message: 'The business units changed while you were editing. Reload and try again.' });
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Save the business units' }));
    expect(await screen.findByText(/changed while you were editing/)).toBeTruthy();
  });

  it('draws no form for a person who is not an administrator', async () => {
    current = { ...read, can_edit: false };
    open();
    expect(await screen.findByText('Only an administrator can change the business units.')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Save the business units' })).toBeNull();
    expect(screen.queryByRole('textbox', { name: /Unit name/ })).toBeNull();
  });
});
