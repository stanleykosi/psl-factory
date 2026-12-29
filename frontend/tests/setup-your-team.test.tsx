// @vitest-environment jsdom
// "Your team": a team lead sees their own team, its waiting invitations, invites a member and gets a new link. The network is stubbed with live shapes.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { tabsFor } from '@/features/setup/SetupFrame';
import { YourTeamPageView } from '@/features/setup/team/YourTeamView';
import { AppShell } from '@/shell/AppShell';

import { bellFeed, isBellFeed, isRoleDashboard, roleDashboard } from './bell-feed';

vi.mock('next/navigation', () => ({
  usePathname: () => '/setup/your-team',
  useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => new URLSearchParams(''),
}));

const me = JSON.parse(readFileSync(join(__dirname, '../mock/fixtures/me.admin.json'), 'utf8'));
const CASE = '11111111-1111-4111-8111-111111111111';
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const team = (canInvite = true) => ({ case_id: CASE, team_id: 5, team: 'Delivery north', role: 'pmo-lead', department: 'Project management', membership_id: 9, can_invite: canInvite,
  members: [{ membership_id: 9, person_id: 21, name: 'Kemi Lead', mode: 'lead' }, { membership_id: 10, person_id: 22, name: 'Tunde Member', mode: 'member' }] });
const waiting = { id: 3, case_id: CASE, name: 'Pele Waiting', username: 'pele', email: 'pele@psl.example', access: 'Project management · Member · Delivery north',
  created_at: '2026-12-03T10:00:00Z', expires_at: '2026-12-10T10:00:00Z', status: 'pending', role: 'pmo-lead', mode: 'member', team_id: 5 };
const options = { revision: 4, authority_id: 77, membership_id: 9, lead_role: 'pmo-lead', teams: [{ id: 5, name: 'Delivery north' }], invitations: [waiting] };
const created = { invitation: { ...waiting, id: 4, name: 'Sola Martins', username: 'sola', email: 'sola@psl.example' }, join_url: `/staff/join#${'a'.repeat(43)}`, revision: 5 };

type Sent = { method: string; path: string; search: string; body: unknown };
let sent: Sent[];
let mine: unknown;

beforeEach(() => {
  setCsrfToken('token');
  sent = [];
  mine = { teams: [team()] };
  vi.stubGlobal('fetch', vi.fn(async (request: Request) => {
    if (isBellFeed(request)) return bellFeed();
    if (isRoleDashboard(request)) return roleDashboard();
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    const text = request.method === 'POST' ? await request.text() : '';
    sent.push({ method: request.method, path: url.pathname, search: url.search, body: text ? JSON.parse(text) : undefined });
    if (url.pathname === '/api/v1/setup/my-teams') return json(200, mine);
    if (url.pathname === `/api/v1/setup/${CASE}/invitations`) return request.method === 'POST' ? json(201, created) : json(200, options);
    return json(404, { code: 'not_found', message: 'Not found.' });
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const open = () => render(<AppShell><YourTeamPageView /></AppShell>);
const posts = () => sent.filter((c) => c.method === 'POST');

describe('Your team', () => {
  it('shows the lead their team, its members and who is waiting to join', async () => {
    open();
    expect(await screen.findByRole('heading', { name: 'Delivery north' })).toBeTruthy();
    expect(screen.getByText('Tunde Member')).toBeTruthy();
    const list = await screen.findByRole('list', { name: 'Invitations waiting for Delivery north' });
    expect(within(list).getByText('Pele Waiting')).toBeTruthy();
    expect(sent.some((c) => c.path === `/api/v1/setup/${CASE}/invitations` && c.search === '?team_id=5')).toBe(true);
  });

  it('invites a member into the lead’s own team and role, then shows the link', async () => {
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Invite a team member' }));
    fireEvent.change(await screen.findByLabelText('Full name'), { target: { value: 'Sola Martins' } });
    fireEvent.change(screen.getByLabelText('Sign-in name'), { target: { value: 'sola' } });
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'sola@psl.example' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create invitation' }));
    expect(await screen.findByDisplayValue(`${window.location.origin}/staff/join#${'a'.repeat(43)}`)).toBeTruthy();
    expect(posts()[0].body).toEqual({ revision: 4, name: 'Sola Martins', username: 'sola', email: 'sola@psl.example', authority_id: 77, membership_id: 9,
      role: 'pmo-lead', mode: 'member', team_id: 5, preceding_id: null });
  });

  it('gets a new link for a waiting invitation, replacing the earlier one', async () => {
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Get a new link' }));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0].body).toEqual({ revision: 4, name: 'Pele Waiting', username: 'pele', email: 'pele@psl.example', authority_id: 77, membership_id: 9,
      role: 'pmo-lead', mode: 'member', team_id: 5, preceding_id: 3 });
    expect(await screen.findByDisplayValue(/staff\/join#/)).toBeTruthy();
  });

  it('offers no invite button when the server says the lead cannot invite', async () => {
    mine = { teams: [team(false)] };
    open();
    expect(await screen.findByText(/You can’t invite people to this team right now/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Invite a team member' })).toBeNull();
  });

  it('says so when the person leads no team', async () => {
    mine = { teams: [] };
    open();
    expect(await screen.findByText('You don’t lead a team.')).toBeTruthy();
  });
});

describe('the Setup tabs', () => {
  const pos = (role: string, mode: string) => ({ role, mode, name: '', area: '', focus: '', workspace: '', team: null, invite_url: null, manage_url: null });
  it('gives a lead who is not an administrator their own team and the rules tabs, and an administrator the usual tabs', () => {
    expect(tabsFor({ positions: [pos('pmo-lead', 'lead')] as never }).map((t) => t.key)).toEqual(['accounting-connection', 'rules', 'costing-rule', 'pre-sale', 'who-does-what', 'your-team']);
    expect(tabsFor({ positions: [pos('admin', 'administrator')] as never }).map((t) => t.key)).not.toContain('your-team');
    expect(tabsFor({ positions: [pos('pmo-lead', 'member')] as never }).map((t) => t.key)).not.toContain('your-team');
    // a member who is not an Admin still sees the Accounting connection tab, read only
    expect(tabsFor({ positions: [pos('finance-lead', 'member')] as never }).map((t) => t.key)).toContain('accounting-connection');
  });

  it('puts Finance rules straight after Rules, for an administrator and the Finance Lead and no other lead unless they are on it', () => {
    const keys = (role: string, mode: string, current?: 'finance-rules') => tabsFor({ positions: [pos(role, mode)] as never }, current).map((t) => t.key);
    for (const list of [keys('admin', 'administrator'), keys('finance-lead', 'lead')]) expect(list[list.indexOf('rules') + 1]).toBe('finance-rules');
    expect(keys('pmo-lead', 'lead')).not.toContain('finance-rules');
    expect(keys('pmo-lead', 'lead', 'finance-rules')).toContain('finance-rules');
  });
});
