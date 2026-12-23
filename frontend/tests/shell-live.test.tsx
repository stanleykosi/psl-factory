// @vitest-environment jsdom
// F-57: the frame on the live GET /me, GET /session and GET /role-dashboard.
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ApiError } from '@/api/errors';
import { AppShell } from '@/shell/AppShell';
import type { Me } from '@/api/types';
import { hasDestination } from '@/shell/destinations';
import { DestinationPage } from '@/shell/DestinationPage';
import { MyWorkPage } from '@/features/my-work/MyWorkPage';
import { ProjectsPage } from '@/features/projects/ProjectsPage';
import { ThreadPage } from '@/features/assistant/ThreadPage';
import { AssistantFrame } from '@/features/assistant/AssistantFrame';
import { SetupGate } from '@/features/setup/SetupFrame';

import { bellFeed, isBellFeed } from './bell-feed';
import { destinationList } from './destinations';

const nav = vi.hoisted(() => ({ pathname: '/my-work' }));
vi.mock('next/navigation', () => ({
  usePathname: () => nav.pathname,
  useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const SIX = ['my_work', 'projects', 'overview', 'setup', 'clients', 'assistant'];
const me = (patch: Partial<Me> = {}): Me => ({
  name: 'Kemi Adebayo',
  work_desk_url: '/retired/',
  destinations: destinationList(SIX),
  startable_lines: ['pmo-weekly-report/v1'],
  csrf_token: 't',
  assistant_agents: ['tola'],
  positions: [],
  ...patch,
});
const position = (name: string): Me['positions'][number] => ({ role: 'pmo-lead', mode: 'lead', name, area: name, focus: 'x', workspace: `${name} workspace`, team: null, invite_url: null, manage_url: null });
const dashboard = (positions: unknown[]) => ({ positions, actions: [], decisions: [], team_decisions: [], limited: false, workspace_decisions: [], approval_desks: [], has_teams: false, page: 1, has_next: false, as_of: '2026-11-23T09:00:00Z' });
const SESSION = { csrf_token: 'session-token', signed_in: false, next_url: '/' };

type Handler = () => Response | Promise<Response>;
let routes: Record<string, Handler>;
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const calls = (path: string) => fetchStub.mock.calls.filter(([request]) => new URL(request.url).pathname === path);

beforeEach(() => {
  routes = { '/api/v1/me': () => json(200, me()), '/api/v1/role-dashboard': () => json(200, dashboard([])), '/api/v1/session': () => json(200, SESSION) };
  fetchStub = vi.fn(async (request: Request) => {
    if (isBellFeed(request)) return bellFeed();
    const handler = routes[new URL(request.url).pathname];
    return handler ? handler() : json(404, { code: 'not_found', message: 'No.' });
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => vi.unstubAllGlobals());

const topNav = () => document.querySelector('nav.psl-nav') as HTMLElement;
const phoneBar = () => document.querySelector('header.psl-phonebar') as HTMLElement;
const roleSpan = () => topNav().querySelector('.shell-who-role');
const whoText = () => topNav().querySelector('.psl-nav__who')!.textContent;

function renderShell(pathname = '/my-work', page = <p>page body</p>) {
  nav.pathname = pathname;
  return render(<AppShell>{page}</AppShell>);
}
const ready = () => screen.findByText('page body');

describe('private assistant state across tabs', () => {
  const route = '/api/v1/assistant/conversations';
  const id = '96000000-0000-4000-8000-000000009611';
  const thread = route + '/' + id;
  const row = (title: string) => ({
    title, conversation_id: id, agent: 'tola', scope: 'department', case_id: '00000000-0000-4000-8000-000000009611',
    updated_at: '2026-11-26T09:00:00Z', last_status: null, can_rename: true, archived: false,
  });
  function prepare(scope: string, title: string) {
    routes['/api/v1/me'] = () => json(200, me({ viewer_scope: scope, authorization_revision: 'initial', positions: [position('Finance Lead')] }));
    routes[route] = () => json(200, { items: [row(title)], as_of: row(title).updated_at, next_before: null });
    routes[thread] = () => json(200, { ...row(title), messages: [], available_sources: [], question_options: [] });
  }
  async function writeDraft() {
    prepare('A', 'First private conversation');
    renderShell('/assistant/' + id, <AssistantFrame><ThreadPage id={id} /></AssistantFrame>);
    await screen.findByRole('heading', { name: 'First private conversation' });
    const input = document.querySelector('textarea')!;
    fireEvent.change(input, { target: { value: 'Unsaved personal draft' } });
    expect(screen.getByDisplayValue('Unsaved personal draft')).toBe(input);
    return input;
  }
  function resume() {
    act(() => { document.dispatchEvent(new Event('visibilitychange')); });
  }

  it('checks both the thread and its history while keeping my unsent draft', async () => {
    const input = await writeDraft();
    prepare('A', 'Updated personal title');
    resume();
    await screen.findByRole('heading', { name: 'Updated personal title' });
    expect(calls(route)).toHaveLength(2);
    expect(calls(thread)).toHaveLength(2);
    expect(screen.getByDisplayValue('Unsaved personal draft')).toBe(input);
    expect(screen.queryByText('First private conversation')).toBeNull();
    expect(fetchStub.mock.calls.every(([req]) => req.method === 'GET')).toBe(true);
  });

  it('removes the previous user’s draft even if the display name and role are identical', async () => {
    const input = await writeDraft();
    prepare('B', 'Other session');
    resume();
    await screen.findByRole('heading', { name: 'Other session' });
    expect(input.isConnected).toBe(false);
    expect(screen.queryByDisplayValue('Unsaved personal draft')).toBeNull();
    expect(screen.queryByText('First private conversation')).toBeNull();
  });

  it('clears the prior role and its comparisons even if the server revision is unchanged', async () => {
    const input = await writeDraft();
    sessionStorage.setItem('psl.finance.hub.previous', 'private');
    routes['/api/v1/me'] = () => json(200, me({ viewer_scope: 'A', authorization_revision: 'initial', positions: [] }));
    resume();
    await waitFor(() => expect(input.isConnected).toBe(false));
    expect(sessionStorage.getItem('psl.finance.hub.previous')).toBeNull();
    expect(roleSpan()).toBeNull();
  });

  it('remounts protected data on a role revision with the same session and display name', async () => {
    routes['/api/v1/role-dashboard'] = () => json(200, dashboard([position('Finance Lead')]));
    const input = await writeDraft();
    await waitFor(() => expect(roleSpan()?.textContent).toContain('Finance Lead'));
    sessionStorage.setItem('psl.finance.hub.previous', 'private');
    routes['/api/v1/me'] = () => json(200, me({ viewer_scope: 'A', authorization_revision: 'revoked' }));
    routes['/api/v1/role-dashboard'] = () => json(200, dashboard([]));
    resume();
    await waitFor(() => expect(input.isConnected).toBe(false));
    expect(screen.queryByDisplayValue('Unsaved personal draft')).toBeNull();
    expect(calls('/api/v1/role-dashboard')).toHaveLength(0);
    expect(sessionStorage.getItem('psl.finance.hub.previous')).toBeNull();
    expect(roleSpan()).toBeNull();
  });

  it('removes an idle conversation on loss of project access', async () => {
    const input = await writeDraft();
    routes[route] = () => json(200, { items: [], as_of: '2026-11-26T09:01:00Z' });
    routes[thread] = () => json(403, { code: 'forbidden', message: 'Project unavailable' });
    resume();
    await waitFor(() => expect(input.isConnected).toBe(false));
    expect(screen.queryByText('First private conversation')).toBeNull();
    expect(screen.queryByDisplayValue('Unsaved personal draft')).toBeNull();
  });

  it('keeps private panels covered on a failed check and requires a current session to resume', async () => {
    const input = await writeDraft();
    routes['/api/v1/me'] = () => json(503, { code: 'unavailable', message: 'Offline' });
    resume();
    const retry = await screen.findByRole('button', { name: 'Try again' });
    expect(document.body.classList.contains('shell-check-session')).toBe(true);
    prepare('A', 'Back online');
    fireEvent.click(retry);
    await screen.findByRole('heading', { name: 'Back online' });
    expect(screen.getByDisplayValue('Unsaved personal draft')).toBe(input);
    expect(document.body.classList.contains('shell-check-session')).toBe(false);
    routes['/api/v1/me'] = () => json(401, { code: 'unauthenticated', message: 'Sign in' });
    resume();
    await waitFor(() => expect(input.isConnected).toBe(false));
    expect(screen.queryByText('Back online')).toBeNull();
    expect(document.body.classList.contains('shell-check-session')).toBe(false);
  });

  it('ignores an older successful session read when a later check denied access', async () => {
    const input = await writeDraft();
    let release!: (response: Response) => void;
    routes['/api/v1/me'] = () => new Promise<Response>((resolve) => { release = resolve; });
    resume();
    await waitFor(() => expect(release).toBeTypeOf('function'));
    routes['/api/v1/me'] = () => json(403, { code: 'forbidden', message: 'Access withdrawn' });
    resume();
    await waitFor(() => expect(input.isConnected).toBe(false));
    await act(async () => { release(json(200, me({ viewer_scope: 'A' }))); });
    expect(screen.queryByText('First private conversation')).toBeNull();
    expect(calls(thread)).toHaveLength(1);
  });
});

describe('the frame on live /me', () => {
  it('draws five links in order, no Clients link, Projects current on /clients, Start work, and never /retired/', async () => {
    renderShell('/clients');
    await ready();
    const links = within(topNav()).getAllByRole('link');
    expect(links.map((a) => a.textContent)).toEqual(['My work', 'Projects', 'Overview', 'Assistant', 'Setup']);
    expect(within(topNav()).getByRole('link', { name: 'Projects' }).getAttribute('aria-current')).toBe('page');
    expect(within(topNav()).getByRole('button', { name: 'Start work' })).toBeTruthy();
    for (const el of document.querySelectorAll('[href], [src]')) expect(`${el.getAttribute('href')}${el.getAttribute('src')}`).not.toContain('/retired/');
    expect(document.body.textContent).not.toContain('/retired/');
  });

  it('never uses work_desk_url or django_url as a link, even when they hold real-looking paths', async () => {
    routes['/api/v1/me'] = () => json(200, me({ work_desk_url: '/desk/', destinations: destinationList(SIX).map((item) => ({ ...item, django_url: `/workspace/${item.key}/` })) }));
    renderShell();
    await ready();
    for (const el of document.querySelectorAll('[href], [src]')) expect(`${el.getAttribute('href')}${el.getAttribute('src')}`).not.toMatch(/\/desk\/|\/workspace\//);
  });

  it('Start work shows only when startable_lines is not empty', async () => {
    routes['/api/v1/me'] = () => json(200, me({ startable_lines: [] }));
    renderShell();
    await ready();
    expect(screen.queryByRole('button', { name: 'Start work' })).toBeNull();
  });

  it('hasDestination looks keys up, including clients', () => {
    const m = me({ destinations: destinationList(['my_work', 'clients']) });
    expect([hasDestination(m, 'my_work'), hasDestination(m, 'clients'), hasDestination(m, 'setup')]).toEqual([true, true, false]);
  });
});

describe('every frame page asks hasDestination', () => {
  const pages: [string, string, () => React.ReactElement][] = [
    ['my_work', '/my-work', () => <MyWorkPage />],
    ['projects', '/projects', () => <ProjectsPage />],
    ['assistant', '/assistant', () => <AssistantFrame><p>x</p></AssistantFrame>],
    ['setup', '/setup', () => <SetupGate><p>x</p></SetupGate>],
    ['overview', '/overview', () => <DestinationPage destination="overview" />],
  ];
  it.each(pages)('/me without %s shows NotOpenState on %s', async (key, path, page) => {
    routes['/api/v1/me'] = () => json(200, me({ destinations: destinationList(['my_work', 'projects', 'overview', 'setup', 'assistant'].filter((k) => k !== key).concat(key === 'my_work' ? ['clients'] : [])) }));
    renderShell(path, page());
    expect(await screen.findByText('This section isn’t open to your role.')).toBeTruthy();
    const own = fetchStub.mock.calls.map(([r]) => new URL(r.url).pathname).filter((p) => !['/api/v1/me', '/api/v1/role-dashboard', '/api/v1/session', '/api/v1/notifications'].includes(p));
    expect(own).toEqual([]);
  });
});

describe('role words from /me', () => {
  it('unique names in first-seen order show in the top bar and the phone menu', async () => {
    routes['/api/v1/me'] = () => json(200, me({ positions: [position('PMO Lead'), position('PMO Lead'), position('Finance Lead')] }));
    renderShell();
    await ready();
    await waitFor(() => expect(roleSpan()).not.toBeNull());
    expect(roleSpan()!.textContent).toBe(' · PMO Lead, Finance Lead');
    expect(whoText()).toBe('Kemi Adebayo · PMO Lead, Finance Lead');
    fireEvent.click(within(phoneBar()).getByRole('button', { name: 'Menu' }));
    expect(document.querySelector('#phone-menu small')!.textContent).toBe('PMO Lead, Finance Lead');
  });

  it.each([
    ['500', () => json(500, { code: 'x', message: 'y' })],
    ['401', () => json(401, { code: 'unauthenticated', message: 'Sign in to continue.' })],
    ['a network failure', () => Promise.reject(new TypeError('Failed to fetch'))],
    ['no positions', () => json(200, dashboard([]))],
    ['blank names', () => json(200, dashboard([position(' '), position('')]))],
  ] as [string, Handler][])('%s gives the name alone, with no separator and no error', async (_, handler) => {
    routes['/api/v1/role-dashboard'] = handler;
    renderShell();
    await ready();
    expect(calls('/api/v1/role-dashboard')).toHaveLength(0);
    await act(async () => undefined);
    expect(whoText()).toBe('Kemi Adebayo');
    expect(roleSpan()).toBeNull();
    fireEvent.click(within(phoneBar()).getByRole('button', { name: 'Menu' }));
    expect(document.querySelector('#phone-menu small')).toBeNull();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(document.body.textContent).not.toMatch(/ · /);
  });

  it('uses the verified viewer without fetching another dashboard', async () => {
    renderShell();
    await ready();
    await act(async () => undefined);
    expect(calls('/api/v1/role-dashboard')).toHaveLength(0);
    expect(calls('/api/v1/me')).toHaveLength(1);
  });
});

describe('signed out', () => {
  beforeEach(() => {
    routes['/api/v1/me'] = () => json(401, { code: 'unauthenticated', message: 'Sign in to continue.' });
  });

  it('shows the callout and a Sign in link to /sign-in?next=<path>, with nothing for /accounts/', async () => {
    renderShell();
    expect(await screen.findByText('You’re signed out.')).toBeTruthy();
    expect(document.body.textContent).not.toContain('Sign-in opens in a later release');
    const main = screen.getByRole('main');
    expect([...main.querySelectorAll('a')].map((a) => [a.textContent, a.getAttribute('href')])).toEqual([['Sign in', '/sign-in?next=%2Fmy-work']]);
    expect(document.body.innerHTML).not.toContain('/accounts/');
    expect(within(topNav()).queryAllByRole('link')).toEqual([]);
    expect(screen.queryByRole('button', { name: 'Menu' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Start work' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Alerts' })).toBeNull();
  });

  it('reads /session once and stores its token for the next write', async () => {
    renderShell();
    await screen.findByText('You’re signed out.');
    expect(calls('/api/v1/session')).toHaveLength(1);
    expect(calls('/api/v1/me')).toHaveLength(1);
    const { liveApi, call } = await import('@/api/client');
    routes['/api/v1/me/alert-preferences'] = () => json(200, {});
    await call(liveApi.POST('/api/v1/me/alert-preferences', { params: { header: { 'X-CSRFToken': '' } }, body: { revision: 1, email_requested: true, whatsapp_requested: false } }));
    expect(calls('/api/v1/me/alert-preferences')[0][0].headers.get('X-CSRFToken')).toBe('session-token');
  });

  it('a session that appeared meanwhile reads /me once more and the frame renders', async () => {
    let signedIn = false;
    routes['/api/v1/me'] = () => (signedIn ? json(200, me()) : json(401, { code: 'unauthenticated', message: 'Sign in to continue.' }));
    routes['/api/v1/session'] = () => {
      signedIn = true;
      return json(200, { ...SESSION, signed_in: true });
    };
    renderShell();
    await ready();
    expect(calls('/api/v1/me')).toHaveLength(2);
    expect(calls('/api/v1/session')).toHaveLength(1);
    expect(within(topNav()).getAllByRole('link')).toHaveLength(5);
  });

  it('a failing /session read is ignored', async () => {
    routes['/api/v1/session'] = () => json(500, { code: 'x', message: 'y' });
    renderShell();
    expect(await screen.findByText('You’re signed out.')).toBeTruthy();
  });
});

describe('errors and csrf on /me', () => {
  it.each([
    ['429', () => json(429, { code: 'rate_limited', message: 'Slow down.' }), 'rate_limited'],
    ['503 read_limited', () => json(503, { code: 'read_limited', message: 'Too heavy.' }), 'read_limited'],
    ['400', () => json(400, { code: 'bad_request', message: 'No.' }), 'bad_request'],
    ['500', () => json(500, { code: 'server_error', message: 'No.' }), 'server_error'],
    ['network', () => Promise.reject(new TypeError('Failed to fetch')), 'network_error'],
  ] as [string, Handler, string][])('%s shows the error card with its reference, and Try again reloads /me', async (_, handler, code) => {
    routes['/api/v1/me'] = handler;
    renderShell();
    const card = await screen.findByRole('alert');
    expect(card.textContent).toContain(`Reference ${code} for support.`);
    routes['/api/v1/me'] = () => json(200, me());
    fireEvent.click(within(card).getByRole('button', { name: 'Try again' }));
    await ready();
    expect(calls('/api/v1/me')).toHaveLength(2);
    expect(calls('/api/v1/session')).toHaveLength(0);
  });

  it('403 forbidden shows the forbidden state', async () => {
    routes['/api/v1/me'] = () => json(403, { code: 'forbidden', message: 'Your role does not allow this.' });
    renderShell();
    expect(await screen.findByText('Your account can’t use PSL Factory.')).toBeTruthy();
    expect(calls('/api/v1/session')).toHaveLength(0);
  });

  it('403 csrf_failed on /me refreshes the session once and reads /me once more', async () => {
    let first = true;
    routes['/api/v1/me'] = () => {
      if (!first) return json(200, me());
      first = false;
      return json(403, { code: 'csrf_failed', message: 'x' });
    };
    renderShell();
    await ready();
    expect(calls('/api/v1/session')).toHaveLength(1);
    expect(calls('/api/v1/me')).toHaveLength(2);
  });

  it('403 csrf_failed twice ends on the error card, with no third read', async () => {
    routes['/api/v1/me'] = () => json(403, { code: 'csrf_failed', message: 'x' });
    renderShell();
    const card = await screen.findByRole('alert');
    expect(card.textContent).toContain('Reference csrf_failed for support.');
    expect(calls('/api/v1/me')).toHaveLength(2);
  });

  it('an ApiError is what call() throws for the csrf kind', async () => {
    const { call, liveApi } = await import('@/api/client');
    routes['/api/v1/me'] = () => json(403, { code: 'csrf_failed', message: 'x' });
    const error = await call(liveApi.GET('/api/v1/me')).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
  });
});
