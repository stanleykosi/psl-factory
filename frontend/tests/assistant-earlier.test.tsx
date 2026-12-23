// @vitest-environment jsdom
import { act, fireEvent, render, renderHook, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { Thread } from '@/features/assistant/Thread';
import type { Conversation, Message } from '@/features/assistant/types';
import { useConversation } from '@/features/assistant/useConversation';

vi.mock('next/navigation', () => ({
  usePathname: () => '/assistant',
  useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));

const at = '2026-12-10T16:05:00Z';
const id = (n: number) => '99000000-0000-4000-8000-' + String(n).padStart(12, '0');
const message = (n: number, overrides: Partial<Message> = {}): Message => ({
  id: id(n), question: 'Question ' + n, status: 'answered', answer: 'Answer ' + n, at, sources: [],
  started_at: null, finished_at: at, image_upload_ids: [], started_work_id: null,
  draft_url: null, transfer_url: null, reconciliation_required: false,
  reconciliation_url: null, reconciliation_summary: null, ...overrides,
});
const page = (messages: Message[], more = false): Conversation => ({
  conversation_id: id(100), case_id: id(200), scope: 'project', agent: 'chidi', title: 'Review',
  django_url: '/assistant/' + id(100), updated_at: at, last_status: 'answered', messages,
  available_sources: [], question_options: [], earlier_before: more ? messages[0].id : null,
});
const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), {
  status, headers: { 'Content-Type': 'application/json' },
});
const fetchPage = vi.fn<(request: Request) => Promise<Response>>();
const reload = vi.fn(async () => undefined);
const suggest = vi.fn();
const older = () => screen.getByRole('button', { name: 'Show earlier messages' });
const renderThread = (chat: Conversation) => (
  <div className="as__scroll">
    <Thread conversation={chat} agents={['chidi', 'tola']} onAskDifferent={vi.fn()} onAskAgain={vi.fn()} onReload={reload} onSuggest={suggest} />
  </div>
);

beforeEach(() => {
  fetchPage.mockReset();
  reload.mockClear();
  suggest.mockClear();
  vi.stubGlobal('fetch', fetchPage);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('Earlier messages', () => {
  it('makes no history requests on open or when there is no usable cursor', () => {
    const chat = page([message(1)]);
    const view = render(renderThread(chat));
    for (const cursor of [null, undefined, id(50), 'invalid']) {
      view.rerender(renderThread({ ...chat, earlier_before: cursor }));
      expect(screen.queryByRole('button', { name: 'Show earlier messages' })).toBeNull();
    }
    view.rerender(renderThread(page([message(2)], true)));
    expect(older()).toBeTruthy();
    expect(fetchPage).not.toHaveBeenCalled();
  });

  it('prepends exclusive pages once, anchors the viewport and keeps only the current reply actionable', async () => {
    const result = {
      kind: 'reports', title: 'Earlier statement', status: 'Ready', as_of: at, refresh: true,
      metrics: [{ label: 'Cleared', value: '800', detail: 'Reconciled' }],
      links: [{ label: 'Download file', url: '/api/v1/assistant/turns/' + id(3) + '/report.pdf', download: true }],
      suggestions: ['Confirm release'], upload_case_id: id(200),
    };
    const chat = page([message(4), message(5, {
      result: { ...result, title: 'Today', links: [], refresh: false, suggestions: ['Check again'] },
    })], true);
    const flagged = message(3, {
      started_work_id: 85, transfer_agent: 'tola', transfer_url: '/assistant/' + id(100), draft_url: '/draft/',
      sources: [{ label: 'Ledger', django_url: '/projects/' + id(200) }], result,
    });
    fetchPage.mockResolvedValueOnce(json(page([message(2), flagged], true))).mockResolvedValueOnce(json(page([message(1)])));
    const { container } = render(renderThread(chat));
    const initial = container.querySelector('.as-turn')!;
    const scroller = container.querySelector('.as__scroll')!;
    scroller.scrollTop = 10;
    vi.spyOn(initial, 'getBoundingClientRect').mockImplementation(() =>
      new DOMRect(0, container.querySelectorAll('[data-earlier-turn]').length * 80, 0, 0));
    const button = older();
    fireEvent.click(button);
    fireEvent.click(button);
    await screen.findByText('Recent messages');
    expect(scroller.scrollTop).toBe(170);
    expect(fetchPage).toHaveBeenCalledTimes(1);
    const history = within(screen.getByRole('region', { name: 'Earlier messages' }));
    expect(history.getByText('Ledger')).toBeTruthy();
    expect(history.getByText('Reconciled')).toBeTruthy();
    expect(history.getByText('Answer 3')).toBeTruthy();
    expect(history.queryByText('Confirm release')).toBeNull();
    expect(history.queryByRole('link')).toBeNull();
    expect(history.getAllByRole('button')).toHaveLength(1);
    fireEvent.click(older());
    await history.findByText('Beginning of conversation');
    expect(history.queryByRole('button')).toBeNull();
    expect(screen.getAllByText(/^Question /).map((node) => node.textContent))
      .toEqual(['Question 1', 'Question 2', 'Question 3', 'Question 4', 'Question 5']);
    expect(container.querySelector('.as-turn')).toBe(initial);
    expect(fetchPage.mock.calls.map(([request]) => {
      const url = new URL(request.url);
      return [request.method, url.pathname, url.searchParams.get('compact'), url.searchParams.get('before')];
    })).toEqual([4, 2].map((n) => ['GET', '/api/v1/assistant/conversations/' + id(100), '1', id(n)]));
    fireEvent.click(screen.getByRole('button', { name: 'Check again' }));
    expect(suggest).toHaveBeenCalledWith('Check again');
    expect(reload).not.toHaveBeenCalled();
  });

  it('keeps withheld and pending messages inert and does not expose their earlier payload', async () => {
    const rows = ['held', 'source_changed', 'running', 'queued'].map((status, i) => message(i + 1, {
      status, answer: 'Do not display', sources: [{ label: 'Sensitive source', django_url: '' }],
    }));
    fetchPage.mockResolvedValueOnce(json(page(rows)));
    render(renderThread(page([message(5)], true)));
    fireEvent.click(older());
    await screen.findByText('Beginning of conversation');
    const history = within(screen.getByRole('region', { name: 'Earlier messages' }));
    expect(history.queryByText('Do not display')).toBeNull();
    expect(history.queryByText('Sensitive source')).toBeNull();
    expect(history.queryByRole('button')).toBeNull();
    expect(history.getAllByText('This reply was still in progress.')).toHaveLength(2);
    expect(fetchPage).toHaveBeenCalledTimes(1);
  });

  it.each([401, 403, 404, 409])('drops loaded history and rechecks the conversation after %i', async (status) => {
    fetchPage.mockResolvedValueOnce(json(page([message(2)], true)))
      .mockResolvedValueOnce(json({ code: 'denied', message: 'Private reason' }, status));
    render(renderThread(page([message(3)], true)));
    fireEvent.click(older());
    await screen.findByText('Answer 2');
    fireEvent.click(older());
    await screen.findByText('Earlier messages are no longer available.');
    expect(reload).toHaveBeenCalledTimes(1);
    expect(screen.queryByText('Private reason')).toBeNull();
    expect(screen.queryByText('Answer 2')).toBeNull();
  });

  it.each([
    { ...page([message(2)]), case_id: id(911) },
    { ...page([message(2)]), conversation_id: id(222) },
    { ...page([message(2)]), questions_only: true },
    { ...page([message(2)]), earlier_before: id(3) },
    page([message(2), message(3)]),
  ])('fails closed on scope or cursor changes', async (invalid) => {
    fetchPage.mockResolvedValueOnce(json(invalid));
    render(renderThread(page([message(3)], true)));
    fireEvent.click(older());
    await screen.findByText('Earlier messages are no longer available.');
    expect(screen.queryByText('Answer 2')).toBeNull();
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('retries only on request and discards old pages and any inflight response on a full refresh', async () => {
    let finish!: (value: Response) => void;
    const pending = new Promise<Response>((done) => { finish = done; });
    fetchPage.mockRejectedValueOnce(new TypeError('offline')).mockResolvedValueOnce(json(page([message(2)], true)))
      .mockReturnValueOnce(pending);
    const first = message(3);
    const view = render(renderThread(page([first, message(4)], true)));
    fireEvent.click(older());
    await screen.findByRole('alert');
    expect(fetchPage).toHaveBeenCalledTimes(1);
    fireEvent.click(older());
    await screen.findByText('Answer 2');
    // A normal update of the active turn does not replace the full snapshot.
    view.rerender(renderThread(page([first, message(4, { answer: 'Settled' })], true)));
    expect(screen.getByText('Answer 2')).toBeTruthy();
    fireEvent.click(older());
    await waitFor(() => expect(fetchPage).toHaveBeenCalledTimes(3));
    view.rerender(renderThread(page([message(3), message(4)], true)));
    expect(fetchPage.mock.calls[2][0].signal.aborted).toBe(true);
    await act(async () => { finish(json(page([message(1)]))); });
    expect(screen.queryByText('Answer 2')).toBeNull();
    expect(screen.queryByText('Answer 1')).toBeNull();
    expect(older()).toBeTruthy();
    expect(reload).not.toHaveBeenCalled();
  });

  it('keeps the displaced turn reachable after a new receipt, without shifting again on a poll', () => {
    const chat = page(Array.from({ length: 30 }, (_, i) => message(i + 1)));
    const { result } = renderHook(() => useConversation(chat.conversation_id, undefined, chat));
    act(() => result.current.append(message(31)));
    act(() => result.current.append(message(31, { answer: 'Updated' })));
    const { state } = result.current;
    if (state.status !== 'ready') throw new Error('Missing live thread');
    expect(state.data.messages).toHaveLength(30);
    expect(state.data.messages.at(-1)?.answer).toBe('Updated');
    expect(state.data.earlier_before).toBe(id(2));
    expect(fetchPage).not.toHaveBeenCalled();
  });
});
