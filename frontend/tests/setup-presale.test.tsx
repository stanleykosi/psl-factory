// @vitest-environment jsdom
// Setup, pre-sale decisions (4 Dec 2026): what is in force, the draft form's checks, and use for every project, with the network stubbed
// by answers in the live shapes.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { PresalePageView } from '@/features/setup/presale/PresaleView';
import { SetupScopeProvider } from '@/features/setup/SetupScope';
import { AppShell } from '@/shell/AppShell';

import { bellFeed, isBellFeed, isRoleDashboard, roleDashboard } from './bell-feed';

vi.mock('next/navigation', () => ({
  usePathname: () => '/setup/pre-sale',
  useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => new URLSearchParams(''),
}));

const me = JSON.parse(readFileSync(join(__dirname, '../mock/fixtures/me.admin.json'), 'utf8'));
const CASE = '11111111-1111-4111-8111-111111111111';
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const problem = (status: number, code: string, message: string) => json(status, { code, message });

const scopes = { organisations: ['PSL Nigeria'], organisation_homes: [{ organisation: 'PSL Nigeria', case_id: CASE }], workspaces: [{ case_id: CASE, organisation: 'PSL Nigeria', name: 'PSL organisation', revision: 4, can_configure: true, rules_url: '', policy_scopes_url: '' }],
  organisation_policies: [], organisation_policies_limited: false, next_page: null };
const suggested = { assignment_roles: ['PMO Lead'], outcome_roles: ['PM', 'PMO Lead'] };
const read = {
  revision: 4, organisation: 'PSL Nigeria', is_home: true, roles: ['PM', 'Head of PMO', 'PMO Lead', 'CEO'], suggested,
  in_force: { id: 31, version: 3, ...suggested }, publication: 'not_used', can: { draft: true, share: true }, proofs: [{ id: 5, version: 1 }],
  versions: [{ id: 40, component: 'D05.decision_action_matrix', version: 4, state_id: 90, state: 'draft', actions: ['validated'] }],
};

type Sent = { method: string; path: string; body: unknown };
let sent: Sent[];
let current: unknown;
let rollout: Record<string, unknown>;

beforeEach(() => {
  setCsrfToken('token');
  sent = [];
  current = read;
  rollout = {};
  vi.stubGlobal('fetch', vi.fn(async (request: Request) => {
    if (isBellFeed(request)) return bellFeed();
    if (isRoleDashboard(request)) return roleDashboard();
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    const text = request.method === 'POST' ? await request.text() : '';
    sent.push({ method: request.method, path: url.pathname, body: text ? JSON.parse(text) : undefined });
    if (url.pathname === '/api/v1/setup/scopes') return json(200, scopes);
    if (url.pathname === `/api/v1/setup/${CASE}/pre-sale-decisions`) {
      return request.method === 'POST' ? json(201, { id: 40, revision: 6, projects_given: 1, projects_refused: 0, ...rollout }) : json(200, current);
    }
    return problem(404, 'not_found', 'Not found.');
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const open = () => render(<AppShell><SetupScopeProvider><PresalePageView /></SetupScopeProvider></AppShell>);
const posts = () => sent.filter((c) => c.method === 'POST').map((c) => c.body);

describe('the pre-sale decisions', () => {
  it('shows who assigns bids and who records outcomes, with no component ids', async () => {
    open();
    expect(await screen.findByText('1. In force')).toBeTruthy();
    expect(screen.getByText('Not yet used by projects')).toBeTruthy();
    expect(screen.getByText('PM, PMO Lead')).toBeTruthy();
    expect(screen.queryByText(/D05|decision_action_matrix/)).toBeNull();
  });

  it('says Not set and suggests PSL’s decisions when nothing is in force', async () => {
    current = { ...read, in_force: null, can: { draft: true, share: false } };
    open();
    expect((await screen.findAllByText('Not set')).length).toBeGreaterThan(0);
    const assign = screen.getByRole('group', { name: 'Who assigns a received bid to a project manager' });
    expect((within(assign).getByRole('checkbox', { name: 'PMO Lead' }) as HTMLInputElement).checked).toBe(true);
    expect((within(assign).getByRole('checkbox', { name: 'PM' }) as HTMLInputElement).checked).toBe(false);
    expect(screen.queryByRole('button', { name: 'Use for every project' })).toBeNull();
  });

  it('shows the published default without assuming every existing project received it', async () => {
    current = { ...read, publication: 'current', can: { draft: true, share: false } };
    open();
    expect(await screen.findByText('Used for new projects')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Use for every project' })).toBeNull();
    expect(screen.queryByText('Workspace')).toBeNull();
  });

  it('asks for a role and a proof before saving a draft and sends nothing', async () => {
    open();
    const assign = await screen.findByRole('group', { name: 'Who assigns a received bid to a project manager' });
    fireEvent.click(within(assign).getByRole('checkbox', { name: 'PMO Lead' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save as draft' }));
    expect(await screen.findByText('Choose at least one role.')).toBeTruthy();
    expect(screen.getByText('Choose a proof.')).toBeTruthy();
    expect(posts()).toEqual([]);
  });

  it('reports a partial rollout without claiming every project received it', async () => {
    rollout = { projects_given: 3, projects_refused: 2, rollout_error: 'Check permissions.' };
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Use for every project' }));
    current = { ...read, revision: 6, publication: 'current', can: { draft: true, share: false } };
    fireEvent.click((await screen.findAllByRole('button', { name: 'Use for every project' }))[1]);
    await screen.findByText(/3 existing projects received the update.*Check permissions.*2 projects refused/);
    expect(screen.getByText('Rollout incomplete')).toBeTruthy();
    expect(screen.queryByText('Used for every project')).toBeNull();
    expect(screen.queryByText(/New projects in PSL Nigeria now start/)).toBeNull();
  });

  it('keeps the successful count when activation also has refusals', async () => {
    current = { ...read, versions: [{ ...read.versions[0], state: 'validated', actions: ['active'] }] };
    rollout = { projects_given: 1, projects_refused: 1, rollout_error: null };
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Put in force' }));
    current = { ...read, revision: 6, publication: 'current', can: { draft: true, share: false } };
    fireEvent.click((await screen.findAllByRole('button', { name: 'Put in force' }))[1]);
    await screen.findByText(/1 existing project received the update.*1 project refused/);
    expect(screen.getByText('Rollout incomplete')).toBeTruthy();
    expect(screen.queryByText('Used for every project')).toBeNull();
  });

  it('uses the version in force for every project after asking, and says the outcome in a toast', async () => {
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Use for every project' }));
    const buttons = await screen.findAllByRole('button', { name: 'Use for every project' });
    expect(buttons).toHaveLength(2);
    fireEvent.click(buttons[1]);
    expect(await screen.findByText(/New projects in PSL Nigeria now start with these decisions\. 1 existing project was given them\./)).toBeTruthy();
    expect(posts()).toEqual([{ action: 'share', revision: 4, configuration_id: 31 }]);
  });

  it('marks the draft reviewed through the page’s own versions, after asking', async () => {
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Mark reviewed' }));
    const buttons = await screen.findAllByRole('button', { name: 'Mark reviewed' });
    fireEvent.click(buttons[buttons.length - 1]);
    await screen.findByText(/Version 4 of the pre-sale decisions/);
    expect(posts()).toEqual([{ action: 'review', revision: 4, configuration_id: 40, state_id: 90, transition: 'validated' }]);
  });
});
