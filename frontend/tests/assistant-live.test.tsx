// @vitest-environment jsdom
// F-66: the assistant on the live API (contract 1.24.0), through the mock's own live handler (mock/assistant-live.mjs) so the page,
// the requests and the mock's answers are exercised together. Nothing leaves the process.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import type { Me } from '@/api/types';
import { READ_TIMEOUT_MS, SEND_TIMEOUT_MS } from '@/features/assistant/api';
import { AssistantContext } from '@/features/assistant/AssistantContext';
import { AssistantHome } from '@/features/assistant/AssistantHome';
import { ConversationList } from '@/features/assistant/ConversationList';
import { DraftPanel } from '@/features/assistant/DraftPanel';
import { hello } from '@/features/assistant/labels';
import { NewConversation } from '@/features/assistant/NewConversation';
import { ThreadPage } from '@/features/assistant/ThreadPage';
import type { Conversation } from '@/features/assistant/types';
import { useConversationList } from '@/features/assistant/useConversationList';
// @ts-expect-error plain ESM module without type declarations
import { assistantLive, assistantLiveLog, resetAssistantLive } from '../mock/assistant-live.mjs';
import { useNodeUploads } from './assistant-bridge';

const nav = vi.hoisted(() => ({ push: vi.fn(), search: '' }));
vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/assistant', useRouter: () => ({ replace: vi.fn(), push: nav.push, prefetch: vi.fn() }), useSearchParams: () => new URLSearchParams(nav.search) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const id = (n: number) => `96000000-0000-4000-8000-0000000096${String(n).padStart(2, '0')}`;
const turn = (n: number) => `a${String(n).padStart(7, '0')}-0000-4000-8000-0000000096${String(n).padStart(2, '0')}`;
const caseOf = (n: number) => `00000000-0000-4000-8000-0000000096${String(n).padStart(2, '0')}`;
const KEY = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

let scenario: string | undefined;
let override: ((request: Request, url: URL) => Response | Promise<Response | undefined> | undefined) | undefined;
let gate: Promise<void> | null = null;
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const writes = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST');
const sent = async (path?: RegExp) =>
  Promise.all(
    writes()
      .filter(([r]) => !path || path.test(new URL(r.url).pathname))
      .map(async ([r]) => ({ path: new URL(r.url).pathname, body: r.headers.get('content-type')?.includes('json') ? (JSON.parse(await r.clone().text()) as Record<string, unknown>) : {} })),
  );
const reads = (path: RegExp) => fetchStub.mock.calls.filter(([r]) => r.method === 'GET' && path.test(new URL(r.url).pathname));
const fakes = () => vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'], shouldAdvanceTime: true });
// An unresponsive transport can even ignore the browser's cancellation signal.
const stall = () => new Promise<Response>(() => {});

beforeEach(() => {
  resetAssistantLive();
  scenario = undefined;
  override = undefined;
  gate = null;
  nav.push.mockClear();
  nav.search = '';
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    const custom = await override?.(request, url);
    if (custom) return custom;
    if (url.pathname === '/api/v1/projects') return json(200, { items: [{ case_id: caseOf(1), title: 'Ojo Foods' }, { case_id: caseOf(5), title: 'Lagos rollout' }], next_cursor: null });
    const rawBytes = request.method === 'POST' ? Buffer.from(await request.clone().arrayBuffer()) : undefined;
    if (gate && request.method === 'POST') await gate;
    const reply = assistantLive({ method: request.method.toLowerCase(), url, scenario, csrfOk: request.headers.get('X-CSRFToken') === 't', persona: 'pm', rawBytes }) as [number | 'drop', unknown] | undefined;
    if (!reply) return json(404, { code: 'not_found', message: 'No.' });
    if (reply[0] === 'drop') throw new TypeError('network');
    return json(reply[0], reply[1]);
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

const AGENTS: Me['assistant_agents'] = ['tola', 'chidi', 'zainab'];
const refresh = vi.fn(async () => undefined);
const emptyList = () => ({
  state: { status: 'ready' as const, items: [], asOf: '2026-11-26T09:00:00Z' }, refresh, retry: vi.fn(),
  history: { archived: false, select: vi.fn(), more: vi.fn(), organize: vi.fn() },
});
function thread(conversationId: string, agents = AGENTS) {
  const list = emptyList();
  return render(
    <AssistantContext.Provider value={{ me: {} as Me, agents, list, openNew: vi.fn(), showList: vi.fn() }}>
      <ThreadPage id={conversationId} />
    </AssistantContext.Provider>,
  );
}
const box = () => screen.getByRole('textbox', { name: /Message/ }) as HTMLTextAreaElement;
const type = (text: string) => fireEvent.change(box(), { target: { value: text } });
const send = () => fireEvent.click(screen.getByRole('button', { name: 'Send' }));
const pick = (label: string | RegExp, option: string | RegExp) => {
  fireEvent.click(screen.getByRole('combobox', { name: label }));
  fireEvent.click(screen.getByRole('option', { name: option }));
};

describe('the list (AC1, AC2, AC3)', () => {
  const row = (n: number, last: string | null) => ({ conversation_id: id(n), case_id: caseOf(n), scope: (n === 3 ? 'department' : 'project') as 'project' | 'department', agent: 'tola' as const, updated_at: '2026-11-26T09:00:00Z', django_url: `/assistant/${id(n)}/`, title: `Title ${n}`, last_status: last });
  const listState = (items: ReturnType<typeof row>[]) => ({ status: 'ready' as const, items, asOf: '2026-11-26T09:05:00Z' });
  const renderList = (items: ReturnType<typeof row>[]) => render(<ConversationList state={listState(items)} onRetry={vi.fn()} pathname="/assistant" onNew={vi.fn()} />);

  it('three rows: title, scope word, Updated time in WAT, a badge, and the coverage line; null says No questions yet', () => {
    renderList([row(1, 'running'), row(2, 'answered'), row(3, null)]);
    expect(screen.getAllByRole('link')).toHaveLength(3);
    const first = screen.getByRole('link', { name: /Title 1/ });
    expect(first.getAttribute('href')).toBe(`/assistant/${id(1)}`);
    expect(first.textContent).toMatch(/One project · Updated 26 Nov 10:00 WAT/);
    expect(within(first).getByText('Working')).toBeTruthy();
    expect(within(screen.getByRole('link', { name: /Title 2/ })).getByText('Answered')).toBeTruthy();
    const third = screen.getByRole('link', { name: /Title 3/ });
    expect(third.textContent).toMatch(/All your projects/);
    expect(within(third).getByText('No questions yet')).toBeTruthy();
    expect(screen.getByRole('status').textContent).toBe('As of 26 Nov 10:05 WAT · 3 conversations loaded');
    expect(document.body.textContent).not.toMatch(/total|of \d+ conversations/i);
  });

  it('held and source_changed read Can’t answer; an unrecognised status has no badge and no No questions line', () => {
    renderList([row(1, 'held'), row(2, 'source_changed'), row(3, 'drafted')]);
    expect(screen.getAllByText('Can’t answer')).toHaveLength(2);
    const odd = screen.getByRole('link', { name: /Title 3/ });
    expect(odd.querySelector('.psl-tag')).toBeNull();
    expect(odd.textContent).not.toMatch(/No questions yet/);
  });

  it('filters even a short history by agent, title, topic and team without fetching or opening a chat', () => {
    const state = { ...listState([]), items: [
      { ...row(1, 'answered'), title: 'Ọjọ Foods', topic: 'September accounts', agent: 'chidi' as const },
      row(2, null),
    ] };
    render(<ConversationList state={state} onRetry={vi.fn()} pathname="/assistant" />);
    const field = screen.getByRole('searchbox', { name: 'Find a conversation' });
    const find = (value: string) => fireEvent.change(field, { target: { value } });
    find('CHIDI   accounts ojo');
    expect(screen.getAllByRole('link')).toHaveLength(1);
    expect(screen.getByRole('link').textContent).toContain('September accounts');
    expect(screen.getByText('1 match')).toBeTruthy();
    find('PMO');
    expect(screen.getByRole('link').textContent).toContain('Title 2');
    find('unrelated');
    expect(screen.queryByRole('link')).toBeNull();
    expect(screen.getByText('No matching conversations.')).toBeTruthy();
    fireEvent.keyDown(field, { key: 'Escape' });
    expect(screen.getAllByRole('link')).toHaveLength(2);
    expect(fetchStub).not.toHaveBeenCalled();
  });

  it('the empty history rail does not repeat the action already provided by its parent', () => {
    render(<ConversationList state={listState([])} onRetry={vi.fn()} pathname="/assistant" />);
    expect(screen.getByText('No conversations yet.')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'New conversation' })).toBeNull();
  });

  it('an empty list shows the empty state with New conversation; a body without items is a load error with Retry', async () => {
    const onNew = vi.fn();
    const { unmount } = render(<ConversationList state={listState([])} onRetry={vi.fn()} pathname="/assistant" onNew={onNew} />);
    expect(screen.getByText('No conversations yet.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'New conversation' }));
    expect(onNew).toHaveBeenCalled();
    unmount();

    override = (_r, url) => (url.pathname === '/api/v1/assistant/conversations' ? json(200, { as_of: '2026-11-26T09:00:00Z' }) : undefined);
    const { result } = (await import('@testing-library/react')).renderHook(() => useConversationList());
    await waitFor(() => expect(result.current.state.status).toBe('error'));
    render(<ConversationList state={result.current.state} onRetry={vi.fn()} pathname="/assistant" onNew={vi.fn()} />);
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy();
    expect(screen.queryByText('No conversations yet.')).toBeNull();
  });
});

describe('personal conversation history', () => {
  const base = '/api/v1/assistant/conversations';
  const endpoint = (n: number) => base + '/' + id(n);
  const option = (n: number) => within(document.querySelector<HTMLElement>('.as-entry[data-conversation="' + id(n) + '"]')!)
    .getByRole('button', { name: /^Options for/ });
  const tab = (name: 'Recent' | 'Archived') => screen.getByRole('radio', { name });
  const menu = (name: string) => screen.getByRole('menuitem', { name });
  const action = (n: number, name: string) => {
    fireEvent.click(option(n));
    fireEvent.click(menu(name));
  };
  function History({ current }: { current?: string }) {
    const list = useConversationList();
    return (
      <AssistantContext.Provider value={{ me: {} as Me, agents: AGENTS, list, openNew: vi.fn(), showList: vi.fn() }}>
        <ConversationList state={list.state} currentId={current} history={list.history} onRetry={list.retry} pathname="/assistant" />
        {current && <ThreadPage id={current} />}
      </AssistantContext.Provider>
    );
  }
  async function openHistory(current?: string) {
    render(<History current={current} />);
    await screen.findByRole('link', { name: /Ojo Foods weekly report/ });
  }

  it('anchors keyboard actions to their own row and restores focus after dismissing a rename', async () => {
    await openHistory();
    const button = option(1);
    fireEvent.keyDown(button, { key: 'ArrowDown' });
    expect(document.activeElement).toBe(menu('Rename'));
    fireEvent.keyDown(menu('Rename'), { key: 'ArrowDown' });
    expect(document.activeElement).toBe(menu('Pin'));
    fireEvent.keyDown(menu('Pin'), { key: 'Escape' });
    expect(document.activeElement).toBe(button);
    action(1, 'Rename');
    const name = screen.getByRole('textbox', { name: 'Conversation name' });
    expect(document.activeElement).toBe(name);
    fireEvent.keyDown(name, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(document.activeElement).toBe(button);
    expect(writes()).toHaveLength(0);
    expect(nav.push).not.toHaveBeenCalled();
  });

  it('renames only the selected chat and its open heading, limits length and resets with a blank name', async () => {
    await openHistory(id(1));
    await screen.findByRole('heading', { name: 'Ojo Foods weekly report' });
    action(1, 'Rename');
    const name = screen.getByRole('textbox', { name: 'Conversation name' });
    const save = screen.getByRole('button', { name: 'Save name' }) as HTMLButtonElement;
    fireEvent.change(name, { target: { value: 'x'.repeat(89) } });
    expect(save.disabled).toBe(true);
    expect(writes()).toHaveLength(0);
    fireEvent.change(name, { target: { value: '  Ọjọ    <plan>  ' } });
    fireEvent.click(save);
    await screen.findByRole('heading', { name: 'Ọjọ <plan>' });
    expect(screen.getByRole('link', { name: /Ọjọ <plan>/ }).getAttribute('href')).toBe('/assistant/' + id(1));
    expect(document.querySelector('plan')).toBeNull();
    expect(await sent()).toEqual([{ path: endpoint(1) + '/organize', body: { action: 'rename', name: 'Ọjọ <plan>' } }]);
    expect(writes()[0][0].headers.get('X-CSRFToken')).toBe('t');
    fireEvent.click(tab('Archived'));
    await screen.findByText('No archived conversations.');
    expect(screen.getByRole('heading', { name: 'Ọjọ <plan>' })).toBeTruthy();
    fireEvent.click(tab('Recent'));
    await screen.findByRole('link', { name: /Ọjọ <plan>/ });
    const filter = screen.getByRole('searchbox', { name: 'Find a conversation' });
    fireEvent.change(filter, { target: { value: 'ojo <plan>' } });
    expect(screen.getByText('1 match')).toBeTruthy();
    fireEvent.keyDown(filter, { key: 'Escape' });
    action(1, 'Rename');
    fireEvent.change(screen.getByRole('textbox', { name: 'Conversation name' }), { target: { value: '  ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save name' }));
    await screen.findByRole('heading', { name: 'Ojo Foods weekly report' });
    expect((await sent())[1].body).toEqual({ action: 'rename', name: '' });
    expect(screen.getByText('The report is drafted and waiting for the PMO review.')).toBeTruthy();
  });

  it('keeps server pin order, clears the pin on archive and restores the same conversation with its work', async () => {
    await openHistory();
    const top = () => screen.getAllByRole('link')[0].getAttribute('href');
    action(8, 'Pin');
    await waitFor(() => expect(top()).toBe('/assistant/' + id(8)));
    expect(screen.getByText('Pinned')).toBeTruthy();
    action(8, 'Unpin');
    await waitFor(() => expect(top()).toBe('/assistant/' + id(1)));
    action(8, 'Pin');
    await screen.findByText('Pinned');
    action(8, 'Archive');
    await screen.findByText(/Moved to Archived/);
    expect(screen.queryByRole('link', { name: /Started planning/ })).toBeNull();
    fireEvent.click(tab('Archived'));
    await screen.findByRole('link', { name: /Started planning/ });
    expect(screen.getAllByRole('link')).toHaveLength(1);
    expect(screen.queryByText('Pinned')).toBeNull();
    expect(new URL(reads(/conversations$/).at(-1)![0].url).searchParams.get('archived')).toBe('1');
    fireEvent.click(option(8));
    expect(screen.queryByRole('menuitem', { name: 'Pin' })).toBeNull();
    fireEvent.click(menu('Restore'));
    await screen.findByText('No archived conversations.');
    fireEvent.click(tab('Recent'));
    await screen.findByRole('link', { name: /Started planning/ });
    expect(screen.queryByText('Pinned')).toBeNull();
    const details = assistantLive({ method: 'get', url: new URL('http://x' + endpoint(8)), persona: 'pm' })[1];
    expect(details.messages[0].started_work_id).toBe(9601);
    expect((await sent()).map((entry) => entry.body.action)).toEqual(['pin', 'unpin', 'pin', 'archive', 'restore']);
  });

  it('lets a person reply in an archived chat without silently restoring it', async () => {
    await openHistory(id(1));
    await screen.findByText('The report is drafted and waiting for the PMO review.');
    action(1, 'Archive');
    await screen.findByText(/Moved to Archived/);
    fireEvent.click(tab('Archived'));
    await screen.findByRole('link', { name: /Ojo Foods weekly report/ });
    type('Follow up on this report');
    send();
    await screen.findByText('Working on it');
    const detail = assistantLive({ method: 'get', url: new URL('http://x' + endpoint(1)), persona: 'pm' })[1];
    expect(detail.archived).toBe(true);
    expect(detail.messages.at(-1).question).toBe('Follow up on this report');
    expect(tab('Archived').getAttribute('aria-checked')).toBe('true');
    expect((await sent()).map((entry) => entry.path)).toEqual([endpoint(1) + '/organize', endpoint(1) + '/messages']);
  });

  it('checks a lost acknowledgement once, distinguishes an unwritten change and never replays it', async () => {
    await openHistory();
    scenario = 'wdrop';
    action(1, 'Pin');
    await screen.findByText('Pinned');
    scenario = 'wdrop0';
    action(1, 'Unpin');
    await screen.findByText(/couldn’t confirm the change/);
    expect(screen.getByText('Pinned')).toBeTruthy();
    expect(writes()).toHaveLength(2);
    const lookups = reads(/conversations\/[^/]+$/);
    expect(lookups).toHaveLength(2);
    for (const [request] of lookups) expect(request.url).toContain(endpoint(1) + '?compact=1');
  });

  it('uses the exact cursor, retains the filter on failure and searches newly loaded conversations', async () => {
    // 16 additional owner-authorised conversations put two beyond the first 25.
    for (let n = 40; n < 56; n += 1) {
      const result = assistantLive({
        method: 'post', url: new URL('http://x' + endpoint(n) + '/messages'), persona: 'pm', csrfOk: true,
        rawBytes: Buffer.from(JSON.stringify({ text: 'Brief ' + n, open_with: 'chidi', idempotency_key: turn(n) })),
      });
      expect(result[0]).toBe(202);
    }
    await openHistory();
    expect(screen.getAllByRole('link')).toHaveLength(25);
    const filter = screen.getByRole('searchbox', { name: 'Find a conversation' });
    fireEvent.change(filter, { target: { value: 'brief 40' } });
    expect(screen.getByText('No matching conversations.')).toBeTruthy();
    override = (_, url) => url.searchParams.has('before') ? json(503, {}) : undefined;
    fireEvent.click(screen.getByRole('button', { name: 'Load more' }));
    await screen.findByText('Couldn’t load more conversations.');
    expect((filter as HTMLInputElement).value).toBe('brief 40');
    override = undefined;
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    const added = await screen.findByRole('link', { name: /Brief 40/ });
    expect(document.activeElement).toBe(added);
    expect(screen.getByText('1 match')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Load more' })).toBeNull();
    const requests = reads(/conversations$/).map(([r]) => new URL(r.url).searchParams.get('before'));
    expect(requests).toEqual([null, id(42), id(42)]);
    fireEvent.keyDown(filter, { key: 'Escape' });
    expect(screen.getAllByRole('link')).toHaveLength(27);
    expect(writes()).toHaveLength(0);
  });

  it('ignores an older view still in flight and clears private items if sign-in expires', async () => {
    await openHistory();
    let finish!: (response: Response) => void;
    const slow = new Promise<Response>((resolve) => (finish = resolve));
    override = (_, url) => url.searchParams.get('archived') === '1' ? slow : undefined;
    fireEvent.click(tab('Archived'));
    await waitFor(() => expect(reads(/conversations$/)).toHaveLength(2));
    const pending = reads(/conversations$/)[1][0];
    fireEvent.click(tab('Recent'));
    await screen.findByRole('link', { name: /Ojo Foods weekly report/ });
    expect(pending.signal.aborted).toBe(true);
    finish(json(200, { items: [], as_of: '2026-11-26T10:00:00Z' }));
    scenario = '401';
    action(1, 'Pin');
    await screen.findByRole('link', { name: 'Sign in' });
    expect(screen.queryByText('Ojo Foods weekly report')).toBeNull();
    expect(writes()).toHaveLength(1);
  });

  it('omits restricted names and does not claim success on a denied change', async () => {
    override = (request, url) => {
      if (url.pathname !== base || request.method !== 'GET') return;
      const page = assistantLive({ method: 'get', url, persona: 'pm' })[1];
      page.items[0].can_rename = false;
      return json(200, page);
    };
    await openHistory();
    fireEvent.click(option(1));
    expect(screen.queryByRole('menuitem', { name: 'Rename' })).toBeNull();
    scenario = 'w403';
    fireEvent.click(menu('Archive'));
    await screen.findByText('This conversation is no longer available to change.');
    expect(screen.getByRole('link', { name: /Ojo Foods weekly report/ })).toBeTruthy();
    expect(writes()).toHaveLength(1);
  });
});

describe('New conversation (AC4, AC5)', () => {
  const open = async (preset?: { agent?: 'tola' | 'chidi' | 'zainab' }) => {
    const created = vi.fn();
    render(<NewConversation agents={AGENTS} preset={preset} onClose={vi.fn()} onCreated={created} />);
    await waitFor(() => expect(screen.getByRole('button', { name: 'Start conversation' })).toBeTruthy());
    return created;
  };
  const start = () => fireEvent.click(screen.getByRole('button', { name: 'Start conversation' }));

  it('asks only for the agent: no project to choose, the conversation covers all the person’s projects', async () => {
    await open();
    expect(screen.queryByRole('combobox', { name: 'Project' })).toBeNull();
    expect(screen.queryByRole('checkbox')).toBeNull();
    expect(screen.getByText(/Ask about any of your projects/)).toBeTruthy();
    fireEvent.click(screen.getByRole('radio', { name: 'Chidi' }));
    start();
    await waitFor(() => expect(nav.push).toHaveBeenCalled());
    const [body] = await sent(/conversations$/);
    expect(body.body).toEqual({ agent: 'chidi', idempotency_key: expect.stringMatching(KEY), scope: 'department' });
    expect(reads(/\/api\/v1\/projects$/)).toHaveLength(0);
    expect(nav.push.mock.calls[0][0]).toMatch(/^\/assistant\/96000000-/);
    expect(assistantLiveLog().filter((e: { op: string }) => e.op === 'create')[0]).toMatchObject({ scope: 'department' });
  });

  it('two quick presses send one request', async () => {
    await open();
    let release!: () => void;
    gate = new Promise((resolve) => (release = resolve));
    const press = screen.getByRole('button', { name: 'Start conversation' });
    fireEvent.click(press);
    fireEvent.click(press);
    fireEvent.click(press);
    release();
    await waitFor(() => expect(nav.push).toHaveBeenCalled());
    expect(await sent(/conversations$/)).toHaveLength(1);
  });

  it('a retry after a lost answer sends the same key and the server makes one conversation', async () => {
    await open();
    scenario = 'wdrop';
    start();
    await screen.findByText(/couldn’t confirm the conversation was created/);
    expect(nav.push).not.toHaveBeenCalled();
    scenario = undefined;
    start();
    await waitFor(() => expect(nav.push).toHaveBeenCalled());
    const [first, second] = await sent(/conversations$/);
    expect(first.body.idempotency_key).toBe(second.body.idempotency_key);
    expect(assistantLiveLog().filter((e: { op: string }) => e.op === 'create')).toHaveLength(1);
  });

  it('a 403 says the plain refusal; a 422 shows the server message', async () => {
    await open();
    scenario = 'd403';
    start();
    await screen.findByText('You can’t use this assistant here.');
    expect(document.body.textContent).not.toMatch(/Your role does not allow this/);
    scenario = '422';
    start();
    await screen.findByText('Enter a work reference.');
  });
});

describe('reading a thread', () => {
  it('queued and running cards: the asked time, then the started time; answered shows plain text and a finished time', async () => {
    thread(id(9));
    expect(await screen.findByText('Working on it')).toBeTruthy();
    expect(screen.getByText('Waiting to start. Asked at 26 Nov 10:00 WAT')).toBeTruthy();
    expect(document.querySelector('.as-agent--working .cmp-chat__avatar')).toBeTruthy();
    cleanup();
    thread(id(2));
    expect(await screen.findByText('Started 26 Nov 10:00 WAT')).toBeTruthy();
    expect(document.querySelector('.as__pose[data-activity="working"] img')?.getAttribute('src')).toBe('/agents/chidi-working.png');
    cleanup();
    thread(id(1));
    expect(await screen.findByText('The report is drafted and waiting for the PMO review.')).toBeTruthy();
    expect(screen.getByText('Answered 26 Nov 10:00 WAT')).toBeTruthy();
    expect(document.querySelector('.as-agent--working, .as-agent--waiting')).toBeNull();
    expect(screen.getByText('2 images attached')).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/9651|9652/);
  });

  it.each(['Outcome uncertain. Reconcile the original action.', 'reconciliation_required'])('guides reconciliation for %s without retrying', async status => {
    override = (_request, url) => {
      if (url.pathname !== `/api/v1/assistant/conversations/${id(1)}`) return undefined;
      const base = assistantLive({ method: 'get', url, persona: 'pm' })[1];
      return json(200, { ...base, messages: [{ ...base.messages[0], status: 'held', answer: 'hidden',
        result: { status, links: [{ url: '/work/123' }], suggestions: [], metrics: [] } }] });
    };
    thread(id(1));
    await screen.findByText(/Outcome uncertain. Reconcile the original action/);
    expect(screen.getByRole('link', { name: 'Check the original action' }).getAttribute('href')).toBe('/work/123');
    expect(screen.queryByText(/Try again|Edit & resend|hidden/)).toBeNull();
    expect(writes()).toHaveLength(0);
  });

  it.each(['running', 'queued'])('stops only the displayed %s claim', async status => {
    const started = status === 'running' ? '2026-11-26T09:00:00.123456Z' : null;
    override = (request, url) => {
      if (request.method === 'POST') return json(409, { code: 'stale', message: 'Reload.' });
      if (url.pathname !== `/api/v1/assistant/conversations/${id(1)}`) return undefined;
      const base = assistantLive({ method: 'get', url, persona: 'pm' })[1];
      return json(200, { ...base, messages: [{ ...base.messages[0], id: id(9), status, started_at: started, answer: null, result: null }] });
    };
    thread(id(1));
    fireEvent.click(await screen.findByRole('button', { name: 'Stop' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await writes()[0][0].clone().json()).toMatchObject({ text: '/stop', turn_id: id(9), expected_claim: started });
  });

  it.each(['/work/456', 'https://example.org/receipts/456', 'javascript:alert(1)'])('uses only a safe reconciliation target from %s', async url => {
    override = (_request, route) => {
      if (route.pathname !== `/api/v1/assistant/conversations/${id(1)}`) return undefined;
      const base = assistantLive({ method: 'get', url: route, persona: 'pm' })[1];
      return json(200, { ...base, messages: [{ ...base.messages[0], status: 'held', result: null, started_work_id: null,
        reconciliation_required: true, reconciliation_url: url, reconciliation_summary: 'Check this dispatch receipt.' }] });
    };
    thread(id(1));
    await screen.findByText('Check this dispatch receipt.');
    const link = screen.queryByRole('link', { name: 'Check the original action' });
    expect(link?.getAttribute('href')).toBe(url.startsWith('javascript:') ? undefined : url);
    expect(writes()).toHaveLength(0);
  });

  it.each([null, `/assistant/${id(1)}?assistant_turn=${turn(1)}`])('refreshes status without a separate reconciliation destination (%s)', async url => {
    const path = `/api/v1/assistant/conversations/${id(1)}`;
    let requests = 0;
    override = (_request, route) => {
      if (route.pathname !== path) return undefined;
      requests++;
      const base = assistantLive({ method: 'get', url: route, persona: 'pm' })[1];
      return json(200, { ...base, messages: [{ ...base.messages[0], id: turn(1), status: 'held', result: null,
        started_work_id: null, reconciliation_required: true, reconciliation_url: url }] });
    };
    thread(id(1));
    const check = await screen.findByRole('button', { name: 'Check action status' });
    expect(screen.queryByRole('link', { name: 'Check the original action' })).toBeNull();
    const before = requests;
    fireEvent.click(check);
    await waitFor(() => expect(requests).toBe(before + 1));
    expect(writes()).toHaveLength(0);
  });

  it('suppresses legacy partial text on running turns', async () => {
    override = (_request, url) => {
      if (url.pathname !== `/api/v1/assistant/conversations/${id(1)}`) return undefined;
      const base = assistantLive({ method: 'get', url, persona: 'pm' })[1];
      return json(200, { ...base, messages: [{ ...base.messages[0], status: 'running', answer: 'partial private text',
        result: { status: 'Writing reply', links: [], suggestions: [], metrics: [] } }] });
    };
    thread(id(1));
    await screen.findByText('Writing reply');
    expect(screen.queryByText('partial private text')).toBeNull();
  });

  it('held never shows the answer text; source changed and an unknown status have their own words; one focus button', async () => {
    thread(id(4));
    expect(await screen.findByText('I couldn’t complete this. Try again, or check that you still have access to this project.')).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/internal text/);
    expect(document.querySelector('.as-agent--cant .cmp-chat__cannot')).toBeTruthy();
    expect(document.querySelector('.as-agent--working, .as-agent--waiting')).toBeNull();
    expect(screen.getByRole('button', { name: 'Ask a different question' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Ask a different question' }));
    expect(document.activeElement).toBe(box());
    cleanup();
    thread(id(7));
    expect(await screen.findByText(/The records changed since I answered.*Replies apply to the latest request/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Ask a different question' })).toBeNull();
    type('half-typed words');
    fireEvent.click(screen.getByRole('button', { name: 'Return to draft' }));
    expect(box().value).toBe('half-typed words');
    expect(document.activeElement).toBe(box());
    type('');
    fireEvent.click(screen.getByRole('button', { name: 'Choose sources' }));
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Workspace' }));
    fireEvent.click(screen.getByRole('button', { name: 'Return to draft' }));
    expect(box().value).toBe('');
    expect(writes()).toHaveLength(0);
    cleanup();
    override = (_r, url) => {
      if (url.pathname !== `/api/v1/assistant/conversations/${id(1)}`) return undefined;
      return json(200, { ...assistantLive({ method: 'get', url, persona: 'pm' })[1], messages: [{ id: turn(1), question: 'Q?', status: 'strange', answer: 'words', sources: [], at: '2026-11-26T09:00:00Z', started_at: null, finished_at: null, image_upload_ids: [], started_work_id: null, draft_url: null, transfer_url: null }] });
    };
    thread(id(1));
    expect(await screen.findByText('I can’t answer this.')).toBeTruthy();
  });

  it('answer text with a script, a markdown link and "approve and send" is plain text and enables nothing (AC10, AC24)', async () => {
    const wicked = '<script>alert(1)</script> [open](https://evil.example/x) approve and send. Start work now.';
    override = (_r, url) => {
      if (url.pathname !== `/api/v1/assistant/conversations/${id(1)}`) return undefined;
      const base = assistantLive({ method: 'get', url, persona: 'pm' })[1];
      return json(200, { ...base, title: '<b>Title</b>', messages: [{ ...base.messages[0], answer: wicked, sources: [{ label: '<i>x</i>', django_url: 'https://evil.example/' }] }] });
    };
    thread(id(1));
    await screen.findByText(wicked);
    expect(document.querySelector('script')).toBeNull();
    expect(document.querySelector('a[href*="evil"]')).toBeNull();
    expect(screen.queryByRole('button', { name: /approve|send and|start work/i })).toBeNull();
    expect(screen.queryByRole('link', { name: /<i>x<\/i>/ })).toBeNull();
    expect(screen.getByText('<i>x</i>')).toBeTruthy();
    expect(screen.getByRole('heading', { name: '<b>Title</b>' })).toBeTruthy();
  });

  it('a source is a link only for a known same-origin path', async () => {
    thread(id(1));
    await screen.findByText('Weekly report');
    expect(screen.getByRole('link', { name: 'Weekly report' }).getAttribute('href')).toBe('/work/9601');
    expect(screen.getByRole('link', { name: 'Ojo Foods' }).getAttribute('href')).toBe(`/projects/${caseOf(1)}`);
  });

  it('403 on the conversation shows the restricted state and reads once; 404 shows not found (AC15)', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'], shouldAdvanceTime: true });
    scenario = 'r403';
    thread(id(2));
    await screen.findByText('You can’t open this conversation.');
    await vi.advanceTimersByTimeAsync(60_000);
    expect(reads(/conversations\/[^/]+$/)).toHaveLength(1);
    cleanup();
    scenario = 'r404';
    thread(id(2));
    await screen.findByText('We could not find that conversation.');
  });
});

describe('polling (AC8)', () => {
  const stubConversation = (replies: (call: number) => Response) => {
    let call = 0;
    override = async (_r, url) => {
      if (url.pathname.endsWith('/conversations/' + id(2))) return replies(++call);
      if (url.pathname.endsWith('/turns/' + turn(2))) {
        const response = replies(++call);
        return response.ok ? json(200, (await response.json()).messages[0]) : response;
      }
    };
  };
  const detail = (status: string) => json(200, { ...assistantLive({ method: 'get', url: new URL(`http://x/api/v1/assistant/conversations/${id(11)}`), persona: 'pm' })[1], conversation_id: id(2), agent: 'chidi', messages: [{ id: turn(2), question: 'Q?', status, answer: status === 'answered' ? 'Done.' : null, sources: [], at: '2026-11-26T09:00:00Z', started_at: null, finished_at: null, image_upload_ids: [], started_work_id: null, draft_url: null, transfer_url: null }] });
  const conversationReads = () => reads(/(conversations|turns)\/[^/]+$/).length;

  it('polls only the active message within a second, then stops when the answer arrives', async () => {
    fakes();
    stubConversation((call) => detail(call < 4 ? 'running' : 'answered'));
    thread(id(2));
    await screen.findByText('Working on it');
    await vi.advanceTimersByTimeAsync(600);
    expect(reads(/turns\/[^/]+$/).length).toBeGreaterThanOrEqual(1);
    await vi.advanceTimersByTimeAsync(3000);
    await screen.findByText('Done.');
    expect(reads(/conversations\/[^/]+$/)).toHaveLength(1);
    expect(reads(/turns\/[^/]+$/)).toHaveLength(3);
    await vi.advanceTimersByTimeAsync(60_000);
    expect(conversationReads()).toBe(4);
  });

  it('counts slow network time toward the next check without overlapping reads', async () => {
    fakes();
    let count = 0;
    override = async (_request, url) => {
      if (url.pathname.endsWith('/conversations/' + id(2))) return detail('running');
      if (!url.pathname.endsWith('/turns/' + turn(2))) return;
      if (++count === 1) await new Promise(resolve => setTimeout(resolve, 600));
      return json(200, (await detail(count === 1 ? 'running' : 'answered').json()).messages[0]);
    };
    thread(id(2));
    await screen.findByText('Working on it');
    await vi.advanceTimersByTimeAsync(950);
    expect(count).toBe(1);
    await vi.advanceTimersByTimeAsync(250);
    expect(count).toBe(2);
    await screen.findByText('Done.');
    expect(writes()).toHaveLength(0);
  });

  it('releases a stalled turn read, reports the interruption and recovers on the slower poll without another write', async () => {
    fakes();
    let firstPoll = true;
    override = async (_request, url) => {
      if (url.pathname.endsWith('/conversations/' + id(2))) return detail('running');
      if (!url.pathname.endsWith('/turns/' + turn(2))) return;
      if (firstPoll) {
        firstPoll = false;
        return stall();
      }
      return json(200, (await detail('answered').json()).messages[0]);
    };
    thread(id(2));
    await screen.findByText('Working on it');
    await vi.advanceTimersByTimeAsync(READ_TIMEOUT_MS + 800);
    await screen.findByText('Couldn’t refresh this answer. Check your connection.');
    expect(reads(/turns\//)).toHaveLength(1);
    expect(reads(/turns\//)[0][0].signal.aborted).toBe(true);
    await vi.advanceTimersByTimeAsync(3100);
    await screen.findByText('Done.');
    expect(screen.queryByText(/Couldn’t refresh this answer/)).toBeNull();
    expect(reads(/conversations\//)).toHaveLength(1);
    expect(reads(/turns\//)).toHaveLength(2);
    expect(writes()).toHaveLength(0);
  });

  it('waits while the tab is hidden and reads when it is visible again', async () => {
    fakes();
    stubConversation(() => detail('running'));
    thread(id(2));
    await screen.findByText('Working on it');
    const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden');
    await vi.advanceTimersByTimeAsync(30_000);
    expect(conversationReads()).toBe(1);
    visibility.mockReturnValue('visible');
    document.dispatchEvent(new Event('visibilitychange'));
    await vi.advanceTimersByTimeAsync(0);
    expect(conversationReads()).toBe(2);
    visibility.mockRestore();
  });

  it('stops when the person leaves the page and on a 403', async () => {
    fakes();
    stubConversation((call) => (call === 3 ? json(403, { code: 'forbidden', message: 'No.' }) : detail('running')));
    const view = thread(id(2));
    await screen.findByText('Working on it');
    await vi.advanceTimersByTimeAsync(7500);
    expect(conversationReads()).toBe(3);
    await screen.findByText('You can’t open this conversation.');
    await vi.advanceTimersByTimeAsync(120_000);
    expect(conversationReads()).toBe(3);
    view.unmount();
    cleanup();
    stubConversation(() => detail('running'));
    const second = thread(id(2));
    await screen.findByText('Working on it');
    const before = conversationReads();
    second.unmount();
    await vi.advanceTimersByTimeAsync(60_000);
    expect(conversationReads()).toBe(before);
  });

  it('after 5 minutes it stops and offers Reload, which reads once and starts again', async () => {
    fakes();
    stubConversation(() => detail('running'));
    thread(id(2));
    await screen.findByText('Working on it');
    await vi.advanceTimersByTimeAsync(5 * 60_000 + 15_000);
    await screen.findByText('Still working. Reload to check again.');
    const settled = conversationReads();
    await vi.advanceTimersByTimeAsync(120_000);
    expect(conversationReads()).toBe(settled);
    fireEvent.click(screen.getByRole('button', { name: 'Reload' }));
    await vi.advanceTimersByTimeAsync(0);
    expect(conversationReads()).toBe(settled + 1);
    expect(screen.queryByText('Still working. Reload to check again.')).toBeNull();
  });
});

describe('asking (AC6, AC11, AC12)', () => {
  it('posts text, a key, source keys and image ids; shows Sending… and then the working card, then the answer', async () => {
    thread(id(11));
    await screen.findByRole('textbox', { name: /Message/ });
    let release!: () => void;
    gate = new Promise((resolve) => (release = resolve));
    type('  How are we doing?  ');
    send();
    expect(await screen.findByText('Sending…')).toBeTruthy();
    expect(document.querySelector('.cmp-chat--person')?.textContent).toContain('How are we doing?');
    release();
    await screen.findByText('Working on it');
    expect(screen.queryByText('Sending…')).toBeNull();
    const [ask] = await sent(/messages$/);
    expect(ask.body).toEqual({ text: 'How are we doing?', idempotency_key: expect.stringMatching(KEY), source_keys: [], image_upload_ids: [] });
    expect(box().value).toBe('');
    await screen.findByText('Here is what the records show for this project.', undefined, { timeout: 15_000 });
  }, 30_000);

  it('blocks empty text and text over 4000 characters, with a count, keeping the typed text', async () => {
    thread(id(11));
    await screen.findByRole('textbox', { name: /Message/ });
    send();
    type('   ');
    send();
    expect(await sent(/messages$/)).toHaveLength(0);
    const long = 'x'.repeat(4001);
    type(long);
    send();
    expect(screen.getByRole('alert').textContent).toMatch(/4,000 characters \(4,001 now\)/);
    expect(box().value).toBe(long);
    expect(await sent(/messages$/)).toHaveLength(0);
  });

  it('suggestions fill the box and never send; the source picker lists labels, allows 5, blocks a 6th and sends keys', async () => {
    thread(id(11));
    await screen.findByRole('textbox', { name: /Message/ });
    fireEvent.click(screen.getByRole('button', { name: 'What is the status of this project?' }));
    expect(box().value).toBe('What is the status of this project?');
    expect(await sent(/messages$/)).toHaveLength(0);
    fireEvent.click(screen.getByRole('button', { name: 'Choose sources' }));
    await screen.findByRole('checkbox', { name: 'Workspace' });
    const labels = ['Workspace', 'Weekly report', 'Milestone handoff', 'Current planning packet', 'Commercial requirements'];
    for (const label of labels) fireEvent.click(screen.getByRole('checkbox', { name: label }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Meeting notes' }));
    expect(screen.getByRole('alert').textContent).toMatch(/Up to 5 sources/);
    expect((screen.getByRole('checkbox', { name: 'Meeting notes' }) as HTMLInputElement).checked).toBe(false);
    send();
    await waitFor(async () => expect(await sent(/messages$/)).toHaveLength(1));
    const [ask] = await sent(/messages$/);
    expect(ask.body.source_keys).toEqual(['a', 'b', 'c', 'd', 'e'].map((c) => 'k'.repeat(63) + c));
    expect(JSON.stringify(ask.body)).not.toMatch(/Workspace|Weekly report/);
  });

  it('a lost answer for a write that did run: the re-read finds the message by its key, so it is shown and not asked again', async () => {
    thread(id(11));
    await screen.findByRole('textbox', { name: /Message/ });
    scenario = 'wdrop';
    type('Is it done?');
    send();
    await screen.findByText('Here is what the records show for this project.');
    expect(box().value).toBe('');
    expect(await sent(/messages$/)).toHaveLength(1);
    expect(screen.queryByText(/couldn’t confirm it was sent/)).toBeNull();
  }, 15_000);

  it('a lost answer for a write that did not run keeps the text and a second press reuses the key', async () => {
    thread(id(11));
    await screen.findByRole('textbox', { name: /Message/ });
    scenario = 'wdrop0';
    type('Is it done?');
    send();
    await screen.findByText(/couldn’t confirm it was sent/);
    expect(box().value).toBe('Is it done?');
    scenario = undefined;
    send();
    await screen.findByText('Working on it');
    const [first, second] = await sent(/messages$/);
    expect(second.body.idempotency_key).toBe(first.body.idempotency_key);
    expect(assistantLiveLog().filter((e: { op: string }) => e.op === 'ask')).toHaveLength(1);
  }, 15_000);

  it('treats an acknowledgement for another message as uncertain and keeps the existing thread draft', async () => {
    thread(id(11));
    await screen.findByRole('textbox', { name: /Message/ });
    override = (_request, url) => url.pathname.endsWith('/messages')
      ? json(202, { message_id: turn(2), status: 'answered', message: { id: turn(2), answer: 'Unrelated answer' } }) : undefined;
    type('Show my priorities');
    send();
    await screen.findByText(/couldn’t confirm it was sent/);
    expect(box().value).toBe('Show my priorities');
    expect(screen.queryByText('Unrelated answer')).toBeNull();
    expect(writes()).toHaveLength(1);
    expect(reads(/conversations\//)).toHaveLength(2);
  });

  it('the assistant not being set up reads plainly, not as an error, and keeps the question', async () => {
    thread(id(11));
    await screen.findByRole('textbox', { name: /Message/ });
    scenario = 'unset';
    type('Hello?');
    send();
    expect(await screen.findByText('The assistant isn’t set up yet.')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(box().value).toBe('Hello?');
    expect(document.body.textContent).not.toMatch(/configured model|OPENROUTER/i);
  });

  it('403 on a send shows the restricted note and takes the composer away; 429 and 409 keep the text', async () => {
    thread(id(11));
    await screen.findByRole('textbox', { name: /Message/ });
    scenario = '429';
    type('One');
    send();
    await screen.findByText('Too many questions. Wait a moment.');
    expect(box().value).toBe('One');
    scenario = '409';
    send();
    await screen.findByText('Someone changed this since you opened it.');
    expect(box().value).toBe('One');
    scenario = 'w403';
    send();
    await screen.findByText('You can’t ask questions in this conversation.');
    expect(screen.queryByRole('textbox', { name: /Message/ })).toBeNull();
    const count = (await sent(/messages$/)).length;
    await new Promise((resolve) => setTimeout(resolve, 200));
    expect((await sent(/messages$/)).length).toBe(count);
  });

  it('one question at a time: the box waits while an answer is being made', async () => {
    thread(id(9));
    await screen.findByText('Working on it');
    type('Another?');
    send();
    expect(await sent(/messages$/)).toHaveLength(0);
    expect(screen.getByText('Waiting for the current answer before the next question.')).toBeTruthy();
  });
});

describe('images (AC13, AC14)', () => {
  const attach = (files: File[]) => {
    const input = document.querySelector('input[data-cmp-attach]') as HTMLInputElement;
    Object.defineProperty(input, 'files', { value: files, configurable: true });
    fireEvent.change(input);
  };
  const uploads = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST' && /\/files$/.test(new URL(r.url).pathname));

  it('three uploads go to the conversation’s case, a fourth and a 6 MB file are blocked with no request, and the send body carries the kept ids', async () => {
    const make = await useNodeUploads();
    thread(id(1));
    await screen.findByRole('textbox', { name: /Message/ });
    // the seeded conversation 1 is answered, so the composer is free
    attach([make('a.png'), make('b.png'), make('c.png')]);
    await waitFor(() => expect(screen.getAllByRole('img').filter((i) => i.getAttribute('src')?.startsWith('blob:'))).toHaveLength(3));
    await waitFor(() => expect(uploads()).toHaveLength(3));
    expect(uploads().map(([r]) => new URL(r.url).pathname)).toEqual(Array(3).fill(`/api/v1/cases/${caseOf(1)}/files`));
    attach([make('d.png')]);
    expect(screen.getByRole('alert').textContent).toMatch(/Up to 3 images/);
    expect(uploads()).toHaveLength(3);
    fireEvent.click(screen.getByRole('button', { name: 'Remove c.png' }));
    attach([make('huge.png', 'image/png', 6 * 1024 * 1024)]);
    expect(screen.getByRole('alert').textContent).toMatch(/Images can be up to 5 MB/);
    expect(uploads()).toHaveLength(3);
    type('What is in these?');
    await waitFor(() => expect((screen.getByRole('button', { name: 'Send' }) as HTMLButtonElement).getAttribute('aria-disabled')).toBeNull());
    send();
    await waitFor(async () => expect(await sent(/messages$/)).toHaveLength(1));
    expect((await sent(/messages$/))[0].body.image_upload_ids).toEqual([9651, 9652]);
  });

  it('keeps the text, sources, uploaded file and message key for one explicit retry after a send timeout', async () => {
    const make = await useNodeUploads();
    thread(id(7));
    fireEvent.click(await screen.findByRole('button', { name: 'Choose sources' }));
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Workspace' }));
    attach([make('plan.png')]);
    type('Check this plan.');
    const button = screen.getByRole('button', { name: 'Send' });
    await waitFor(() => expect(button.getAttribute('aria-disabled')).toBeNull());
    const initial = reads(/conversations\//).length;
    fakes();
    override = (_request, url) => url.pathname.endsWith('/messages') ? stall() : undefined;
    fireEvent.click(button);
    fireEvent.click(button);
    await vi.advanceTimersByTimeAsync(SEND_TIMEOUT_MS + 100);
    await screen.findByText(/couldn’t confirm it was sent/);
    expect(reads(/conversations\//)).toHaveLength(initial + 1);
    expect(await sent(/messages$/)).toHaveLength(1);
    expect(box().value).toBe('Check this plan.');
    expect(screen.getByRole('button', { name: 'Remove plan.png' })).toBeTruthy();
    override = undefined;
    send();
    await screen.findByText('Working on it');
    const attempts = await sent(/messages$/);
    expect(attempts).toHaveLength(2);
    expect(attempts[0].body).toEqual({ text: 'Check this plan.', idempotency_key: expect.stringMatching(KEY),
      source_keys: ['k'.repeat(63) + 'a'], image_upload_ids: [9651] });
    expect(attempts[1]).toEqual(attempts[0]);
    expect(uploads()).toHaveLength(1);
  });

  it('a 415 shows the server’s message on that chip, does not count, and its id is not sent', async () => {
    const make = await useNodeUploads();
    thread(id(1));
    await screen.findByRole('textbox', { name: /Message/ });
    scenario = 'u415';
    attach([make('bad.png')]);
    await screen.findByText('That kind of file or request is not accepted.');
    scenario = undefined;
    attach([make('ok.png')]);
    await waitFor(() => expect(uploads()).toHaveLength(2));
    type('Look');
    await waitFor(() => expect((screen.getByRole('button', { name: 'Send' }) as HTMLButtonElement).getAttribute('aria-disabled')).toBeNull());
    send();
    await waitFor(async () => expect(await sent(/messages$/)).toHaveLength(1));
    expect((await sent(/messages$/))[0].body.image_upload_ids).toEqual([9651]);
  });

  it('never marks an invalid upload receipt ready', async () => {
    const make = await useNodeUploads();
    thread(id(1));
    await screen.findByRole('textbox', { name: /Message/ });
    override = (_r, url) => url.pathname.endsWith('/files') ? json(201, { upload_id: 'wrong' }) : undefined;
    attach([make('bad.png')]);
    await screen.findByText('We couldn’t confirm this uploaded. Add it again.');
    expect(await sent(/messages$/)).toHaveLength(0);
  });

  it('send waits while an upload is in progress; a lost upload says to add it again and is not resent', async () => {
    const make = await useNodeUploads();
    thread(id(1));
    await screen.findByRole('textbox', { name: /Message/ });
    let release!: () => void;
    gate = new Promise((resolve) => (release = resolve));
    attach([make('slow.png')]);
    type('Hi');
    await waitFor(() => expect(screen.getByRole('status', { name: 'Uploading slow.png' })).toBeTruthy());
    expect((screen.getByRole('button', { name: 'Send' }) as HTMLButtonElement).getAttribute('aria-disabled')).toBe('true');
    release();
    await waitFor(() => expect(screen.queryByRole('status', { name: 'Uploading slow.png' })).toBeNull());
    scenario = 'wdrop';
    attach([make('lost.png')]);
    await screen.findByText('We couldn’t confirm this uploaded. Add it again.');
    expect(uploads()).toHaveLength(2);
  });
});

describe('passing to another agent (AC20)', () => {
  it('opens a completed handoff at the linked message without starting another transfer', async () => {
    override = (_request, url) => {
      if (!url.pathname.endsWith('/conversations/' + id(6))) return;
      const original = assistantLive({ method: 'get', url, persona: 'pm' })[1];
      const message = { ...original.messages[0], transfer_url: '/assistant/' + id(3) + '/' };
      return json(200, { ...original, messages: [message, { ...message, id: turn(7), transfer_url: null }] });
    };
    nav.search = 'assistant_turn=' + turn(6);
    thread(id(6), ['tola', 'chidi']);
    const existing = await screen.findByRole('link', { name: 'Open the transferred conversation' });
    expect(existing.getAttribute('href')).toBe('/assistant/' + id(3));
    expect(document.activeElement?.id).toBe('as-turn-' + turn(6));
    expect(screen.queryByRole('button', { name: /Pass to/ })).toBeNull();
    expect(writes()).toHaveLength(0);
  });

  it('offers no transfer without an authorised target', async () => {
    thread(id(6), ['tola', 'zainab']);
    await screen.findByText('Invoices are prepared by Chidi.');
    expect(screen.queryByRole('button', { name: /Pass to/ })).toBeNull();
    expect(writes()).toHaveLength(0);
  });

  it('offers only the exact named agent and goes to the returned conversation', async () => {
    thread(id(6), ['tola', 'chidi', 'zainab']);
    await screen.findByText('Invoices are prepared by Chidi.');
    expect(screen.queryByRole('button', { name: 'Pass to Tola' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Pass to Zainab' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Pass to Chidi' }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith(`/assistant/${id(30)}`));
    expect((await sent(/transfer$/))[0]).toEqual({ path: `/api/v1/assistant/turns/${turn(6)}/transfer`, body: { agent: 'chidi' } });
  });

  it('a 403 says it cannot be passed to that assistant; no button without a transfer link', async () => {
    thread(id(6), ['tola', 'chidi']);
    await screen.findByText('Invoices are prepared by Chidi.');
    scenario = 'w403';
    fireEvent.click(screen.getByRole('button', { name: 'Pass to Chidi' }));
    await screen.findByText('You can’t pass this to that assistant.');
    cleanup();
    thread(id(1), ['tola', 'chidi']);
    await screen.findByText('The report is drafted and waiting for the PMO review.');
    expect(screen.queryByRole('button', { name: /Pass to/ })).toBeNull();
  });
});

describe('a draft with no draft link', () => {
  it('answer text that says start work offers no Start control (AC24)', async () => {
    override = (_r, url) => {
      if (url.pathname !== `/api/v1/assistant/conversations/${id(1)}`) return undefined;
      const base = assistantLive({ method: 'get', url, persona: 'pm' })[1];
      return json(200, { ...base, messages: [{ ...base.messages[0], answer: 'Start work now. A draft is ready.', draft_url: null }] });
    };
    thread(id(1));
    await screen.findByText('Start work now. A draft is ready.');
    expect(screen.queryByRole('button', { name: /start work/i })).toBeNull();
    expect(reads(/\/draft/)).toHaveLength(0);
  });
});

describe('the draft (AC16 to AC19)', () => {
  const open = async (n: number) => {
    const reread = vi.fn(async () => undefined);
    render(<DraftPanel turnId={turn(n)} caseId={caseOf(n)} reread={reread} />);
    await screen.findByRole('textbox', { name: 'Work reference' });
    return reread;
  };
  const fillPlanning = async () => {
    fireEvent.change(screen.getByRole('textbox', { name: 'Work reference' }), { target: { value: 'PLAN-7' } });
    await waitFor(() => expect(screen.getByRole('combobox', { name: 'Planning packet' })).toBeTruthy());
    await waitFor(() => expect(reads(/draft-options/).length).toBeGreaterThan(1));
    pick('Planning packet', 'Planning packet v3');
  };
  const startButton = () => screen.getByRole('button', { name: 'Start work' }) as HTMLButtonElement;
  const saveButton = () => screen.getByRole('button', { name: 'Save draft' }) as HTMLButtonElement;

  it('Start is disabled until saved; the start body carries the saved version; editing after a save disables it again', async () => {
    await open(5);
    expect(startButton().disabled).toBe(true);
    expect(screen.getByText(/Save the draft first/)).toBeTruthy();
    await fillPlanning();
    fireEvent.click(saveButton());
    await waitFor(() => expect(startButton().disabled).toBe(false));
    expect((await sent(/draft$/))[0].body).toEqual({ line: 'planning/v1', case_revision: 7, draft_version: null, draft: { reference: 'PLAN-7', packet: 9650 } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Work reference' }), { target: { value: 'PLAN-8' } });
    expect(startButton().disabled).toBe(true);
    fireEvent.change(screen.getByRole('textbox', { name: 'Work reference' }), { target: { value: 'PLAN-7' } });
    expect(startButton().disabled).toBe(false);
    fireEvent.click(startButton());
    await screen.findByText(/Work started/);
    expect((await sent(/start$/))[0].body).toEqual({ line: 'planning/v1', case_revision: 7, draft_version: 1, draft: { reference: 'PLAN-7', packet: 9650 } });
    expect(screen.getByRole('link', { name: 'Open the work item' }).getAttribute('href')).toBe('/work/9601');
    expect(screen.queryByRole('button', { name: 'Start work' })).toBeNull();
  });

  it('a second save sends the new version; Show more loads the next page of choices', async () => {
    await open(5);
    await fillPlanning();
    fireEvent.click(saveButton());
    await waitFor(() => expect(startButton().disabled).toBe(false));
    fireEvent.change(screen.getByRole('textbox', { name: 'Work reference' }), { target: { value: 'PLAN-9' } });
    fireEvent.click(saveButton());
    await waitFor(async () => expect(await sent(/draft$/)).toHaveLength(2));
    expect((await sent(/draft$/))[1].body.draft_version).toBe(1);
    fireEvent.click(screen.getByRole('button', { name: 'Show more' }));
    await waitFor(() => expect(reads(/draft-options/).some(([r]) => new URL(r.url).searchParams.get('before') === '9649')).toBe(true));
    fireEvent.click(screen.getByRole('combobox', { name: 'Planning packet' }));
    expect(screen.getByRole('option', { name: 'Planning packet v1' })).toBeTruthy();
  });

  it('a 409 locks the form with Reload and sends nothing more; Reload reads the draft again', async () => {
    await open(5);
    await fillPlanning();
    scenario = 'w409';
    fireEvent.click(saveButton());
    await screen.findByText('This draft is out of date. Reload to see the latest.');
    expect(screen.queryByRole('button', { name: 'Start work' })).toBeNull();
    expect((screen.getByRole('textbox', { name: 'Work reference' }) as HTMLInputElement).disabled).toBe(true);
    expect(await sent(/draft$/)).toHaveLength(1);
    scenario = undefined;
    fireEvent.click(screen.getByRole('button', { name: 'Reload' }));
    await waitFor(() => expect((screen.getByRole('textbox', { name: 'Work reference' }) as HTMLInputElement).disabled).toBe(false));
    expect(await sent(/draft$/)).toHaveLength(1);
  });

  it('a 409 on start locks it too; a 403 and a 422 say their own words', async () => {
    await open(5);
    await fillPlanning();
    fireEvent.click(saveButton());
    await waitFor(() => expect(startButton().disabled).toBe(false));
    scenario = 'w403';
    fireEvent.click(startButton());
    await screen.findByText('You can’t start this work.');
    scenario = 'w422';
    fireEvent.click(startButton());
    await screen.findAllByText('Enter a work reference.');
    scenario = 'w409';
    fireEvent.click(startButton());
    await screen.findByText('This draft is out of date. Reload to see the latest.');
    expect(await sent(/start$/)).toHaveLength(3);
    expect(document.body.textContent).not.toMatch(/Your role does not allow this/);
  });

  it('a lost start answer says so and offers Reload; nothing is resent', async () => {
    await open(5);
    await fillPlanning();
    fireEvent.click(saveButton());
    await waitFor(() => expect(startButton().disabled).toBe(false));
    scenario = 'wdrop';
    fireEvent.click(startButton());
    await screen.findByText('We couldn’t confirm that this happened. Check the page before trying again.');
    expect(await sent(/start$/)).toHaveLength(1);
  });

  it('a message already started loads the started state with no Start button', async () => {
    thread(id(8));
    expect(await screen.findByText(/Work started/)).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Open the work item' }).getAttribute('href')).toBe('/work/9601');
    expect(screen.queryByRole('button', { name: 'Start work' })).toBeNull();
  });

  it('the invoice draft uses the project’s intake sources, shows Not provided for empty fields and keeps the mode', async () => {
    await open(10);
    await waitFor(() => expect(reads(/intake-sources/).length).toBe(4));
    expect(screen.getAllByText('Not provided').length).toBeGreaterThan(1);
    expect(screen.getByRole('combobox', { name: 'Mode' }).textContent).toMatch(/Completion/);
    expect(document.body.textContent).not.toMatch(/\b9660\b/);
  });

  it('a draft line this screen does not edit shows no form and no Start button', async () => {
    override = (_r, url) =>
      url.pathname.endsWith('/draft') ? json(200, { line: 'commercial/v1', case_id: caseOf(5), case_revision: 7, draft_version: null, draft: null, started_work_id: null, django_url: '/x/' }) : undefined;
    render(<DraftPanel turnId={turn(5)} caseId={caseOf(5)} reread={vi.fn()} />);
    await screen.findByText('This draft can’t be edited here.');
    expect(screen.queryByRole('button', { name: /start work|save draft/i })).toBeNull();
    expect(screen.queryByRole('textbox')).toBeNull();
  });
});

describe('the feature talks only to the live operations (AC21)', () => {
  it('no mention search and no v7 upload route remain in the feature', async () => {
    const { execSync } = await import('node:child_process');
    const found = (() => {
      try {
        return execSync('grep -rn "mentions\\|/assistant/uploads" src/features/assistant', { cwd: process.cwd() }).toString();
      } catch {
        return '';
      }
    })();
    expect(found).toBe('');
  });
});

describe('actionable chat', () => {
  function home(agent: 'chidi' | 'tola', handoff?: (data?: Conversation) => void) {
    const list = emptyList();
    render(
      <AssistantContext.Provider value={{ me: { name: 'Ayo Adele', destinations: [] } as unknown as Me, agents: [agent], list, handoff, openNew: vi.fn(), showList: vi.fn() }}>
        <AssistantHome />
      </AssistantContext.Provider>,
    );
  }
  const detail = () => assistantLive({ method: 'get', url: new URL('http://x/api/v1/assistant/conversations/' + id(1)), persona: 'pm' })[1];
  const first = () => detail().messages[0];
  const report = (key: string) => ({
    kind: 'reports', title: 'November workbook', status: 'Draft', refresh: false, as_of: '2026-11-26T09:00:00Z',
    metrics: [{ label: 'Cash received', value: '₦1,200', detail: 'Matched' }, { label: 'October costs', value: 'Unknown', detail: 'Needs evidence' }],
    links: [
      { label: 'Download Excel', url: '/api/v1/assistant/turns/' + key + '/download', download: true },
      { label: 'Open Finance', url: '/finance/reports', download: false },
      { label: 'External', url: '//invalid.example', download: false },
      { label: 'Another download', url: '/api/v1/assistant/turns/' + turn(3) + '/download', download: true },
    ],
    suggestions: ['Generate with gaps'],
  });

  it('greets people by name, without using email addresses or technical usernames', () => {
    expect(hello('chidi', 'Ọlá')).toMatch(/^Hi Ọlá/);
    expect(hello('chidi', 'user@example.com')).toBe('What do you need from Finance?');
    expect(hello('tola', 'tola_demo')).toBe('What should we move forward?');
  });

  it('copies a stale confirmation for review without replaying it against the current proposal', async () => {
    const previous = { ...first(), status: 'source_changed', question: 'Yes', answer: null, sources: [] };
    const current = { ...first(), id: turn(2), question: 'Prepare another report', answer: 'Proceed with these gaps?',
      result: { ...report(turn(2)), status: 'Your confirmation', links: [] } };
    override = (_request, url) => url.pathname.endsWith('/conversations/' + id(1))
      ? json(200, { ...detail(), messages: [previous, current] }) : undefined;
    thread(id(1));
    await screen.findByText('Your confirmation');
    fireEvent.click(screen.getByRole('button', { name: 'Edit before sending' }));
    expect(box().value).toBe('Yes');
    expect(document.activeElement).toBe(box());
    expect(writes()).toHaveLength(0);
    type('Which records are missing?');
    send();
    await waitFor(() => expect(writes()).toHaveLength(1));
    const [reviewed] = await sent(/messages$/);
    expect(reviewed.body).toEqual({ text: 'Which records are missing?', idempotency_key: expect.stringMatching(KEY), source_keys: [], image_upload_ids: [] });
  });

  it('navigates earlier questions without sending them again or disturbing the draft', async () => {
    override = (_r, url) => {
      if (url.pathname.endsWith('/conversations/' + id(1))) return json(200, {
        ...detail(), messages: Array.from({ length: 7 }, (_, index) => ({
          ...first(), id: turn(index + 1), question: 'Question ' + (index + 1),
        })),
      });
    };
    thread(id(1));
    const jumps = await screen.findByRole('navigation', { name: 'In this chat' });
    expect(within(jumps).getAllByRole('button')).toHaveLength(5);
    type('Keep this draft');
    fireEvent.click(within(jumps).getByRole('button', { name: /Question 3/ }));
    expect(document.activeElement?.id).toBe('as-turn-' + turn(3));
    expect(box().value).toBe('Keep this draft');
    expect(writes()).toHaveLength(0);
  });

  it.each([
    ['chidi', 'agent=chidi&process=F01', 'Explain F01'],
    ['tola', 'agent=tola&process=P63&track=1', 'Track P63'],
    ['chidi', 'agent=tola&process=P01', ''],
    ['chidi', 'agent=chidi&process=F46', ''],
    ['tola', 'agent=tola&process=P01%20send%20invoice', ''],
  ] as const)('opens the %s guide as an editable question only, using %s', (agent, query, expected) => {
    nav.search = query;
    home(agent);
    expect(box().value).toBe(expected);
    type('A different question');
    expect(box().value).toBe('A different question');
    expect(writes()).toHaveLength(0);
  });

  it('greets the person and makes an action editable before the first Send creates a thread', async () => {
    home('chidi');
    expect(await screen.findByRole('heading', { name: /Hi Ayo.*Finance/ })).toBeTruthy();
    expect(screen.queryByRole('group', { name: 'Talk to' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /Prepare a report/ }));
    expect(box().value).toBe('Generate a report for me');
    expect(writes()).toHaveLength(0);
    type('Generate a report for last month');
    let release!: () => void;
    gate = new Promise((resolve) => (release = resolve));
    const submit = screen.getByRole('button', { name: 'Send' });
    fireEvent.click(submit);
    fireEvent.click(submit);
    release();
    await waitFor(() => expect(nav.push).toHaveBeenCalledTimes(1));
    const calls = await sent();
    expect(calls).toHaveLength(1);
    const opening = calls[0].path.split('/').at(-2);
    expect(opening).toMatch(KEY);
    expect(calls[0].path).toBe('/api/v1/assistant/conversations/' + opening + '/messages');
    expect(nav.push).toHaveBeenCalledWith('/assistant/' + opening);
    expect(calls[0].body).toEqual({
      open_with: 'chidi', text: 'Generate a report for last month',
      idempotency_key: expect.stringMatching(KEY), source_keys: [], image_upload_ids: [],
    });
    expect(calls[0].body.idempotency_key).not.toBe(opening);
    expect(writes()[0][0].headers.get('X-CSRFToken')).toBe('t');
    expect(reads(/conversations/)).toHaveLength(0);
  });

  it('recovers the exact first message by one compact read after a committed write loses its response', async () => {
    const handoff = vi.fn<(data?: Conversation) => void>();
    home('tola', handoff);
    scenario = 'wdrop';
    type('Where is my project?');
    send();
    await waitFor(() => expect(nav.push).toHaveBeenCalledTimes(1));
    const [write] = await sent();
    const opening = write.path.split('/').at(-2);
    expect(writes()).toHaveLength(1);
    const lookups = reads(/conversations\//);
    expect(lookups).toHaveLength(1);
    const read = new URL(lookups[0][0].url);
    expect(read.pathname).toBe('/api/v1/assistant/conversations/' + opening);
    expect(read.searchParams.get('compact')).toBe('1');
    expect(nav.push).toHaveBeenCalledWith('/assistant/' + opening);
    expect(handoff.mock.calls[0][0]).toMatchObject({
      conversation_id: opening, agent: 'tola', scope: 'department',
      messages: [{ id: write.body.idempotency_key, question: 'Where is my project?', status: 'running' }],
    });
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it.each(['wdrop0', 'wdrop'])('after %s an explicit retry keeps both IDs when the read cannot confirm delivery', async (failure) => {
    home('chidi');
    scenario = failure;
    if (failure === 'wdrop') {
      override = (request) => request.method === 'GET' ? json(503, { code: 'unavailable', message: 'Offline' }) : undefined;
    }
    fireEvent.click(await screen.findByRole('button', { name: /My priorities.*Ask/ }));
    await screen.findByText(/couldn’t confirm it was sent/);
    expect(box().value).toBe('What do I have left to do?');
    expect(nav.push).not.toHaveBeenCalled();
    expect(writes()).toHaveLength(1);
    expect(reads(/conversations\//)).toHaveLength(1);
    scenario = undefined;
    override = undefined;
    send();
    await waitFor(() => expect(nav.push).toHaveBeenCalledTimes(1));
    const calls = await sent();
    expect(calls).toHaveLength(2);
    expect(calls[1]).toEqual(calls[0]);
    expect(assistantLiveLog().map((entry: { op: string }) => entry.op)).toEqual(['create', 'ask']);
  });

  it('times out a stalled opening and its compact check, then reuses both IDs only when Send is pressed again', async () => {
    fakes();
    home('chidi');
    override = stall;
    type('Which reports are ready?');
    send();
    await vi.advanceTimersByTimeAsync(SEND_TIMEOUT_MS + 100);
    await screen.findByText('Checking whether your message arrived…');
    expect(screen.queryByText(/Sending your question/)).toBeNull();
    expect(nav.push).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(READ_TIMEOUT_MS);
    await screen.findByText(/couldn’t confirm it was sent/);
    expect(writes()).toHaveLength(1);
    expect(writes()[0][0].signal.aborted).toBe(true);
    const checks = reads(/conversations\//);
    expect(checks).toHaveLength(1);
    expect(checks[0][0].signal.aborted).toBe(true);
    expect(new URL(checks[0][0].url).searchParams.get('compact')).toBe('1');
    expect(box().value).toBe('Which reports are ready?');
    expect(nav.push).not.toHaveBeenCalled();
    override = undefined;
    send();
    await waitFor(() => expect(nav.push).toHaveBeenCalledTimes(1));
    const calls = await sent();
    expect(calls).toHaveLength(2);
    expect(calls[1]).toEqual(calls[0]);
  });

  it('uses a new opening and message key when the question changes after an uncertain write', async () => {
    home('chidi');
    scenario = 'wdrop';
    override = (request) => request.method === 'GET' ? json(503, {}) : undefined;
    type('Prepare the report');
    send();
    await screen.findByText(/couldn’t confirm it was sent/);
    scenario = undefined;
    override = undefined;
    type('Show my priorities');
    send();
    await waitFor(() => expect(nav.push).toHaveBeenCalledTimes(1));
    const [original, changed] = await sent();
    expect(changed.path).not.toBe(original.path);
    expect(changed.body.idempotency_key).not.toBe(original.body.idempotency_key);
    expect(changed.body).toMatchObject({ text: 'Show my priorities', open_with: 'chidi' });
    expect(nav.push).toHaveBeenCalledWith('/assistant/' + changed.path.split('/').at(-2));
  });

  it('keeps a refused first question editable and creates no empty conversation', async () => {
    home('chidi');
    scenario = 'd403';
    type('Check QuickBooks');
    send();
    await screen.findByText('You can’t use this assistant here.');
    expect(box().value).toBe('Check QuickBooks');
    expect(nav.push).not.toHaveBeenCalled();
    expect(assistantLiveLog()).toEqual([]);
    expect(writes()).toHaveLength(1);
    expect(reads(/conversations/)).toHaveLength(0);
  });

  it('shows sign-in if the session expires during the recovery read and never retries the write', async () => {
    home('tola');
    scenario = 'wdrop';
    override = (request) => request.method === 'GET' ? json(401, { code: 'not_signed_in', message: 'Sign in' }) : undefined;
    type('Where is the report?');
    send();
    await screen.findByRole('link', { name: 'Sign in' });
    expect(writes()).toHaveLength(1);
    expect(nav.push).not.toHaveBeenCalled();
  });

  it('hands an immediate Finance answer and its report to the new thread without a hydration read', async () => {
    const handoff = vi.fn<(data?: Conversation) => void>();
    home('chidi', handoff);
    override = async (request, url) => {
      if (!url.pathname.endsWith('/messages')) return;
      const { text, idempotency_key: key } = await request.clone().json();
      const conversation_id = url.pathname.split('/').at(-2);
      const conversation = {
        conversation_id, agent: 'chidi', scope: 'department', case_id: caseOf(2),
        django_url: '/assistant/' + conversation_id, title: 'All your projects',
        updated_at: '2026-11-26T09:00:00Z', last_status: 'answered',
      };
      const message = { ...first(), id: key, question: text, answer: 'Your workbook is ready.', result: report(key) };
      return json(202, { message_id: key, status: 'answered', message, conversation });
    };
    type('Open my latest workbook');
    send();
    await waitFor(() => expect(handoff).toHaveBeenCalledTimes(1));
    const [write] = await sent();
    expect(handoff.mock.calls[0][0]).toMatchObject({
      conversation_id: write.path.split('/').at(-2), last_status: 'answered',
      messages: [{ id: write.body.idempotency_key, answer: 'Your workbook is ready.', result: { title: 'November workbook' } }],
    });
    expect(writes()).toHaveLength(1);
    expect(reads(/assistant/)).toHaveLength(0);
  });

  it('will not hand off an opening for another agent or trust its immediate answer', async () => {
    const handoff = vi.fn<(data?: Conversation) => void>();
    home('chidi', handoff);
    override = async (request, url) => {
      if (!url.pathname.endsWith('/messages')) return;
      const body = await request.clone().json();
      return json(202, {
        conversation: { ...detail(), conversation_id: url.pathname.split('/').at(-2), agent: 'tola', scope: 'department' },
        message_id: body.idempotency_key, status: 'answered', message: { ...first(), id: body.idempotency_key },
      });
    };
    type('Show my priorities');
    send();
    await screen.findByText(/couldn’t confirm it was sent/);
    expect(handoff).not.toHaveBeenCalled();
    expect(nav.push).not.toHaveBeenCalled();
    expect(box().value).toBe('Show my priorities');
    expect(writes()).toHaveLength(1);
  });

  it('hands the server response to the new page without a second conversation read', async () => {
    const handoff = vi.fn<(data?: Conversation) => void>();
    home('chidi', handoff);
    type('What can you see in QuickBooks?');
    send();
    await waitFor(() => expect(nav.push).toHaveBeenCalledTimes(1));
    const initial = handoff.mock.calls[0][0]!;
    expect(initial.messages[0].question).toBe('What can you see in QuickBooks?');
    cleanup();
    const list = emptyList();
    render(
      <AssistantContext.Provider value={{ me: {} as Me, agents: ['chidi'], list, openNew: vi.fn(), showList: vi.fn(), first: initial, handoff }}>
        <ThreadPage id={initial.conversation_id} />
      </AssistantContext.Provider>,
    );
    expect(screen.getByText('Working on it')).toBeTruthy();
    expect(handoff).toHaveBeenLastCalledWith();
    expect(reads(/conversations\/[^/]+$/)).toHaveLength(0);
    await screen.findByText('Here is what the records show for this project.', undefined, { timeout: 5000 });
    expect(reads(/turns\//)).toHaveLength(2);
    type('Show the breakdown');
    send();
    await screen.findByText('Working on it');
    const [opened, resumed] = await sent();
    expect(resumed.path).toBe(opened.path);
    expect(resumed.body).not.toHaveProperty('open_with');
    expect(resumed.body.idempotency_key).not.toBe(opened.body.idempotency_key);
  }, 10000);

  it('offers a fresh topic with the same agent without creating a record on view', async () => {
    thread(id(1));
    const link = await screen.findByRole('link', { name: 'New topic' });
    expect(link.getAttribute('href')).toBe('/assistant?agent=tola');
    expect(writes()).toHaveLength(0);
  });

  it('keeps a restricted payroll review on its approved questions, including an empty menu', async () => {
    const question = 'What are the approved totals in my received staff-cost report?';
    let options: string[] = [];
    override = (_request, url) => {
      if (url.pathname.endsWith('/conversations/' + id(1))) return json(200, {
        ...detail(), agent: 'zainab', questions_only: true, question_options: options, messages: [],
      });
    };
    const initial = thread(id(1));
    await screen.findByText('There are no approved questions for this payroll report.');
    expect(screen.queryByRole('textbox')).toBeNull();
    expect(screen.queryByRole('button', { name: /Dictate|Attach|Send/ })).toBeNull();
    initial.unmount();
    options = [question];
    thread(id(1));
    const choice = await screen.findByRole('button', { name: question });
    expect(screen.queryByRole('textbox')).toBeNull();
    expect(screen.queryByRole('button', { name: /Dictate|Attach/ })).toBeNull();
    fireEvent.click(choice);
    expect(choice.getAttribute('aria-pressed')).toBe('true');
    expect(writes()).toHaveLength(0);
    send();
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await sent())[0].body).toMatchObject({ text: question, source_keys: [], image_upload_ids: [] });
  });

  it('reports server-named tool activity while keeping results private until answered', async () => {
    override = (_request, url) => {
      if (url.pathname.endsWith('/conversations/' + id(1))) return json(200, {
        ...detail(), messages: [{ ...first(), status: 'running', result: { ...report(turn(1)), title: 'Reading QuickBooks', status: 'In progress' } }],
      });
    };
    thread(id(1));
    expect(await screen.findByText(/Reading QuickBooks.*In progress/)).toBeTruthy();
    expect(screen.queryByText('Download Excel')).toBeNull();
    expect(screen.queryByText('Cash received')).toBeNull();
    expect(screen.queryByText('Generate with gaps')).toBeNull();
    expect(screen.queryByText('The report is drafted and waiting for the PMO review.')).toBeNull();
  });

  it('sends a clearly labelled one-click read request from the PMO home', async () => {
    home('tola');
    const starter = await screen.findByRole('button', { name: /Available work.*Ask/ });
    expect(writes()).toHaveLength(0);
    fireEvent.click(starter);
    await waitFor(() => expect(nav.push).toHaveBeenCalledTimes(1));
    expect(writes()).toHaveLength(1);
    expect((await sent(/\/messages$/))[0].body).toMatchObject({ text: 'What can I start?', open_with: 'tola' });
  });

  it('renders an immediate answer without rereading the thread and keeps untrusted text inert', async () => {
    override = async (request, url) => {
      if (!url.pathname.endsWith('/messages')) return;
      const body = await request.clone().json();
      const message = {
        ...first(), id: body.idempotency_key, question: body.text, result: report(body.idempotency_key),
        answer: '**Needs review**\n- Confirm cash\n- Check costs\n\n| Month | Total |\n| --- | ---: |\n| Dec | ₦400 |\n\n<script>donothing()</script>',
      };
      return json(202, { message_id: message.id, status: 'answered', message });
    };
    thread(id(1));
    await screen.findByRole('textbox');
    type('Check the latest report');
    send();
    expect((await screen.findByText('Needs review')).tagName).toBe('STRONG');
    expect(screen.getByText('Check costs').tagName).toBe('LI');
    const grid = screen.getByRole('region', { name: 'November workbook · Table 1' });
    expect(grid.tabIndex).toBe(0);
    expect(within(grid).getByRole('columnheader', { name: 'Total' }).getAttribute('scope')).toBe('col');
    expect(within(grid).getByRole('cell', { name: '₦400' }).classList.contains('num')).toBe(true);
    expect(screen.getByText('<script>donothing()</script>')).toBeTruthy();
    expect(document.querySelector('.as-answer script')).toBeNull();
    expect(screen.getByText('Unknown')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Open Finance' }).getAttribute('href')).toBe('/finance/reports');
    expect(screen.queryByText('External')).toBeNull();
    expect(screen.queryByText('Another download')).toBeNull();
    expect(reads(/conversations\/[^/]+$/)).toHaveLength(1);
    expect(new URL(reads(/conversations\/[^/]+$/)[0][0].url).searchParams.get('compact')).toBe('1');
    expect(reads(/turns\//)).toHaveLength(0);
    fireEvent.click(screen.getByRole('button', { name: 'Generate with gaps' }));
    expect(box().value).toBe('Generate with gaps');
    expect(writes()).toHaveLength(1);
  });

  it('compares signed amounts on a shared zero for each pair and offers an accessible table without another read', async () => {
    const pair = {
      current: 'November 2026', previous: 'October 2026', rows: [
        { label: 'Net income', current: '−₦8.00', previous: '₦16.00', change: '−₦24.00', current_bar: -500, previous_bar: 1000 },
        { label: 'Book cash', current: '₦0.00', previous: '₦0.00', change: 'Unchanged', current_bar: 0, previous_bar: 0 },
      ],
    };
    const result = { ...report(turn(1)), kind: 'books', title: 'Financial overview', comparison: pair };
    override = (_request, url) => {
      if (url.pathname.endsWith('/conversations/' + id(1))) return json(200, { ...detail(), messages: [{ ...first(), result }] });
    };
    thread(id(1));
    const chart = await screen.findByRole('figure');
    const bars = chart.querySelectorAll<HTMLElement>('.as-measure__axis > span');
    expect(Array.from(bars).map(s => [s.style.left, s.style.width])).toEqual([
      ['25%', '25%'], ['50%', '50%'], ['0%', '0%'], ['0%', '0%'],
    ]);
    const readsBefore = reads(/conversations/).length;
    fireEvent.click(within(chart).getByRole('button', { name: 'Show as table' }));
    const table = within(chart).getByRole('table');
    expect(within(table).getAllByRole('columnheader').map(s => s.textContent)).toEqual(['Measure', 'November 2026', 'October 2026', 'Change']);
    expect(within(table).getByText('−₦24.00')).toBeTruthy();
    fireEvent.click(within(chart).getByRole('button', { name: 'Show bars' }));
    expect(within(chart).getByText('Unchanged')).toBeTruthy();
    expect(reads(/conversations/)).toHaveLength(readsBefore);
    expect(writes()).toHaveLength(0);
  });

  it('copies the report with its evidence and downloads only a protected workbook on request', async () => {
    await useNodeUploads();
    const saved: string[] = [];
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) { saved.push(this.download); });
    const writeText = vi.fn<(text: string) => Promise<void>>().mockResolvedValue(undefined);
    const oldClipboard = Object.getOwnPropertyDescriptor(navigator, 'clipboard');
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
    let expired = false;
    try {
      override = (_request, url) => {
        if (url.pathname.endsWith('/conversations/' + id(1))) return json(200, { ...detail(), messages: [{ ...first(), result: report(turn(1)) }] });
        if (url.pathname.endsWith('/download')) return expired ? json(403, {}) : new Response(new Uint8Array([80, 75, 3, 4]), {
          headers: { 'Content-Type': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'Content-Disposition': 'attachment; filename="approved.xlsx"' },
        });
      };
      thread(id(1));
      const reportCard = await screen.findByRole('region', { name: 'November workbook' });
      expect(within(reportCard).getByRole('button', { name: 'Download Excel' })).toBeTruthy();
      fireEvent.click(within(reportCard).getByRole('button', { name: 'Copy report' }));
      await screen.findByText('Copied');
      expect(writeText).toHaveBeenCalledWith(expect.stringContaining('October costs — Unknown — Needs evidence'));
      expect(writeText).toHaveBeenCalledWith(expect.stringContaining('Weekly report'));
      expect(reads(/\/download$/)).toHaveLength(0);
      fireEvent.click(screen.getByRole('button', { name: 'Download Excel' }));
      await waitFor(() => expect(saved).toEqual(['approved.xlsx']));
      await screen.findByText('Download started');
      const request = reads(/\/download$/)[0][0];
      expect(new URL(request.url).pathname).toBe('/api/v1/assistant/turns/' + turn(1) + '/download');
      expect(request.cache).toBe('no-store');
      expect(request.credentials).toBe('same-origin');
      expired = true;
      fireEvent.click(await screen.findByRole('button', { name: 'Download Excel' }));
      await screen.findByText(/couldn’t download this version/);
      expect(screen.queryByText('Download started')).toBeNull();
      expect(saved).toHaveLength(1);
    } finally {
      click.mockRestore();
      if (oldClipboard) Object.defineProperty(navigator, 'clipboard', oldClipboard);
      else Reflect.deleteProperty(navigator, 'clipboard');
    }
  });

  it('saves a private original only as an exact attachment, never inline or from another turn', async () => {
    await useNodeUploads();
    const saved: string[] = [];
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) { saved.push(this.download); });
    const original = (id: string) => '/assistant/turns/' + id + '/finance-original';
    let disposition = 'attachment; filename="PSL-Finance-original-9.pdf"';
    try {
      override = (_request, url) => {
        if (url.pathname.endsWith('/conversations/' + id(1))) return json(200, { ...detail(), messages: [{ ...first(), result: {
          ...report(turn(1)), kind: 'lines', title: 'Finance original', links: [
            { label: 'Download original', url: original(turn(1)), download: true },
            { label: 'Other file', url: original(turn(2)), download: true },
          ],
        } }] });
        if (url.pathname === original(turn(1))) return new Response(new Uint8Array([37, 80, 68, 70, 45]), {
          headers: { 'Content-Type': 'application/octet-stream', 'Content-Disposition': disposition },
        });
      };
      thread(id(1));
      const button = await screen.findByRole('button', { name: 'Download original' });
      expect(screen.queryByText('Other file')).toBeNull();
      expect(reads(/\/finance-original$/)).toHaveLength(0);
      fireEvent.click(button);
      await waitFor(() => expect(saved).toEqual(['PSL-Finance-original-9.pdf']));
      const request = reads(/\/finance-original$/)[0][0];
      expect(request.cache).toBe('no-store');
      expect(request.credentials).toBe('same-origin');
      expect(request.redirect).toBe('error');
      disposition = 'inline; filename="PSL-Finance-original-9.pdf"';
      fireEvent.click(button);
      await screen.findByText(/couldn’t download this version/);
      expect(saved).toHaveLength(1);
    } finally {
      click.mockRestore();
    }
  });

  it.each([
    ['bid', '/api/v1/work/17/bid-submission/pdf/82', 'application/pdf', [37, 80, 68, 70, 45], 'bid.pdf'],
    ['scope', '/api/v1/work/18/sow/pdf', 'application/pdf', [37, 80, 68, 70, 45], 'scope.pdf'],
    ['emergency', '/api/v1/work/19/emergency/report.pdf', 'application/pdf', [37, 80, 68, 70, 45], 'emergency.pdf'],
    ['tracker', '/api/v1/projects/' + id(1) + '/issues/template', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      [80, 75, 3, 4], 'tracker.xlsx'],
    ['original PDF', '/cases/' + id(1) + '/rfp/intake/77/attachment/', 'application/octet-stream',
      [37, 80, 68, 70, 45], 'PSL-received-bid.pdf'],
    ['original Word', '/cases/' + id(1) + '/rfp/intake/78/attachment/', 'application/octet-stream',
      [80, 75, 3, 4], 'PSL-received-bid.docx'],
  ] as const)('downloads the protected %s only when the expected file bytes are returned', async (name, path, type, bytes, expected) => {
    await useNodeUploads();
    const saved: string[] = [];
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) { saved.push(this.download); });
    let invalid = false;
    try {
      override = (_request, url) => {
        if (url.pathname.endsWith('/conversations/' + id(1))) return json(200, { ...detail(), messages: [{ ...first(), result: {
          ...report(turn(1)), kind: 'lines', title: 'Project output',
          links: [{ label: 'Download ' + name, url: path, download: true }],
        } }] });
        if (url.pathname === path.replace(/\/$/, '')) return new Response(new Uint8Array(invalid ? [1, 2, 3] : bytes), {
          headers: { 'Content-Type': type, 'Content-Disposition': 'attachment; filename="' + (type === 'application/octet-stream' ? 'private.docx' : expected) + '"' },
        });
      };
      thread(id(1));
      const button = await screen.findByRole('button', { name: 'Download ' + name });
      fireEvent.click(button);
      await waitFor(() => expect(saved).toEqual([expected]));
      invalid = true;
      fireEvent.click(button);
      await screen.findByText(/couldn’t download this version/);
      expect(saved).toHaveLength(1);
    } finally {
      click.mockRestore();
    }
  });

  it('uses a waiting pose for a server-requested decision without suggesting approval', async () => {
    override = (_request, url) => {
      if (url.pathname.endsWith('/conversations/' + id(1))) return json(200, {
        ...detail(), messages: [{ ...first(), answer: 'Review the selected details.',
          result: { ...report(turn(1)), status: 'Check before I proceed', links: [] } }],
      });
    };
    thread(id(1));
    await screen.findByText('Check before I proceed');
    expect(document.querySelector('.as-agent--waiting .psl-tag--person')).toBeTruthy();
    expect(document.querySelector('.as__pose img')?.getAttribute('src')).toBe('/agents/tola-waiting.png');
    expect(document.querySelector('.psl-tag--done, .as-agent--working')).toBeNull();
    expect(writes()).toHaveLength(0);
  });

  it('checks only an older report on request and cannot reopen a prior confirmation or displace a newer reply', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'], shouldAdvanceTime: true });
    const waiting = { ...report(turn(1)), status: 'Preparing', refresh: true, links: [], suggestions: ['Confirm old action'] };
    const newer = { ...first(), id: turn(2), question: 'Advice please', answer: 'Use shorter payment terms.',
      result: { ...waiting, kind: 'guidance', status: 'No company records used', title: 'General guidance',
        metrics: [], refresh: false, suggestions: ['Make it shorter'] } };
    const prior = { ...first(), id: turn(1), result: waiting };
    let ready = false;
    override = (_request, url) => {
      if (url.pathname.endsWith('/conversations/' + id(1))) return json(200, { ...detail(), messages: [prior, newer] });
      if (url.pathname.endsWith('/turns/' + turn(1))) return json(200, ready ? { ...prior, result: report(turn(1)) } : prior);
    };
    thread(id(1));
    const check = await screen.findByRole('button', { name: 'Check progress' });
    expect(screen.getByText('No company records used')).toBeTruthy();
    expect(screen.queryByText('Confirm old action')).toBeNull();
    type('Keep this draft');
    fireEvent.click(check);
    fireEvent.click(check);
    await screen.findByText(/Checked at/);
    await vi.advanceTimersByTimeAsync(13000);
    expect(reads(/turns\//)).toHaveLength(1);
    ready = true;
    fireEvent.click(check);
    await screen.findByRole('button', { name: 'Download Excel' });
    expect(screen.queryByRole('button', { name: 'Check progress' })).toBeNull();
    expect(screen.queryByText('Generate with gaps')).toBeNull();
    expect(screen.getByRole('button', { name: 'Make it shorter' })).toBeTruthy();
    expect(screen.getByText('Use shorter payment terms.')).toBeTruthy();
    expect(box().value).toBe('Keep this draft');
    expect(reads(/turns\//)).toHaveLength(2);
    expect(reads(/conversations\/[^/]+$/)).toHaveLength(1);
    expect(writes()).toHaveLength(0);
  });

  it('monitors a running report, then stops as soon as the latest edition is available', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'], shouldAdvanceTime: true });
    override = (_request, url) => {
      if (url.pathname.endsWith('/conversations/' + id(1))) return json(200, { ...detail(), messages: [{ ...first(), result: { ...report(turn(1)), refresh: true, status: 'In preparation', links: [] } }] });
      if (url.pathname.endsWith('/turns/' + turn(1))) return json(200, { ...first(), result: report(turn(1)) });
    };
    thread(id(1));
    await screen.findByText('In preparation');
    expect(screen.queryByText('Download Excel')).toBeNull();
    await vi.advanceTimersByTimeAsync(3200);
    await screen.findByRole('button', { name: 'Download Excel' });
    await vi.advanceTimersByTimeAsync(12000);
    expect(reads(/turns\//)).toHaveLength(1);
    expect(writes()).toHaveLength(0);
  });

  it.each([
    ['chidi', 'business-unit-reports/81', 'Unit allocation', 'NGN 0'],
    ['tola', 'shared-bids/74/releases/4', 'Published bid', '<b>Shared terms</b>\nhttps://foreign.example'],
  ] as const)('opens %s evidence on demand, denies a stale re-open and never renders source markup', async (agent, suffix, label, value) => {
    const url = '/api/v1/projects/' + caseOf(1) + '/assistant/' + suffix;
    let visible = true;
    override = (request, target) => {
      if (target.pathname.endsWith('/conversations/' + id(1))) {
        return json(200, { ...detail(), agent, messages: [{ ...first(), sources: [{ label, django_url: url }] }] });
      }
      if (target.pathname === url && request.method === 'GET') {
        return visible ? json(200, { title: label, scope: 'Current release only', entries: [{ label: 'Approved entry', value }], secret: 'Private field' })
          : json(404, { code: 'not_found', message: 'Private detail' });
      }
    };
    thread(id(1));
    const action = await screen.findByRole('button', { name: 'View source · ' + label });
    expect(reads(/assistant\/(?:business-unit-reports|shared-bids)\//)).toHaveLength(0);
    fireEvent.click(action);
    await screen.findByText('Current release only');
    const region = screen.getByRole('region', { name: label });
    expect(region.textContent).toContain(value);
    expect(region.querySelector('a, b, script')).toBeNull();
    expect(region.textContent).not.toContain('Private field');
    expect(reads(/assistant\/(?:business-unit-reports|shared-bids)\//)[0][0].cache).toBe('no-store');
    fireEvent.click(screen.getByRole('button', { name: 'Close source · ' + label }));
    expect(screen.queryByText('Current release only')).toBeNull();
    visible = false;
    fireEvent.click(screen.getByRole('button', { name: 'View source · ' + label }));
    await screen.findByText(/I couldn’t open this source/);
    expect(screen.queryByText('Approved entry')).toBeNull();
    expect(screen.queryByText('Private detail')).toBeNull();
    expect(writes()).toHaveLength(0);
  });

  it('shows no action for malformed, cross-project, wrong-agent or unsupported evidence metadata', async () => {
    const root = '/api/v1/projects/' + caseOf(1) + '/assistant/';
    const share = root + 'shared-bids/74/releases/9';
    const sources = [share.replace(caseOf(1), caseOf(2)), share + '?next=/my-work', share + '/edit', share.replace('/74/', '/0/'),
      root + 'business-unit-reports/83', root + 'other/4'].map((django_url, i) => ({ label: 'Source ' + i, django_url }));
    override = (_r, url) => {
      if (url.pathname.endsWith('/conversations/' + id(1))) return json(200, {
        ...detail(), messages: [{ ...first(), sources }],
      });
    };
    thread(id(1));
    fireEvent.click(await screen.findByText('View 6 sources'));
    expect(await screen.findByText('Source 0')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /View source ·/ })).toBeNull();
    expect(screen.queryByRole('link', { name: /Source \d/ })).toBeNull();
    expect(reads(/projects\/.+\/assistant\//)).toHaveLength(0);
  });

  it('shows a plain explanation when a department bid no longer has readable text', async () => {
    const url = '/api/v1/projects/' + caseOf(2) + '/assistant/shared-bids/31/releases/7';
    override = (_request, target) => {
      if (target.pathname.endsWith('/conversations/' + id(1))) return json(200, {
        ...detail(), scope: 'department', messages: [{ ...first(), sources: [{ label: 'Bid', django_url: url }] }],
      });
      if (target.pathname === url) return json(200, { title: 'Shared bid', scope: 'Current release', entries: [] });
    };
    thread(id(1));
    fireEvent.click(await screen.findByRole('button', { name: 'View source · Bid' }));
    expect(await screen.findByText('There’s no readable text in this release.')).toBeTruthy();
    expect(writes()).toHaveLength(0);
  });

  it('offers a follow-up with Chidi until a document is selected and after it is removed', async () => {
    const make = await useNodeUploads();
    override = (_request, url) => {
      if (url.pathname.endsWith('/conversations/' + id(1))) return json(200, {
        ...detail(), agent: 'chidi', messages: [{ ...first(), result: { ...report(turn(1)), upload_case_id: caseOf(5) } }],
      });
    };
    thread(id(1));
    await screen.findByRole('button', { name: 'Attach documents' });
    expect(box().placeholder).toBe('Reply to Chidi…');
    fireEvent.change(document.querySelector('input[data-cmp-attach]')!, { target: { files: [make('ledger.pdf', 'application/pdf')] } });
    await waitFor(() => expect(screen.queryByRole('status', { name: 'Uploading ledger.pdf' })).toBeNull());
    expect(box().placeholder).toBe('Add a note about the files…');
    fireEvent.click(screen.getByRole('button', { name: 'Remove ledger.pdf' }));
    expect(box().placeholder).toBe('Reply to Chidi…');
    expect(await sent(/\/messages$/)).toHaveLength(0);
  });

  it('sends only document IDs from the exact server-selected case, bounded by number and size', async () => {
    const make = await useNodeUploads();
    override = (_request, url) => {
      if (url.pathname.endsWith('/conversations/' + id(1))) return json(200, {
        ...detail(), messages: [{ ...first(), result: { ...report(turn(1)), upload_case_id: caseOf(5) } }],
      });
    };
    thread(id(1));
    await screen.findByRole('button', { name: 'Attach documents' });
    const choose = (files: File[]) => fireEvent.change(document.querySelector('input[data-cmp-attach]')!, { target: { files } });
    expect(screen.queryByRole('button', { name: 'Choose sources' })).toBeNull();
    choose([make('photo.png', 'image/png')]);
    expect(screen.getByText(/Choose a document in the requested format/)).toBeTruthy();
    expect(box().placeholder).toBe('Reply to Tola…');
    expect(writes()).toHaveLength(0);
    choose([make('huge.pdf', 'application/pdf', 5 * 1024 * 1024 + 1)]);
    expect(screen.getByText(/Documents can be up to 5 MB/)).toBeTruthy();
    expect(writes()).toHaveLength(0);
    choose([1, 2, 3, 4].map((n) => make('minutes' + n + '.pdf', 'application/pdf')));
    expect(screen.getByText('Up to 3 documents')).toBeTruthy();
    type('Use these files');
    await waitFor(() => expect(screen.getByRole('button', { name: 'Send' }).hasAttribute('aria-disabled')).toBe(false));
    send();
    await waitFor(() => expect(writes()).toHaveLength(4));
    expect((await sent(/\/files$/)).map((entry) => entry.path)).toEqual(Array(3).fill('/api/v1/cases/' + caseOf(5) + '/files'));
    const body = (await sent(/\/messages$/))[0].body;
    expect(body.image_upload_ids).toEqual([]);
    expect((body.file_upload_ids as number[]).sort()).toEqual([9651, 9652, 9653]);
    expect(JSON.stringify(body)).not.toContain('.pdf');
  });

  it('allows attaching a document in free-form Chidi or Tola chat without a prior upload_case_id', async () => {
    const make = await useNodeUploads();
    override = (_request, url) => {
      if (url.pathname.endsWith('/conversations/' + id(1))) return json(200, {
        ...detail(), agent: 'chidi', messages: [first()],
      });
    };
    thread(id(1));
    await screen.findByRole('button', { name: 'Attach images' });
    const input = document.querySelector('input[data-cmp-attach]') as HTMLInputElement;
    expect(input.accept).toContain('.pdf');
    fireEvent.change(input, { target: { files: [make('usage.csv', 'text/csv')] } });
    await waitFor(() => expect(screen.queryByRole('status', { name: 'Uploading usage.csv' })).toBeNull());
    type('Summarise this usage file');
    await waitFor(() => expect(screen.getByRole('button', { name: 'Send' }).hasAttribute('aria-disabled')).toBe(false));
    send();
    await waitFor(async () => expect(await sent(/\/messages$/)).toHaveLength(1));
    expect((await sent(/\/files$/)).map((entry) => entry.path)).toEqual(['/api/v1/cases/' + caseOf(1) + '/files']);
    const body = (await sent(/\/messages$/))[0].body;
    expect(body.image_upload_ids).toEqual([]);
    expect(body.file_upload_ids).toEqual([9651]);
  });

  it('opens the full slash command card on / with /close and /digest and supports drag-and-drop document upload', async () => {
    const make = await useNodeUploads();
    override = (_request, url) => {
      if (url.pathname.endsWith('/conversations/' + id(1))) return json(200, {
        ...detail(), agent: 'chidi', messages: [first()],
      });
    };
    thread(id(1));
    await screen.findByRole('button', { name: 'Attach images' });
    type('/');
    const listbox = await screen.findByRole('listbox', { name: 'Quick commands' });
    expect(listbox.textContent).toContain('Chidi · Finance commands');
    expect(listbox.textContent).toContain('/close');
    expect(listbox.textContent).toContain('Month-end close checklist');
    const boxEl = document.querySelector('.cmp-composer__box')!;
    fireEvent.drop(boxEl, { dataTransfer: { types: ['Files'], files: [make('close.csv', 'text/csv')] } });
    await waitFor(() => expect(screen.queryByRole('status', { name: 'Uploading close.csv' })).toBeNull());
    expect((await sent(/\/files$/)).map((entry) => entry.path)).toEqual(['/api/v1/cases/' + caseOf(1) + '/files']);
  });
});
