// @vitest-environment jsdom
// F-76: staff accounts, read-only. The views run in the app frame with the network stubbed by the live-shaped staff mock.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { MAX_SEARCH, personIdFrom, rosterQuery } from '@/features/setup/staff/api';
import { PersonPageView } from '@/features/setup/staff/PersonView';
import { StaffPageView } from '@/features/setup/staff/StaffView';
import { deactivatedText, inviteSent, inviteState, lastSignedIn, peopleCount } from '@/features/setup/staff/words';
import { AppShell } from '@/shell/AppShell';

// @ts-expect-error plain ESM module without type declarations
import { staffLive } from '../mock/staff.mjs';
import { bellFeed, isBellFeed, isRoleDashboard, roleDashboard } from './bell-feed';

vi.mock('next/navigation', () => ({
  usePathname: () => '/setup/staff',
  useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => new URLSearchParams(''),
}));

const me = JSON.parse(readFileSync(join(__dirname, '../mock/fixtures/me.admin.json'), 'utf8'));
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const NOW = new Date('2026-11-23T12:00:00Z');

type Call = { method: string; path: string; search: string; body?: string };
let calls: Call[];
let scenario: string | undefined;
let override: (call: Call) => Response | undefined;
const staffCalls = () => calls.filter((c) => c.path.startsWith('/api/v1/staff'));

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'], now: NOW });
  calls = [];
  scenario = undefined;
  override = () => undefined;
  vi.stubGlobal(
    'fetch',
    vi.fn(async (request: Request) => {
      if (isBellFeed(request)) return bellFeed();
      if (isRoleDashboard(request)) return roleDashboard();
      const url = new URL(request.url);
      if (url.pathname === '/api/v1/me') return json(200, me);
      const call: Call = { method: request.method, path: url.pathname, search: url.search,
        body: request.method === 'POST' ? await request.clone().text() : undefined };
      calls.push(call);
      const [status, body] = staffLive({ method: request.method.toLowerCase(), url, scenario, persona: 'admin' });
      return override(call) ?? json(status, body);
    }),
  );
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const list = () => render(<AppShell><StaffPageView /></AppShell>);
const person = (id: string) => render(<AppShell><PersonPageView personId={id} /></AppShell>);
const rowOf = (name: string) => screen.getByRole('row', { name: new RegExp(name) });
// The people table only (the invited people have their own table since 4 Dec 2026).
const peopleRows = () => within(screen.getByRole('table', { name: 'Staff accounts' })).getAllByRole('row');
const ready = () => screen.findByRole('heading', { name: 'Staff accounts' });

describe('the staff list', () => {
  it('shows one row per person from the read, with account state, last sign-in and the served count', async () => {
    list();
    await ready();
    expect(screen.getByText('31 people')).toBeTruthy();
    expect(peopleRows()).toHaveLength(26); // header + 25
    const ada = rowOf('Ada Okafor');
    expect(within(ada).getByText('ada.okafor@psl.example')).toBeTruthy();
    expect(within(ada).getByText('Finance Lead')).toBeTruthy();
    expect(within(ada).getByText('ACTIVE')).toBeTruthy();
    expect(within(ada).getByText('Today 11:44')).toBeTruthy();
    expect(within(ada).getByRole('link', { name: 'Ada Okafor' }).getAttribute('href')).toBe('/setup/staff/11');
    expect(within(rowOf('Ife Johnson')).getByText('DEACTIVATED 30 Oct')).toBeTruthy();
    expect(within(rowOf('Kunle Bakare')).getByText('Never signed in')).toBeTruthy();
    expect(screen.getByText('26')).toBeTruthy(); // invitations_total beside the invited group
  });

  it('reads a deactivated person with no date as DEACTIVATED alone, and a null sign-in as never', async () => {
    list();
    await ready();
    fireEvent.click(screen.getAllByRole('button', { name: 'Show more' })[0]);
    const row = await waitFor(() => rowOf('Queen Ibe'));
    expect(within(row).getByText('DEACTIVATED')).toBeTruthy();
    expect(within(row).getByText('Never signed in')).toBeTruthy();
    expect(within(row).queryByText(/1970|0$/)).toBeNull();
  });

  it('says each invitation differently, with the expiry from expires_at and the age from created_at', async () => {
    list();
    await ready();
    const group = screen.getByRole('region', { name: /Invited, not set up/ });
    const sola = within(group).getByText('Sola Martins').closest('tr') as HTMLElement;
    expect(within(sola).getByText('Invite sent 2 days ago')).toBeTruthy();
    expect(within(sola).getByText('Expires 26 Nov 2026')).toBeTruthy();
    const second = within(group).getByText('Invitee 02').closest('tr') as HTMLElement;
    expect(within(second).getByText(/^Expired/)).toBeTruthy();
    expect(within(group).getByText('Accepted')).toBeTruthy();
    expect(within(sola).getByText('Waiting to join')).toBeTruthy();
    expect(within(second).getByText('Link expired')).toBeTruthy();
    expect(within(group).getByText('Joined')).toBeTruthy();
    expect(within(group).getByText('Replaced by a newer invitation')).toBeTruthy();
    expect(within(group).getAllByText(/^Expires /).length).toBeGreaterThan(0);
  });

  it('appends on Show more by each group own counter and keeps the totals', async () => {
    list();
    await ready();
    const [peopleMore] = screen.getAllByRole('button', { name: 'Show more' });
    fireEvent.click(peopleMore);
    await waitFor(() => expect(peopleRows()).toHaveLength(32));
    expect(screen.getByText('31 people')).toBeTruthy();
    expect(staffCalls().at(-1)?.search).toBe('?page=2');
    fireEvent.click(screen.getByRole('button', { name: 'Show more' }));
    await waitFor(() => expect(screen.getByText('Invitee 26')).toBeTruthy());
    expect(staffCalls().at(-1)?.search).toBe('?invitations_page=2');
    expect(screen.queryByRole('button', { name: 'Show more' })).toBeNull();
    expect(screen.getByText('26')).toBeTruthy();
  });

  it('keeps the rows and offers a retry when Show more fails', async () => {
    list();
    await ready();
    override = (call) => (call.search === '?page=2' ? json(503, { code: 'unavailable', message: 'x' }) : undefined);
    fireEvent.click(screen.getAllByRole('button', { name: 'Show more' })[0]);
    expect(await screen.findByText(/We couldn’t load more people/)).toBeTruthy();
    expect(peopleRows()).toHaveLength(26);
    override = () => undefined;
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(peopleRows()).toHaveLength(32));
  });

  it('sends the trimmed search, then the status, and starts from the first page again', async () => {
    list();
    await ready();
    fireEvent.click(screen.getAllByRole('button', { name: 'Show more' })[0]);
    await waitFor(() => expect(peopleRows()).toHaveLength(32));
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search staff' }), { target: { value: '  ada  ' } });
    await waitFor(() => expect(staffCalls().at(-1)?.search).toBe('?q=ada'));
    await waitFor(() => expect(peopleRows()).toHaveLength(2));
    fireEvent.click(screen.getByRole('radio', { name: 'Inactive' }));
    await waitFor(() => expect(staffCalls().at(-1)?.search).toBe('?q=ada&status=inactive'));
    expect(await screen.findByText('No staff accounts to show.')).toBeTruthy();
    expect(screen.getByText(/search or filter may be hiding people/)).toBeTruthy();
    fireEvent.click(screen.getByRole('radio', { name: 'All' }));
    await waitFor(() => expect(staffCalls().at(-1)?.search).toBe('?q=ada'));
  });

  it('says plainly the list is not available, keeps returned rows, and on no rows shows it instead of the empty state', async () => {
    scenario = 'unavailable';
    const first = list();
    expect(await screen.findByText(/The staff list is not available to you or could not be read in full right now/)).toBeTruthy();
    expect(screen.getByText(/As of 23 Nov 2026/)).toBeTruthy();
    expect(peopleRows().length).toBeGreaterThan(1);
    first.unmount();
    scenario = 'unavailable-empty';
    list();
    expect(await screen.findByText(/not available to you/)).toBeTruthy();
    expect(screen.queryByText('No staff accounts to show.')).toBeNull();
  });

  it('shows the empty state when nothing is served', async () => {
    scenario = 'empty';
    list();
    expect(await screen.findByText('No staff accounts to show.')).toBeTruthy();
    expect(screen.queryByRole('table')).toBeNull();
  });

  it('shows the not-open state for 403 and 404 and the sign-in for 401, with no table', async () => {
    for (const [code, text] of [['403', /isn.t open to your role/], ['404', /isn.t open to your role/], ['401', /sign in/i]] as const) {
      scenario = code;
      const view = list();
      expect(await screen.findAllByText(text)).not.toHaveLength(0);
      expect(screen.queryByRole('table')).toBeNull();
      view.unmount();
    }
  });

  it('shows the error card on a failure and Try again reads once more', async () => {
    scenario = '503';
    list();
    expect(await screen.findByText('We couldn’t load the staff accounts. Your work is safe; nothing was changed.')).toBeTruthy();
    scenario = undefined;
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('31 people')).toBeTruthy();
    expect(staffCalls()).toHaveLength(2);
  });

  it('draws no edit, deactivate, restore or resend control (only Invite someone), and sends nothing but reads', async () => {
    list();
    await ready();
    const words = /edit roles|deactivate$|restore|resend|history kept/i;
    expect(screen.queryAllByRole('button', { name: words })).toHaveLength(0);
    expect(screen.queryAllByRole('link', { name: words })).toHaveLength(0);
    expect(screen.getByRole('button', { name: 'Invite someone' })).toBeTruthy();
    expect(calls.every((c) => c.method === 'GET')).toBe(true);
  });
});

describe('one person', () => {
  it('shows the workspaces with access and primary role, and the two lines only when the flags are true', async () => {
    person('11');
    await screen.findByRole('heading', { name: 'Ada Okafor' });
    expect(screen.getByText('ada.okafor')).toBeTruthy();
    const rows = screen.getAllByRole('listitem');
    expect(rows).toHaveLength(2);
    expect(within(rows[0]).getByText('Lagoon Health')).toBeTruthy();
    expect(within(rows[0]).getByText('finance-lead')).toBeTruthy();
    expect(within(rows[0]).getByText('Profile can be edited by you')).toBeTruthy();
    expect(within(rows[0]).queryByText('Primary role can be assigned by you')).toBeNull();
    expect(within(rows[1]).getByText('No primary role set')).toBeTruthy();
    expect(within(rows[1]).getByText('Primary role can be assigned by you')).toBeTruthy();
    expect(within(rows[1]).queryByText('Profile can be edited by you')).toBeNull();
    expect(within(screen.getByRole('main')).queryAllByRole('button')).toHaveLength(0);
    expect(calls.every((c) => c.method === 'GET')).toBe(true);
  });

  it('follows next_page for more workspaces', async () => {
    person('12');
    await screen.findByRole('heading', { name: 'Tunde Bello' });
    expect(screen.getAllByRole('listitem')).toHaveLength(20);
    fireEvent.click(screen.getByRole('button', { name: 'Show more' }));
    await waitFor(() => expect(screen.getAllByRole('listitem')).toHaveLength(21));
    expect(staffCalls().at(-1)?.search).toBe('?page=2');
  });

  it('says there is no access for a person with no workspaces', async () => {
    person('13');
    expect(await screen.findByText('This person has no workspace access.')).toBeTruthy();
  });

  it('shows the not-open state for an unknown id and for no access, and for a non-numeric id with no request', async () => {
    person('99999');
    expect(await screen.findAllByText(/isn.t open to your role/)).not.toHaveLength(0);
    expect(staffCalls()).toHaveLength(1);
    calls = [];
    person('abc');
    expect((await screen.findAllByText(/isn.t open to your role/)).length).toBeGreaterThan(0);
    expect(staffCalls()).toHaveLength(0);
  });
});

describe('the words and the request builder', () => {
  it('writes last sign-in as a relative day, and null as never', () => {
    expect(lastSignedIn(null, NOW)).toBe('Never signed in');
    expect(lastSignedIn('2026-11-23T10:44:00Z', NOW)).toBe('Today 11:44');
    expect(lastSignedIn('2026-11-22T10:44:00Z', NOW)).toBe('Yesterday');
    expect(lastSignedIn('2026-11-20T10:44:00Z', NOW)).toBe('Friday');
    expect(lastSignedIn('2026-11-01T10:44:00Z', NOW)).toBe('1 Nov 2026');
  });
  it('counts whole days since the invite, and says today under one day', () => {
    expect(inviteSent('2026-11-23T09:00:00Z', NOW)).toBe('Invite sent today');
    expect(inviteSent('2026-11-22T11:00:00Z', NOW)).toBe('Invite sent 1 day ago');
    expect(inviteSent('2026-11-21T09:00:00Z', NOW)).toBe('Invite sent 2 days ago');
  });
  it('words the invitation states and the deactivated state', () => {
    expect(inviteState({ status: 'pending', expires_at: '2026-11-26T09:00:00Z' })).toBe('Expires 26 Nov 2026');
    expect(inviteState({ status: 'expired', expires_at: '2026-11-20T09:00:00Z' })).toBe('Expired 20 Nov 2026');
    expect(inviteState({ status: 'accepted', expires_at: '2026-11-20T09:00:00Z' })).toBe('Accepted');
    expect(inviteState({ status: 'superseded', expires_at: '2026-11-20T09:00:00Z' })).toBe('Replaced by a newer invitation');
    expect(deactivatedText(null)).toBe('DEACTIVATED');
    expect(peopleCount(1)).toBe('1 person');
    expect(peopleCount(31)).toBe('31 people');
  });
  it('builds a query with a trimmed search cut at 120, no All status, and only pages from 1 to 10000', () => {
    expect(rosterQuery({ q: '  ada ', status: 'all' })).toEqual({ q: 'ada' });
    expect(rosterQuery({ q: 'a'.repeat(300), status: 'active' })).toEqual({ q: 'a'.repeat(MAX_SEARCH), status: 'active' });
    expect(rosterQuery({ q: '', status: 'inactive', page: 2, invitationsPage: 3 })).toEqual({ status: 'inactive', page: 2, invitations_page: 3 });
    for (const bad of [0, -1, 10001, 1.5, Number.NaN]) expect(rosterQuery({ q: '', status: 'all', page: bad, invitationsPage: bad })).toEqual({});
    expect(rosterQuery({ q: '', status: 'all', page: 10000 })).toEqual({ page: 10000 });
  });
  it('reads a person id only when it is a positive whole number', () => {
    expect(personIdFrom('11')).toBe(11);
    for (const bad of ['abc', '0', '-1', '1.5', ' 1', '1 ', '01', '1e3', '', '../1', '%31', '99999999999999999999']) expect(personIdFrom(bad), bad).toBeNull();
  });

  it('offers a new join link for someone still waiting, sent for the same person, role and team', async () => {
    const CASE = '11111111-1111-4111-8111-111111111111';
    const waiting = { id: 7, case_id: CASE, name: 'Kemi Adebayo', username: 'kemi', email: 'kemi@psl.example',
      access: 'PMO Lead · Lead · PMO', created_at: '2026-11-23T09:00:00Z', expires_at: '2026-11-30T09:00:00Z',
      status: 'pending', role: 'pmo-lead', mode: 'lead', team_id: 2 };
    override = (call) => {
      if (call.method === 'GET' && call.path === '/api/v1/staff') return json(200, { people: [], invitations: [waiting], next_page: null,
        people_total: 0, invitations_total: 1, next_invitations_page: null, observed_at: NOW.toISOString(), available: true });
      if (call.method === 'GET' && call.path === `/api/v1/setup/${CASE}/invitations`) return json(200, { revision: 9, authority_id: 3,
        membership_id: null, lead_role: null, teams: [], invitations: [waiting] });
      if (call.method === 'POST' && call.path === `/api/v1/setup/${CASE}/invitations`) return json(201, { revision: 10,
        join_url: '/staff/join#new-token', invitation: { ...waiting, id: 8, created_at: '2026-11-23T12:00:00Z', expires_at: '2026-11-30T12:00:00Z' } });
      return undefined;
    };
    list();
    await ready();
    const group = screen.getByRole('region', { name: /Invited, not set up/ });
    const row = within(group).getByText('Kemi Adebayo').closest('tr') as HTMLElement;
    expect(within(row).getByText('Waiting to join')).toBeTruthy();
    fireEvent.click(within(row).getByRole('button', { name: 'Get a new link' }));
    expect(await screen.findByDisplayValue(/\/staff\/join#new-token$/)).toBeTruthy();
    expect(screen.getByText(/expires in 7 days/)).toBeTruthy();
    const sent = calls.find((c) => c.method === 'POST');
    expect(JSON.parse(sent!.body!)).toEqual({ revision: 9, name: 'Kemi Adebayo', username: 'kemi', email: 'kemi@psl.example',
      authority_id: 3, membership_id: null, role: 'pmo-lead', mode: 'lead', team_id: 2, preceding_id: 7 });
    const reads = staffCalls().filter((c) => c.path === '/api/v1/staff').length;
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    await waitFor(() => expect(staffCalls().filter((c) => c.path === '/api/v1/staff').length).toBe(reads + 1));
  });
});
