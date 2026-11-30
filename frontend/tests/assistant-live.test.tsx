// @vitest-environment jsdom
// F-66: the assistant on the live API (contract 1.24.0), through the mock's own live handler (mock/assistant-live.mjs) so the page,
// the requests and the mock's answers are exercised together. Nothing leaves the process.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import type { Me } from '@/api/types';
import { AssistantContext } from '@/features/assistant/AssistantContext';
import { ConversationList } from '@/features/assistant/ConversationList';
import { DraftPanel } from '@/features/assistant/DraftPanel';
import { NewConversation } from '@/features/assistant/NewConversation';
import { ThreadPage } from '@/features/assistant/ThreadPage';
import { useConversationList } from '@/features/assistant/useConversationList';
// @ts-expect-error plain ESM module without type declarations
import { assistantLive, assistantLiveLog, resetAssistantLive } from '../mock/assistant-live.mjs';
import { useNodeUploads } from './assistant-bridge';

const nav = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/assistant', useRouter: () => ({ replace: vi.fn(), push: nav.push, prefetch: vi.fn() }), useSearchParams: () => new URLSearchParams() }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const id = (n: number) => `96000000-0000-4000-8000-0000000096${String(n).padStart(2, '0')}`;
const turn = (n: number) => `a${String(n).padStart(7, '0')}-0000-4000-8000-0000000096${String(n).padStart(2, '0')}`;
const caseOf = (n: number) => `00000000-0000-4000-8000-0000000096${String(n).padStart(2, '0')}`;
const KEY = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

let scenario: string | undefined;
let override: ((request: Request, url: URL) => Response | Promise<Response> | undefined) | undefined;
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

beforeEach(() => {
  resetAssistantLive();
  scenario = undefined;
  override = undefined;
  gate = null;
  nav.push.mockClear();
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
function thread(conversationId: string, agents = AGENTS) {
  const list = { state: { status: 'ready' as const, items: [], asOf: '2026-11-26T09:00:00Z' }, refresh, retry: vi.fn() };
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
    expect(first.textContent).toMatch(/Project · Updated 26 Nov 10:00 WAT/);
    expect(within(first).getByText('Working')).toBeTruthy();
    expect(within(screen.getByRole('link', { name: /Title 2/ })).getByText('Answered')).toBeTruthy();
    const third = screen.getByRole('link', { name: /Title 3/ });
    expect(third.textContent).toMatch(/Department/);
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

describe('New conversation (AC4, AC5)', () => {
  const open = async (preset?: { agent?: 'tola' | 'chidi' | 'zainab'; caseId?: string }) => {
    const created = vi.fn();
    render(<NewConversation agents={AGENTS} preset={preset} onClose={vi.fn()} onCreated={created} />);
    await waitFor(() => expect(screen.getByRole('combobox', { name: 'Project' })).toBeTruthy());
    return created;
  };
  const start = () => fireEvent.click(screen.getByRole('button', { name: 'Start conversation' }));

  it('cannot start without a project and says why; the project and the switch decide the body', async () => {
    await open();
    expect((screen.getByRole('button', { name: 'Start conversation' }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText('Choose a project first.')).toBeTruthy();
    pick('Project', 'Ojo Foods');
    fireEvent.click(screen.getByRole('radio', { name: 'Tola' }));
    start();
    await waitFor(() => expect(nav.push).toHaveBeenCalled());
    const [body] = await sent(/conversations$/);
    expect(body.body).toEqual({ agent: 'tola', case_id: caseOf(1), idempotency_key: expect.stringMatching(KEY), scope: 'project' });
    expect(nav.push.mock.calls[0][0]).toMatch(/^\/assistant\/96000000-/);
  });

  it('Whole department sends scope department with the chosen project as the anchor', async () => {
    await open({ agent: 'chidi', caseId: caseOf(5) });
    fireEvent.click(screen.getByRole('checkbox', { name: /Whole department/ }));
    start();
    await waitFor(() => expect(nav.push).toHaveBeenCalled());
    expect((await sent(/conversations$/))[0].body).toMatchObject({ agent: 'chidi', case_id: caseOf(5), scope: 'department' });
  });

  it('two quick presses send one request', async () => {
    await open({ caseId: caseOf(1) });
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
    await open({ caseId: caseOf(1) });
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

  it('a 403 says the department-specific words for department scope and the plain ones otherwise; a 422 shows the server message', async () => {
    await open({ caseId: caseOf(1) });
    scenario = 'd403';
    fireEvent.click(screen.getByRole('checkbox', { name: /Whole department/ }));
    start();
    await screen.findByText('You can’t start a department conversation. Choose a project conversation.');
    fireEvent.click(screen.getByRole('checkbox', { name: /Whole department/ }));
    scenario = '403';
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
    cleanup();
    thread(id(2));
    expect(await screen.findByText('Started 26 Nov 10:00 WAT')).toBeTruthy();
    cleanup();
    thread(id(1));
    expect(await screen.findByText('The report is drafted and waiting for the PMO review.')).toBeTruthy();
    expect(screen.getByText('Answered 26 Nov 10:00 WAT')).toBeTruthy();
    expect(screen.getByText('2 images attached')).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/9651|9652/);
  });

  it('held never shows the answer text; source changed and an unknown status have their own words; one focus button', async () => {
    thread(id(4));
    expect(await screen.findByText('I couldn’t complete this. Try again, or check that you still have access to this project.')).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/internal text/);
    expect(screen.getByRole('button', { name: 'Ask a different question' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Ask a different question' }));
    expect(document.activeElement).toBe(box());
    cleanup();
    thread(id(7));
    expect(await screen.findByText('The sources changed while I was working. Ask again.')).toBeTruthy();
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
    override = (_r, url) => (url.pathname === `/api/v1/assistant/conversations/${id(2)}` ? replies(++call) : undefined);
  };
  const detail = (status: string) => json(200, { ...assistantLive({ method: 'get', url: new URL(`http://x/api/v1/assistant/conversations/${id(11)}`), persona: 'pm' })[1], conversation_id: id(2), agent: 'chidi', messages: [{ id: turn(2), question: 'Q?', status, answer: status === 'answered' ? 'Done.' : null, sources: [], at: '2026-11-26T09:00:00Z', started_at: null, finished_at: null, image_upload_ids: [], started_work_id: null, draft_url: null, transfer_url: null }] });
  const conversationReads = () => reads(/conversations\/[^/]+$/).length;
  const fakes = () => vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'], shouldAdvanceTime: true });

  it('reads at 3 s five times, then every 10 s, and stops when the answer arrives', async () => {
    fakes();
    stubConversation((call) => detail(call < 8 ? 'running' : 'answered'));
    thread(id(2));
    await screen.findByText('Working on it');
    await vi.advanceTimersByTimeAsync(1500);
    expect(conversationReads()).toBe(1);
    await vi.advanceTimersByTimeAsync(3000);
    expect(conversationReads()).toBe(2);
    await vi.advanceTimersByTimeAsync(12_000);
    expect(conversationReads()).toBe(6);
    await vi.advanceTimersByTimeAsync(5_500);
    expect(conversationReads()).toBe(6);
    await vi.advanceTimersByTimeAsync(5_000);
    expect(conversationReads()).toBe(7);
    await vi.advanceTimersByTimeAsync(13_000);
    expect(conversationReads()).toBe(8);
    await screen.findByText('Done.');
    await vi.advanceTimersByTimeAsync(60_000);
    expect(conversationReads()).toBe(8);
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
  it('offers only the other agents the person may use and goes to the returned conversation', async () => {
    thread(id(6), ['tola', 'chidi']);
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
