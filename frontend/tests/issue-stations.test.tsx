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
  it('an internal owner posts an update with no proof: the proof is optional and no evidence id is sent', async () => {
    await open(7901);
    expect((await screen.findAllByText('Proof · optional')).length).toBeGreaterThan(0);
    const post = () => screen.getAllByRole('button', { name: 'Post update' }).at(-1) as HTMLButtonElement;
    expect(post().disabled).toBe(true);
    fireEvent.click(screen.getByRole('radio', { name: 'Acknowledge' }));
    fireEvent.change(screen.getByRole('textbox', { name: /What you found/ }), { target: { value: 'Reproduced on an Android 9 phone.' } });
    await waitFor(() => expect(post().disabled).toBe(false));
    fireEvent.click(post());
    await waitFor(() => expect(writes()).toHaveLength(1));
    const body = JSON.parse(await writes()[0][0].clone().text());
    expect(body).toMatchObject({ action: 'respond', operation: 'acknowledge', note: 'Reproduced on an Android 9 phone.' });
    expect(body).not.toHaveProperty('evidence_id');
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
  it('an acknowledgement keeps the line at the owner’s station: no Done, no CLOSED label, and the history has no raw value', async () => {
    await open(7901);
    fireEvent.click(screen.getByRole('radio', { name: 'Acknowledge' }));
    fireEvent.change(screen.getByRole('textbox', { name: /What you found/ }), { target: { value: 'Seen it' } });
    const post = () => screen.getAllByRole('button', { name: 'Post update' }).at(-1) as HTMLButtonElement;
    await waitFor(() => expect(post().disabled).toBe(false));
    fireEvent.click(post());
    await waitFor(() => expect(writes()).toHaveLength(1));
    await waitFor(() => expect(bar().getAllByRole('listitem')[1].textContent).toMatch(/Owner acknowledges and reports/));
    const items = bar().getAllByRole('listitem').map((li) => li.textContent ?? '');
    expect(items[2]).not.toMatch(/Done/);
    expect(items[1]).not.toMatch(/Done/);
    fireEvent.click(bar().getByRole('button', { name: /Close/ }));
    expect((await screen.findAllByText('Owner acknowledged')).length).toBeGreaterThan(0);
    expect(document.body.textContent).not.toMatch(/CLOSED|\bknown\b/);
  });
  it('Close is the current station once the owner has resolved it, and is labelled ready to close, not CLOSED', async () => {
    await open(7912);
    const items = bar().getAllByRole('listitem').map((li) => li.textContent ?? '');
    expect(items[1]).toMatch(/Done/);
    expect(items[2]).toMatch(/Close.*(Your turn|Waiting)/);
    expect(await screen.findByText('READY TO CLOSE')).toBeTruthy();
    expect(screen.queryByText('CLOSED')).toBeNull();
  });
  it('only a closed issue is labelled CLOSED, and every station is done', async () => {
    await open(7913);
    const items = bar().getAllByRole('listitem').map((li) => li.textContent ?? '');
    expect(items.every((t) => /Done/.test(t))).toBe(true);
    expect(await screen.findByText('CLOSED')).toBeTruthy();
  });
  it('on a phone the bar is the phone bar, with no Keep, Edit or Remove buttons and no source chips', async () => {
    window.matchMedia = ((q: string) => ({ matches: /max-width/.test(q), media: q, addEventListener: () => undefined, removeEventListener: () => undefined, addListener: () => undefined, removeListener: () => undefined, onchange: null, dispatchEvent: () => false })) as never;
    await open(7901);
    expect(document.querySelector('.st-phonebar')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /^(Keep|Edit|Remove)$/ })).toBeNull();
    expect(document.querySelector('.st-source, .sl-chip')).toBeNull();
  });
});

describe('an issue with no owner yet (7903)', () => {
  beforeEach(() => {
    // the phone test above leaves its media query in place: this one is on a desktop
    window.matchMedia = ((q: string) => ({ matches: false, media: q, addEventListener: () => undefined, removeEventListener: () => undefined, addListener: () => undefined, removeListener: () => undefined, onchange: null, dispatchEvent: () => false })) as never;
  });
  const posts = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST' && /\/assignment$/.test(new URL(r.url).pathname));
  const chooseAda = async () => {
    fireEvent.click(await screen.findByRole('combobox', { name: /^Owner/ }));
    fireEvent.click(await screen.findByRole('option', { name: /Ada Okafor/ }));
  };
  it('the banner says "No owner yet" and the right panel’s button is "Set the owner", not "Nothing to record"', async () => {
    await open(7903);
    expect(screen.getByText(/Why it is stuck/).parentElement!.textContent).toMatch(/No owner yet/);
    expect(screen.getByRole('button', { name: 'Set the owner' })).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/Nothing to record on this station from you/);
  });
  it('the owner is chosen from a plain list of people, with no proof asked for, and one request is sent without an evidence id', async () => {
    await open(7903);
    await chooseAda();
    expect(screen.queryByText(/Policy decision|Prd|Proof/)).toBeNull();
    await waitFor(() => expect((screen.getByRole('button', { name: 'Set the owner' }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole('button', { name: 'Set the owner' }));
    await waitFor(() => expect(posts()).toHaveLength(1));
    const body = JSON.parse(await posts()[0][0].clone().text());
    expect(body).toMatchObject({ mode: 'internal', recorder_id: 4, team_key: '', recorder_role: '' });
    expect(body).not.toHaveProperty('evidence_id');
  });
  it('the button is held until a person is chosen', async () => {
    await open(7903);
    expect((screen.getByRole('button', { name: 'Set the owner' }) as HTMLButtonElement).disabled).toBe(true);
    expect(posts()).toHaveLength(0);
  });
  it('the board’s first station holds the same picker', async () => {
    await open(7903);
    fireEvent.click(bar().getByRole('button', { name: /The issue/ }));
    expect(await screen.findByRole('combobox', { name: /^Owner/ })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Set the owner' })).toBeTruthy();
  });
});

describe('the owner reports again after acknowledging (7914, finding 49)', () => {
  it('the update form is back with Progress update and Fixed, and Set an owner is drawn once', async () => {
    await open(7914);
    expect(screen.queryByText('Nothing to record on this station from you.')).toBeNull();
    expect(screen.getByRole('radio', { name: 'Progress update' })).toBeTruthy();
    expect(screen.getByRole('radio', { name: 'Fixed' })).toBeTruthy();
    expect(screen.queryByRole('radio', { name: 'Acknowledge' })).toBeNull();
    expect(screen.getAllByText('Set an owner')).toHaveLength(1);
    expect(writes()).toHaveLength(0);
  });
  it('a progress update is sent with no task and no proof', async () => {
    await open(7914);
    fireEvent.click(screen.getByRole('radio', { name: 'Progress update' }));
    fireEvent.change(screen.getByRole('textbox', { name: /What you found/ }), { target: { value: 'Cause found.' } });
    const post = () => screen.getAllByRole('button', { name: 'Post update' }).at(-1) as HTMLButtonElement;
    await waitFor(() => expect(post().disabled).toBe(false));
    fireEvent.click(post());
    await waitFor(() => expect(writes()).toHaveLength(1));
    const body = JSON.parse(await writes()[0][0].clone().text());
    expect(body).toMatchObject({ action: 'respond', operation: 'progress', task_id: null, task_revision: null });
    expect(body).not.toHaveProperty('evidence_id');
  });
  it('Fixed asks for the proof of the fix, sends it as the fix, and the line moves to Close', async () => {
    await open(7914);
    fireEvent.click(screen.getByRole('radio', { name: 'Fixed' }));
    fireEvent.change(screen.getByRole('textbox', { name: /What you found/ }), { target: { value: 'Patched and deployed.' } });
    const post = () => screen.getAllByRole('button', { name: 'Post update' }).at(-1) as HTMLButtonElement;
    expect(post().disabled).toBe(true);
    fireEvent.click(await screen.findByRole('combobox', { name: /Proof of the fix/ }));
    fireEvent.click(await screen.findByRole('option', { name: /Resolution/ }));
    await waitFor(() => expect(post().disabled).toBe(false));
    fireEvent.click(post());
    await waitFor(() => expect(writes()).toHaveLength(1));
    const body = JSON.parse(await writes()[0][0].clone().text());
    expect(body).toMatchObject({ operation: 'resolve', fix_id: 44, evidence_id: 44, task_id: null });
    await waitFor(() => expect(bar().getAllByRole('listitem')[1].textContent).toMatch(/Done/));
  });
});
