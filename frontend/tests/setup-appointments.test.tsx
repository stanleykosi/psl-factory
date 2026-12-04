// @vitest-environment jsdom
// Setup "Who does what": the appointments read as roles and people, the changes sent as one draft with the proof, and the refusals,
// with the network stubbed by answers in the live shapes.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import type { AppointmentsRead } from '@/features/setup/api';
import { addProblem, byRole, currentRows, draftBody, hasOwnerWindow, nameOf, NOT_LISTED, ONE_ROLE } from '@/features/setup/appointments';
import { AppointmentsPageView } from '@/features/setup/AppointmentsView';
import { SetupScopeProvider } from '@/features/setup/SetupScope';
import { AppShell } from '@/shell/AppShell';

import { bellFeed, isBellFeed, isRoleDashboard, roleDashboard } from './bell-feed';

vi.mock('next/navigation', () => ({
  usePathname: () => '/setup/who-does-what',
  useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => new URLSearchParams(''),
}));

const me = JSON.parse(readFileSync(join(__dirname, '../mock/fixtures/me.admin.json'), 'utf8'));
const CASE = '11111111-1111-4111-8111-111111111111';
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const scopes = { organisations: ['PSL Nigeria'], workspaces: [{ case_id: CASE, organisation: 'PSL Nigeria', name: 'PSL organisation', revision: 4, can_configure: true, rules_url: '', policy_scopes_url: '' }],
  organisation_policies: [{ organisation: 'PSL Nigeria', component: 'D05', case_id: CASE, configuration_id: 1, scope_id: 2, policy_scopes_url: '' }], organisation_policies_limited: false, next_page: null };

const read = (patch: Partial<AppointmentsRead> = {}): AppointmentsRead => ({
  case_revision: 4, latest_id: 50, active_id: 50, can_draft: true, proofs: [41], next_page: null,
  people: [{ id: 21, label: 'Kemi Lead' }, { id: 22, label: 'Chidi Finance' }, { id: 23, label: 'Ada Chief' }],
  appointments: [{ user_id: 21, name: 'Person 21', roles: ['PMO Lead'], eligibility: 'single_role' }], ...patch,
});

type Sent = { method: string; path: string; body: unknown };
let sent: Sent[];
let appointments: AppointmentsRead;
let answer: (call: Sent) => Response | undefined;

beforeEach(() => {
  setCsrfToken('token');
  sent = [];
  appointments = read();
  answer = () => undefined;
  vi.stubGlobal('fetch', vi.fn(async (request: Request) => {
    if (isBellFeed(request)) return bellFeed();
    if (isRoleDashboard(request)) return roleDashboard();
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    const text = request.method === 'POST' ? await request.text() : '';
    const call: Sent = { method: request.method, path: url.pathname, body: text ? JSON.parse(text) : undefined };
    sent.push(call);
    const custom = answer(call);
    if (custom) return custom;
    if (call.path === '/api/v1/setup/scopes') return json(200, scopes);
    if (call.path === `/api/v1/setup/${CASE}/decision-appointments`) {
      return call.method === 'POST' ? json(201, { id: 60, component: 'D05.role_principal_assignments', version: 2, state_id: 9, state: 'draft', actions: ['validated'] }) : json(200, appointments);
    }
    return json(404, { code: 'not_found', message: 'Not found.' });
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const choose = async (label: string, option: string) => {
  fireEvent.click(await screen.findByRole('combobox', { name: label }));
  fireEvent.click(await screen.findByRole('option', { name: new RegExp(option) }));
};
const posts = () => sent.filter((c) => c.method === 'POST');
const open = () => render(<AppShell><SetupScopeProvider><AppointmentsPageView /></SetupScopeProvider></AppShell>);

describe('the pure rows', () => {
  it('turn appointments into one row per person and role, drop a role it does not know, and say a missing name is not listed', () => {
    const rows = currentRows(read({ appointments: [{ user_id: 21, name: 'Person 21', roles: ['PMO Lead'], eligibility: 'single_role' }, { user_id: 22, name: 'Person 22', roles: ['Mystery'], eligibility: 'single_role' }] }));
    expect(rows).toEqual([{ userId: 21, role: 'PMO Lead', origin: 'current' }]);
    expect(byRole(rows).map((g) => g.role)).toEqual(['PMO Lead']);
    expect(nameOf(read().people, 99)).toBe(NOT_LISTED);
  });

  it('refuse a second role for one person and know an owner window', () => {
    const rows = currentRows(read());
    expect(addProblem(rows, 21, 'Finance')).toBe(ONE_ROLE);
    expect(addProblem(rows, 22, 'Finance')).toBeNull();
    expect(hasOwnerWindow(read())).toBe(false);
    expect(hasOwnerWindow(read({ appointments: [{ user_id: 21, name: 'Person 21', roles: ['PMO Lead', 'Finance'], eligibility: 'explicit_current' }] }))).toBe(true);
  });

  it('build the whole list as the draft, effective from the start of the day in Lagos', () => {
    const body = draftBody([{ userId: 21, role: 'PMO Lead', origin: 'current' }], { revision: 4, latest: 50, evidence: 41, effective: '2026-12-05' });
    expect(body).toEqual({ case_revision: 4, latest_id: 50, assignments: [{ user_id: 21, role: 'PMO Lead' }], evidence_id: 41, effective_from: '2026-12-05T00:00:00+01:00' });
  });
});

describe('the Who does what screen', () => {
  it('lists each role with its people', async () => {
    open();
    expect(await screen.findByText('PMO Lead')).toBeTruthy();
    expect(screen.getAllByText('Kemi Lead').length).toBeGreaterThan(0);
    expect(screen.getByRole('button', { name: 'Remove Kemi Lead' })).toBeTruthy();
  });

  it('adds a person and sends the whole list with the chosen proof, then points to Rules', async () => {
    open();
    await screen.findByText('PMO Lead');
    await choose('Role', 'Finance');
    await choose('Person', 'Chidi Finance');
    fireEvent.click(screen.getByRole('button', { name: 'Add to the list' }));
    expect(await screen.findByText(/Chidi Finance \(to add\)/)).toBeTruthy();
    await choose('Proof', 'Recorded decision 41');
    fireEvent.click(screen.getByRole('button', { name: 'Save as draft' }));
    expect(await screen.findByText('Waiting for review')).toBeTruthy();
    expect(posts()).toHaveLength(1);
    expect(posts()[0].body).toMatchObject({ case_revision: 4, latest_id: 50, evidence_id: 41,
      assignments: [{ user_id: 21, role: 'PMO Lead' }, { user_id: 22, role: 'Finance' }] });
    expect(screen.getByRole('link', { name: 'Review it in Rules' }).getAttribute('href')).toBe('/setup/rules');
    expect(screen.queryByRole('status', { name: /success/i })).toBeNull();
  });

  it('refuses a second role for the same person before sending anything', async () => {
    open();
    await screen.findByText('PMO Lead');
    await choose('Role', 'Finance');
    await choose('Person', 'Kemi Lead');
    fireEvent.click(screen.getByRole('button', { name: 'Add to the list' }));
    expect(await screen.findByText(/One role per person here/)).toBeTruthy();
    expect(posts()).toHaveLength(0);
  });

  it('shows the server’s refusal and keeps the list', async () => {
    answer = (c) => (c.method === 'POST' ? json(409, { code: 'stale_version', message: 'Reload the latest appointment proposal before drafting another version.' }) : undefined);
    open();
    await screen.findByText('PMO Lead');
    fireEvent.click(screen.getByRole('button', { name: 'Remove Kemi Lead' }));
    await choose('Role', 'CEO');
    await choose('Person', 'Ada Chief');
    fireEvent.click(screen.getByRole('button', { name: 'Add to the list' }));
    await choose('Proof', 'Recorded decision 41');
    fireEvent.click(screen.getByRole('button', { name: 'Save as draft' }));
    expect(await screen.findByText(/Reload the latest appointment proposal/)).toBeTruthy();
    expect(screen.getByText(/Ada Chief \(to add\)/)).toBeTruthy();
  });

  it('lets someone without permission read the list but not change it', async () => {
    appointments = read({ can_draft: false, people: [], proofs: [] });
    open();
    await screen.findByText('PMO Lead');
    expect(screen.getByText('Person 21')).toBeTruthy();   // read-only viewers still see who is named
    expect(screen.queryByText('Person not listed')).toBeNull();
    expect(screen.getAllByText('You don’t have permission to change this setting.').length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: 'Save as draft' })).toBeNull();
    await waitFor(() => expect(posts()).toHaveLength(0));
  });
});
