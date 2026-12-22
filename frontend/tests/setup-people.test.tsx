// @vitest-environment jsdom
// Setup people and teams: the invite drawer on Staff accounts and the Roles screen, with the network stubbed by answers in the live shapes.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { joinLink, minutesValid } from '@/features/setup/people/api';
import { InviteDrawer } from '@/features/setup/people/InviteDrawer';
import { RolesPageView } from '@/features/setup/people/RolesView';
import { SetupScopeProvider } from '@/features/setup/SetupScope';
import { AppShell } from '@/shell/AppShell';

import { bellFeed, isBellFeed, isRoleDashboard, roleDashboard } from './bell-feed';

vi.mock('next/navigation', () => ({
  usePathname: () => '/setup/roles',
  useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => new URLSearchParams(''),
}));

const me = JSON.parse(readFileSync(join(__dirname, '../mock/fixtures/me.admin.json'), 'utf8'));
const CASE = '11111111-1111-4111-8111-111111111111';
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const problem = (status: number, code: string, message: string) => json(status, { code, message });

const scopes = { organisations: ['PSL Nigeria'], workspaces: [{ case_id: CASE, organisation: 'PSL Nigeria', name: 'PSL organisation', revision: 4, can_configure: true, rules_url: '', policy_scopes_url: '' }],
  organisation_policies: [{ organisation: 'PSL Nigeria', component: 'D05', case_id: CASE, configuration_id: 1, scope_id: 2, policy_scopes_url: '' }], organisation_policies_limited: false, next_page: null };
const builtIns = { roles: ['pmo-lead', 'finance-lead', 'hr', 'admin', 'cto', 'ceo'].map((key) => ({ key, name: { 'pmo-lead': 'PMO Lead', 'finance-lead': 'Finance Lead', hr: 'HR', admin: 'Admin', cto: 'CTO', ceo: 'CEO' }[key], description: '', functions: [], definition_id: null })) };
const teamsBody = {
  case_id: CASE,
  departments: [{ role: 'pmo-lead', name: 'Project management' }, { role: 'finance-lead', name: 'Finance' }, { role: 'hr', name: 'Human resources' }, { role: 'admin', name: 'Administration' }],
  teams: [
    { id: 5, role: 'pmo-lead', department: 'Project management', name: 'Delivery north', members: [
      { membership_id: 9, person_id: 21, name: 'Kemi Lead', mode: 'lead', primary_role: 'PMO Lead' },
      { membership_id: 10, person_id: 22, name: 'Tunde Member', mode: 'member', primary_role: null } ] },
    { id: 6, role: 'finance-lead', department: 'Finance', name: 'Billing', members: [] },
  ],
};
const invitations = { revision: 4, authority_id: 77, membership_id: null, lead_role: null, teams: [], invitations: [] };
const invited = {
  invitation: { id: 3, case_id: CASE, name: 'Sola Martins', username: 'sola', email: 'sola@psl.example', access: 'Finance · Finance Lead · Team lead · Billing',
    created_at: '2026-12-03T10:00:00Z', expires_at: '2026-12-03T10:30:00Z', status: 'pending' },
  join_url: `/staff/join#${'a'.repeat(43)}`, revision: 5,
};

type Sent = { method: string; path: string; search: string; body: unknown };
let sent: Sent[];
let answer: (call: Sent) => Response | Promise<Response> | undefined;

beforeEach(() => {
  setCsrfToken('token');
  sent = [];
  answer = () => undefined;
  vi.stubGlobal('fetch', vi.fn(async (request: Request) => {
    if (isBellFeed(request)) return bellFeed();
    if (isRoleDashboard(request)) return roleDashboard();
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    const text = request.method === 'POST' ? await request.text() : '';
    const call: Sent = { method: request.method, path: url.pathname, search: url.search, body: text ? JSON.parse(text) : undefined };
    sent.push(call);
    const custom = answer(call);
    if (custom) return custom;
    if (call.path === '/api/v1/setup/scopes') return json(200, scopes);
    if (call.path === '/api/v1/setup/primary-roles') return json(200, builtIns);
    if (call.path === `/api/v1/setup/${CASE}/invitations`) return call.method === 'POST' ? json(201, invited) : json(200, invitations);
    if (call.path === `/api/v1/setup/${CASE}/teams`) return call.method === 'POST' ? json(201, { id: 8, role: 'hr', department: 'Human resources', name: 'People', members: [] }) : json(200, teamsBody);
    return problem(404, 'not_found', 'Not found.');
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
const fill = async (label: string, value: string) => fireEvent.change(await screen.findByLabelText(label), { target: { value } });
const posts = () => sent.filter((c) => c.method === 'POST');

describe('the invite drawer', () => {
  const open = () => render(<InviteDrawer onClose={vi.fn()} onInvited={vi.fn()} />);
  const fillForm = async () => {
    await fill('Full name', 'Sola Martins');
    await fill('Sign-in name', 'sola');
    await fill('Email', 'sola@psl.example');
    await choose('Role', 'Finance Lead');
    await choose('Team they will lead', 'Billing');
  };

  it('sends exactly the reviewed body and then shows the join link with plain words and a Copy button', async () => {
    const writeText = vi.fn(async () => undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    open();
    await fillForm();
    fireEvent.click(screen.getByRole('button', { name: 'Create invitation' }));
    const link = `${window.location.origin}/staff/join#${'a'.repeat(43)}`;
    expect(await screen.findByDisplayValue(link)).toBeTruthy();
    expect(posts()).toHaveLength(1);
    expect(posts()[0].body).toEqual({ revision: 4, name: 'Sola Martins', username: 'sola', email: 'sola@psl.example', authority_id: 77, membership_id: null,
      role: 'finance-lead', mode: 'lead', team_id: 6, preceding_id: null });
    expect(screen.getByText(/No email is sent\. Send this link to the person; it works once and expires in 30 minutes\./)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Copy link' }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(link));
    expect(await screen.findByText('Link copied.')).toBeTruthy();
  });

  it('sends a CEO as standalone with no team', async () => {
    open();
    await fill('Full name', 'Ada Chief');
    await fill('Sign-in name', 'ada');
    await fill('Email', 'ada@psl.example');
    await choose('Role', 'CEO');
    expect(screen.queryByRole('combobox', { name: 'Team they will lead' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Create invitation' }));
    await screen.findByText(/No email is sent/);
    expect(posts()[0].body).toMatchObject({ role: 'ceo', mode: 'standalone', team_id: null });
  });

  it('checks the fields before sending anything', async () => {
    open();
    await fill('Full name', ' ');
    fireEvent.click(await screen.findByRole('button', { name: 'Create invitation' }));
    expect(await screen.findByText('Enter their full name.')).toBeTruthy();
    expect(screen.getByText(/Enter a full email address/)).toBeTruthy();
    expect(screen.getByText('Choose a role.')).toBeTruthy();
    expect(posts()).toHaveLength(0);
  });

  it('shows the server’s refusal and keeps what was typed', async () => {
    answer = (c) => (c.method === 'POST' ? problem(422, 'invalid_input', 'This organisation already has a PMO head.') : undefined);
    open();
    await fillForm();
    fireEvent.click(screen.getByRole('button', { name: 'Create invitation' }));
    expect(await screen.findByText('This organisation already has a PMO head.')).toBeTruthy();
    expect((screen.getByLabelText('Full name') as HTMLInputElement).value).toBe('Sola Martins');
    expect(screen.queryByText(/No email is sent/)).toBeNull();
  });

  it('says plainly when the person has no authority to invite', async () => {
    answer = (c) => (c.method === 'POST' ? problem(403, 'forbidden', 'secret reason') : undefined);
    open();
    await fillForm();
    fireEvent.click(screen.getByRole('button', { name: 'Create invitation' }));
    expect(await screen.findByText('You can’t do this.')).toBeTruthy();
    expect(screen.queryByText('secret reason')).toBeNull();
  });

  it('builds the link from the site address, keeping an absolute server link as it is', () => {
    expect(joinLink('/staff/join#x', 'https://app.psl.example')).toBe('https://app.psl.example/staff/join#x');
    expect(joinLink('https://old.psl.example/staff/join/#x', 'https://app.psl.example')).toBe('https://old.psl.example/staff/join/#x');
    expect(minutesValid({ created_at: '2026-12-03T10:00:00Z', expires_at: '2026-12-03T10:45:00Z' })).toBe(45);
  });
});

describe('the Roles screen', () => {
  const open = () => render(<AppShell><SetupScopeProvider><RolesPageView /></SetupScopeProvider></AppShell>);

  it('lists teams by department with their lead, members and primary roles', async () => {
    open();
    const north = (await screen.findByText('Delivery north')).closest('div') as HTMLElement;
    expect(within(north).getByText('Led by Kemi Lead')).toBeTruthy();
    expect(within(north).getByText('Team lead · Primary role: PMO Lead')).toBeTruthy();
    expect(within(north).getByText('Member · Primary role: none set')).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Human resources' })).toBeTruthy();
    expect(screen.getAllByText('No teams yet.').length).toBe(2);
    expect(screen.getByText('No lead yet')).toBeTruthy();
  });

  it('creates a team in a department and shows it after a re-read', async () => {
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Create team' }));
    await choose('Department', 'Human resources');
    await fill('Team name', ' People ');
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Create team' }));
    expect(await screen.findByText(/The team “People” is created/)).toBeTruthy();
    expect(posts()[0]).toMatchObject({ path: `/api/v1/setup/${CASE}/teams`, body: { role: 'hr', name: 'People' } });
  });

  it('shows the refusal when the person may not create teams', async () => {
    answer = (c) => (c.method === 'POST' ? problem(403, 'forbidden', 'no') : undefined);
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Create team' }));
    await choose('Department', 'Finance');
    await fill('Team name', 'Payables');
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Create team' }));
    expect(await screen.findByText('You can’t do this.')).toBeTruthy();
  });

  it('ignores a late preview and refuses a preview for a different role', async () => {
    let resolveFirst!: (response: Response) => void;
    const first = new Promise<Response>(resolve => { resolveFirst = resolve; });
    const review = { case_id: CASE, person_id: 22, current: null, roles: builtIns.roles };
    const preview = { selected: builtIns.roles[0], added: ['Old access'], removed: [], fingerprint: 'old', changed: true };
    answer = c => {
      if (!c.path.endsWith('/people/22/primary-role')) return;
      if (!c.search) return json(200, { ...review, preview: null });
      if (c.search.includes('role=pmo-lead')) return first;
      return json(200, { ...review, preview });
    };
    open();
    const row = (await screen.findByText('Tunde Member')).closest('li') as HTMLElement;
    fireEvent.click(within(row).getByRole('button', { name: 'Change role' }));
    await choose('New primary role', 'PMO Lead');
    const confirm = screen.getByRole('button', { name: 'Confirm change' }) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    await choose('New primary role', 'Finance Lead');
    await screen.findByText(/couldn’t verify the selected role/);
    await act(async () => resolveFirst(json(200, { ...review, preview })));
    expect(screen.queryByText('Old access')).toBeNull();
    expect(confirm.disabled).toBe(true);
    expect(posts()).toHaveLength(0);
  });

  it('changes a primary role only after the exact review, under one operation key', async () => {
    const review = { case_id: CASE, person_id: 22, person: 'Tunde Member', current: null, django_url: '', preview: null,
      roles: [{ key: 'pmo-lead', name: 'PMO Lead', description: 'Runs delivery', functions: ['planning'], definition_id: null }] };
    const preview = { selected: review.roles[0], added: ['View project plans'], removed: [], fingerprint: 'f'.repeat(64), changed: true };
    answer = (c) => {
      if (c.path.endsWith('/people/22/primary-role')) {
        if (c.method === 'POST') return json(200, { change_id: 1, role_key: 'pmo-lead', added: ['View project plans'], removed: [] });
        return json(200, c.search.includes('role=') ? { ...review, preview } : review);
      }
      return undefined;
    };
    open();
    const row = (await screen.findByText('Tunde Member')).closest('li') as HTMLElement;
    fireEvent.click(within(row).getByRole('button', { name: 'Change role' }));
    await choose('New primary role', 'PMO Lead');
    expect(await screen.findByText('View project plans')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Confirm change' }));
    expect(await screen.findByText('Say why this role is changing.')).toBeTruthy();
    expect(posts()).toHaveLength(0);
    fireEvent.change(screen.getByLabelText(/Why is this changing/), { target: { value: 'Moved to delivery' } });
    fireEvent.click(screen.getByRole('button', { name: 'Confirm change' }));
    expect(await screen.findByText(/primary role is now PMO Lead/)).toBeTruthy();
    expect(posts()[0].body).toMatchObject({ role_key: 'pmo-lead', fingerprint: 'f'.repeat(64), reason: 'Moved to delivery', confirmed: true });
    expect((posts()[0].body as { operation: string }).operation).toMatch(/^[0-9a-f-]{36}$/);
  });
});
