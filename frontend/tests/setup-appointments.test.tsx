// @vitest-environment jsdom
// Setup "Who does what": the appointments read as roles and people, the changes sent as one draft with the proof, and the refusals,
// with the network stubbed by answers in the live shapes.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import type { AppointmentsRead } from '@/features/setup/api';
import { addProblem, byRole, currentRows, currentWindows, defaultWindow, draftBody, nameOf, NOT_CURRENT, NOT_LISTED } from '@/features/setup/appointments';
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

const FROM = '2026-12-01T00:00:00+01:00';
const UNTIL = '2027-12-04T23:59:59+01:00';
const two = (state = 'explicit_current'): AppointmentsRead => read({ appointments: [{ user_id: 21, name: 'Person 21', roles: ['PMO Lead', 'Head of PMO'], eligibility: state, valid_from: FROM, valid_until: UNTIL }] });
const read = (patch: Partial<AppointmentsRead> = {}): AppointmentsRead => ({
  case_revision: 4, latest_id: 50, active_id: 50, can_draft: true, proofs: [41], next_page: null, from_staff: [],
  people: [{ id: 21, label: 'Kemi Lead' }, { id: 22, label: 'Chidi Finance' }, { id: 23, label: 'Ada Chief' }],
  appointments: [{ user_id: 21, name: 'Person 21', roles: ['PMO Lead'], eligibility: 'single_role', valid_from: null, valid_until: null }], ...patch,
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
    const rows = currentRows(read({ appointments: [{ user_id: 21, name: 'Person 21', roles: ['PMO Lead'], eligibility: 'single_role', valid_from: null, valid_until: null }, { user_id: 22, name: 'Person 22', roles: ['Mystery'], eligibility: 'single_role', valid_from: null, valid_until: null }] }));
    expect(rows).toEqual([{ userId: 21, role: 'PMO Lead', origin: 'current' }]);
    expect(byRole(rows).map((g) => g.role)).toEqual(['Head of PMO']);   // PMO Lead sits under Head of PMO (PMO Lead)
    expect(nameOf(read().people, 99)).toBe(NOT_LISTED);
  });

  it('allow a second role for one person but not the same role twice, and read a stored window', () => {
    const rows = currentRows(read());
    expect(addProblem(rows, 21, 'Finance')).toBeNull();
    expect(addProblem(currentRows(two()), 21, 'Head of PMO')).toBe('They already hold this role.');
    expect(currentWindows(read())).toEqual({});
    expect(currentWindows(two())[21]).toMatchObject({ from: '2026-12-01', until: '2027-12-04' });
    expect(defaultWindow(new Date('2026-12-04T10:00:00Z'))).toEqual({ from: '2026-12-04', until: '2027-12-04' });
    expect(defaultWindow(new Date('2028-02-29T10:00:00Z')).until).toBe('2029-02-28');
  });

  it('build the whole list as the draft, effective from the start of the day in Lagos', () => {
    const body = draftBody([{ userId: 21, role: 'PMO Lead', origin: 'current' }], { revision: 4, latest: 50, evidence: 41, effective: '2026-12-05' });
    expect(body).toEqual({ case_revision: 4, latest_id: 50, assignments: [{ user_id: 21, role: 'PMO Lead' }], evidence_id: 41, effective_from: '2026-12-05T00:00:00+01:00' });
  });
});

describe('the Who does what screen', () => {
  it('lists each role with its people', async () => {
    open();
    expect(await screen.findByText('Head of PMO (PMO Lead)')).toBeTruthy();
    expect(screen.getAllByText('Kemi Lead').length).toBeGreaterThan(0);
    expect(screen.getByRole('button', { name: 'Remove Kemi Lead' })).toBeTruthy();
  });

  it('adds a person and sends the whole list with the chosen proof, then points to Rules', async () => {
    open();
    await screen.findByText('Head of PMO (PMO Lead)');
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

  it('sends a person with two roles as dual-role rows with the identical window, and back to one role as a single row', async () => {
    open();
    await screen.findByText('Head of PMO (PMO Lead)');
    await choose('Role', 'Finance');
    await choose('Person', 'Kemi Lead');
    fireEvent.click(screen.getByRole('button', { name: 'Add to the list' }));
    expect(await screen.findByText('Holds more than one role')).toBeTruthy();
    expect(screen.getByText(/Kemi Lead · PMO Lead and Finance · until/)).toBeTruthy();
    await choose('Proof', 'Recorded decision 41');
    fireEvent.click(screen.getByRole('button', { name: 'Save as draft' }));
    expect(await screen.findByText('Waiting for review')).toBeTruthy();
    const rows = (posts()[0].body as { assignments: { role: string; eligibility: { roles: string[]; valid_from: string; valid_until: string } }[] }).assignments;
    expect(rows.map((r) => r.role)).toEqual(['PMO Lead', 'Finance']);
    expect(rows[0].eligibility.roles).toEqual(['Finance', 'PMO Lead']);
    expect(rows[1].eligibility).toEqual(rows[0].eligibility);
    expect(rows[0].eligibility.valid_from).toMatch(/T00:00:00\+01:00$/);
    expect(rows[0].eligibility.valid_until).toMatch(/T23:59:59\+01:00$/);
    expect(Number(rows[0].eligibility.valid_until.slice(0, 4)) - Number(rows[0].eligibility.valid_from.slice(0, 4))).toBe(1);
  });

  it('keeps an existing two-role person editable with their window unchanged, and says when it is not current', async () => {
    appointments = two('eligibility_window_not_current');
    open();
    expect(await screen.findByText(/Kemi Lead · PMO Lead and Head of PMO · until 4 Dec 2027/)).toBeTruthy();
    expect(screen.getByText(NOT_CURRENT)).toBeTruthy();
    expect((screen.getAllByRole('button', { name: 'Remove Kemi Lead' })[0] as HTMLButtonElement).disabled).toBe(false);
    await choose('Role', 'Finance');
    await choose('Person', 'Chidi Finance');
    fireEvent.click(screen.getByRole('button', { name: 'Add to the list' }));
    await choose('Proof', 'Recorded decision 41');
    fireEvent.click(screen.getByRole('button', { name: 'Save as draft' }));
    expect(await screen.findByText('Waiting for review')).toBeTruthy();
    const eligibility = { roles: ['Head of PMO', 'PMO Lead'], valid_from: FROM, valid_until: UNTIL };
    expect((posts()[0].body as { assignments: unknown[] }).assignments).toEqual([
      { user_id: 21, role: 'PMO Lead', eligibility }, { user_id: 21, role: 'Head of PMO', eligibility }, { user_id: 22, role: 'Finance' }]);
  });

  it('sends a person back to one role as a single row', async () => {
    appointments = read({ appointments: [{ user_id: 21, name: 'Person 21', roles: ['PM', 'Finance'], eligibility: 'explicit_current', valid_from: FROM, valid_until: UNTIL }] });
    open();
    await screen.findByText(/until 4 Dec 2027/);
    const finance = screen.getAllByRole('row').find((r) => r.textContent?.startsWith('Finance'));
    fireEvent.click(within(finance as HTMLElement).getByRole('button', { name: 'Remove Kemi Lead' }));
    await choose('Proof', 'Recorded decision 41');
    fireEvent.click(screen.getByRole('button', { name: 'Save as draft' }));
    expect(await screen.findByText('Waiting for review')).toBeTruthy();
    expect((posts()[0].body as { assignments: unknown[] }).assignments).toEqual([{ user_id: 21, role: 'PM' }]);
  });

  it('shows the rows staff roles give read-only, never sends them, and saves an empty exceptions list', async () => {
    appointments = read({
      appointments: [{ user_id: 21, name: 'Kemi Lead', roles: ['PMO Lead', 'Head of PMO'], eligibility: 'explicit_current', valid_from: FROM, valid_until: UNTIL },
        { user_id: 22, name: 'Chidi Finance', roles: ['Finance'], eligibility: 'single_role', valid_from: null, valid_until: null },
        { user_id: 23, name: 'Ada Chief', roles: ['PM'], eligibility: 'single_role', valid_from: null, valid_until: null }],
      from_staff: [{ user_id: 21, name: 'Kemi Lead', role: 'PMO Lead', staff_role: 'PMO Lead' }, { user_id: 21, name: 'Kemi Lead', role: 'Head of PMO', staff_role: 'PMO Lead' },
        { user_id: 22, name: 'Chidi Finance', role: 'Finance', staff_role: 'Finance Lead' }],
    });
    open();
    const staff = await screen.findByRole('table', { name: 'From staff roles' });
    expect(within(staff).getByText('Head of PMO (PMO Lead)')).toBeTruthy();
    expect(within(staff).getAllByText('Kemi Lead')).toHaveLength(1);   // shown once for the one role
    expect(within(staff).getByText('Finance Lead')).toBeTruthy();
    expect(within(staff).queryByRole('button')).toBeNull();
    const exceptions = screen.getByRole('table', { name: 'Exceptions' });
    expect(within(exceptions).getByText('PM')).toBeTruthy();
    expect(within(exceptions).queryByText('Kemi Lead')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Remove Ada Chief' }));
    await choose('Proof', 'Recorded decision 41');
    fireEvent.click(screen.getByRole('button', { name: 'Save as draft' }));
    expect(await screen.findByText('Waiting for review')).toBeTruthy();
    expect((posts()[0].body as { assignments: unknown[] }).assignments).toEqual([]);
  });

  it('offers Head of PMO once and names both roles with one window when it is chosen', async () => {
    appointments = read({ appointments: [] , active_id: null });
    open();
    await screen.findByText('No exceptions.');
    fireEvent.click(await screen.findByRole('combobox', { name: 'Role' }));
    expect(screen.getAllByRole('option', { name: 'Head of PMO (PMO Lead)' })).toHaveLength(1);
    expect(screen.queryByRole('option', { name: 'PMO Lead' })).toBeNull();
    fireEvent.click(screen.getByRole('option', { name: 'Head of PMO (PMO Lead)' }));
    await choose('Person', 'Chidi Finance');
    fireEvent.click(screen.getByRole('button', { name: 'Add to the list' }));
    await choose('Proof', 'Recorded decision 41');
    fireEvent.click(screen.getByRole('button', { name: 'Save as draft' }));
    expect(await screen.findByText('Waiting for review')).toBeTruthy();
    const rows = (posts()[0].body as { assignments: { user_id: number; role: string; eligibility?: { roles: string[] } }[] }).assignments;
    expect(rows.map((r) => [r.user_id, r.role])).toEqual([[22, 'PMO Lead'], [22, 'Head of PMO']]);
    expect(rows[0].eligibility?.roles).toEqual(['Head of PMO', 'PMO Lead']);
  });

  it('shows the server’s refusal and keeps the list', async () => {
    answer = (c) => (c.method === 'POST' ? json(409, { code: 'stale_version', message: 'Reload the latest appointment proposal before drafting another version.' }) : undefined);
    open();
    await screen.findByText('Head of PMO (PMO Lead)');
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
    await screen.findByText('Head of PMO (PMO Lead)');
    expect(screen.getByText('Person 21')).toBeTruthy();   // read-only viewers still see who is named
    expect(screen.queryByText('Person not listed')).toBeNull();
    expect(screen.getAllByText('You don’t have permission to change this setting.').length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: 'Save as draft' })).toBeNull();
    await waitFor(() => expect(posts()).toHaveLength(0));
  });
});
