// @vitest-environment jsdom
// 10 Dec 2026 (L06 boards): the issue line's three station pages (The issue, Owner acknowledges and reports, Close) against the
// live-shaped mock (mock/issue-updates-live.mjs): the station bar, read-only past stations, the owner's update form and the phone bar.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { ISSUE_UPDATES_PATH, issueUpdatesLive, resetIssueUpdates } from '../mock/issue-updates-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/7901', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Ada Okafor', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const writes = () => fetchStub.mock.calls.filter(([r]) => r.method !== 'GET' && /issue-followup$/.test(new URL(r.url).pathname));

beforeEach(() => {
  resetScopedWriteLocks();
  resetIssueUpdates();
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
    if (!ISSUE_UPDATES_PATH.test(url.pathname)) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
    const rawBytes = request.method === 'POST' ? Buffer.from(await request.clone().text()) : undefined;
    const [status, body] = issueUpdatesLive({ method: request.method.toLowerCase(), url, scenario: undefined, csrfOk: request.headers.get('X-CSRFToken') === 't', persona: 'finance_lead', rawBytes });
    return json(status, body);
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const open = async (id: number) => {
  render(
    <ToastProvider>
      <LiveWorkItemView id={String(id)} tab="overview" />
    </ToastProvider>,
  );
  await screen.findAllByLabelText('Receipt');
};
const bar = () => within(screen.getByRole('list', { name: /^Issue stations in order/ }));

describe('the issue line’s stations', () => {
  it('the bar shows the board’s three stations and the owner’s is current', async () => {
    await open(7901);
    const items = bar().getAllByRole('listitem').map((li) => li.textContent ?? '');
    expect(items).toHaveLength(3);
    expect(items[0]).toMatch(/The issue/);
    expect(items[1]).toMatch(/Owner acknowledges and reports.*Your turn/);
    expect(items[2]).toMatch(/Close/);
  });
  it('the owner’s update form is on the page and nothing is sent until it is used', async () => {
    await open(7901);
    expect(screen.getAllByText('Post update').length).toBeGreaterThan(0);
    expect(writes()).toHaveLength(0);
  });
  it('a past station opens read only: the issue as logged, no write control', async () => {
    await open(7901);
    fireEvent.click(bar().getByRole('button', { name: /The issue/ }));
    await waitFor(() => expect(screen.queryByRole('button', { name: /Post update|Record the reply/ })).toBeNull());
    expect(screen.getAllByText(/Login fails on older Android phones/).length).toBeGreaterThan(0);
  });
  it('a person who may not act sees the owner station without a write control', async () => {
    await open(7909);
    expect(screen.queryByRole('button', { name: /Post update|Record the reply/ })).toBeNull();
  });
  it('the Close station points to the project’s registers for the two-person closure and offers no one-click close', async () => {
    await open(7901);
    fireEvent.click(bar().getByRole('button', { name: /Close/ }));
    expect(await screen.findByRole('link', { name: /Registers|closure/i })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /^Close the issue$/ })).toBeNull();
    expect(document.body.textContent).not.toMatch(/Not mine|Fix needed by/);
  });
  it('on a phone the bar is the phone bar, with no Keep, Edit or Remove buttons and no source chips', async () => {
    window.matchMedia = ((q: string) => ({ matches: /max-width/.test(q), media: q, addEventListener: () => undefined, removeEventListener: () => undefined, addListener: () => undefined, removeListener: () => undefined, onchange: null, dispatchEvent: () => false })) as never;
    await open(7901);
    expect(document.querySelector('.st-phonebar')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /^(Keep|Edit|Remove)$/ })).toBeNull();
    expect(document.querySelector('.st-source, .sl-chip')).toBeNull();
  });
});
