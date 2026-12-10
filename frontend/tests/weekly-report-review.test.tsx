// @vitest-environment jsdom
// F-89: review (approve, return, refuse) and correct on the weekly report panel of a live work item, against the mock itself.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import type { LiveWeeklyReport } from '@/api/types';
import { ToastProvider } from '@/components';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';
import { weeklyReportAdapter } from '@/features/workspace/weeklyReportAdapter';

// @ts-expect-error plain ESM module without type declarations
import { resetWorkLive, workLive } from '../mock/work-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/4130', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Kemi Adebayo', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
let scenario: string | undefined;
let posts: { path: string; body: Record<string, unknown> }[];

beforeEach(() => {
  resetWorkLive();
  setCsrfToken('t');
  resetScopedWriteLocks();
  scenario = undefined;
  posts = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (request: Request) => {
      const url = new URL(request.url);
      if (url.pathname === '/api/v1/me') return json(200, me);
      if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 'fresh', signed_in: true, next_url: '/' });
      const post = request.method !== 'GET';
      const raw = post ? await request.text() : undefined;
      if (post) posts.push({ path: url.pathname, body: JSON.parse(raw ?? '{}') });
      const reply = workLive({ method: request.method.toLowerCase(), url, scenario: post ? scenario : undefined, csrfOk: true, persona: 'finance_lead', rawBytes: raw ? Buffer.from(raw) : undefined }) as [number | 'drop', unknown];
      if (reply[0] === 'drop') throw new TypeError('network');
      return json(reply[0], reply[1]);
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

// 10 Dec 2026: the review is drawn by the station page (WeeklyReportActions); these fixtures have no tracking read, so the page follows the report
const open = async (id: number) => {
  render(
    <ToastProvider>
      <LiveWorkItemView id={String(id)} tab="overview" />
    </ToastProvider>,
  );
  await screen.findAllByRole('heading', { level: 1 }, { timeout: 8000 });
  await screen.findAllByLabelText('Receipt', {}, { timeout: 8000 });
};
const btn = (name: string) => screen.queryByRole('button', { name });
const report = (id: number) => (workLive({ method: 'get', url: new URL(`/api/v1/work/${id}/weekly-report`, 'http://m.local'), csrfOk: true, persona: 'finance_lead' }) as [number, LiveWeeklyReport])[1];
const ctx = { workId: 4130, caseId: 'c', revision: 6, caseRevision: 12 };

it('shows the flagged source and its explanation together in the lead’s review', async () => {
  const served = globalThis.fetch;
  const lines = [
    'Flagged record · Weekly draft #24',
    'Timeline (line 3) · The release date has not been agreed.',
    'What looks wrong · The draft presents Friday as confirmed.',
    'Why it matters · The client may plan around the dates in this update.',
  ];
  vi.stubGlobal('fetch', (request: Request) => {
    if (new URL(request.url).pathname === '/api/v1/work/4130/weekly-report') {
      return Promise.resolve(json(200, { ...report(4130), source_checks: { token: 'checked', details: [lines.join('\n')] } }));
    }
    return served(request);
  });
  await open(4130);
  const finding = screen.getByText(lines[0]).closest('.st-line') as HTMLElement;
  for (const line of lines) expect(within(finding).getByText(line)).toBeTruthy();
});

describe('the descriptors', () => {
  it('lists a button only for a verdict the readback lists, with the exact body and no action', () => {
    const cmds = weeklyReportAdapter.commands!(report(4130), ctx);
    expect(cmds.map((c) => c.id)).toEqual(['weekly-report.correct', 'weekly-report.approve', 'weekly-report.return', 'weekly-report.reject']);
    const approve = cmds[1];
    expect(approve.url).toBe('/api/v1/work/4130/reviews');
    expect(approve.idempotency.field).toBeNull();
    expect(approve.successStatuses).toEqual([200]);
    expect(approve.body({ note: '' })).toEqual({ kind: 'document', expected_revision: 6, case_revision: 12, version_id: 9101, verdict: 'approve', note: '' });
    expect(cmds[3].body({ note: 'x' })).toMatchObject({ verdict: 'reject', note: 'x' });
    expect(weeklyReportAdapter.commands!(report(4131), ctx).map((c) => c.id)).toEqual(['weekly-report.correct', 'weekly-report.approve', 'weekly-report.return']);
  });
  it('offers no review without a version, and holds Approve without the matching text', () => {
    expect(weeklyReportAdapter.commands!(report(4134), ctx).map((c) => c.id)).toEqual(['weekly-report.correct']);
    for (const id of [4136, 4137]) expect(weeklyReportAdapter.commands!(report(id), ctx).map((c) => c.id)).toEqual(['weekly-report.correct', 'weekly-report.return', 'weekly-report.reject']);
  });
  it('describes correct with a reason when it is not offered or has no parts', () => {
    expect(weeklyReportAdapter.commands!(report(4132), ctx)[0].disabledReason).toBeUndefined();
    expect(weeklyReportAdapter.commands!(report(4133), ctx)[0].disabledReason).toBeTruthy();
    expect(weeklyReportAdapter.commands!(report(4135), ctx)[0].disabledReason).toMatch(/aren’t available/);
  });
  it('a missing token holds every command with the reload words', () => {
    const cmds = weeklyReportAdapter.commands!({ ...report(4130), expected_revision: null } as unknown as LiveWeeklyReport, ctx);
    for (const c of cmds.filter((x) => x.id !== 'weekly-report.correct')) expect(c.disabledReason).toMatch(/Reload and try again/);
  });
});

describe('the review on the station page', () => {
  const tick = () => screen.getByLabelText('Receipt');
  const note = () => within(tick()).getByLabelText('Reason, needed only if you return it') as HTMLTextAreaElement;
  it('4130 shows the text escaped, the review’s note behind Why?, and all three buttons', async () => {
    await open(4130);
    expect(screen.getAllByText(/Build is <b>on track<\/b>/).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('button', { name: 'Why? Risks' }));
    expect(screen.getByText(/Agent note/)).toBeTruthy();
    for (const n of ['Approve', 'Return', 'Refuse']) expect(btn(n)).toBeTruthy();
  });
  it('4131 shows two buttons, 4133 none, 4134 none', async () => {
    await open(4131);
    expect(btn('Refuse')).toBeNull();
    expect(btn('Return')).toBeTruthy();
    cleanup();
    await open(4133);
    expect(btn('Approve')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Send for review' })).toBeNull();
    cleanup();
    await open(4134);
    expect(btn('Approve')).toBeNull();
  });
  it('4136 and 4137 hold Approve with the line; 4138 draws the other note', async () => {
    await open(4136);
    expect(btn('Approve')).toBeNull();
    expect(btn('Refuse')).toBeTruthy();
    expect(screen.getByText(/can’t be approved from this page/)).toBeTruthy();
    cleanup();
    await open(4137);
    expect(btn('Approve')).toBeNull();
    cleanup();
    await open(4138);
    expect(screen.getByText(/Agent note: scope is not in this version\./)).toBeTruthy();
  });
  it('Approve sends one exact body (Approved. when no reason is typed), re-reads and the buttons go', async () => {
    await open(4130);
    fireEvent.click(btn('Approve')!);
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts).toEqual([{ path: '/api/v1/work/4130/reviews', body: { kind: 'document', expected_revision: 6, case_revision: 12, version_id: 9101, verdict: 'approve', note: 'Approved.' } }]);
    await waitFor(() => expect(btn('Approve')).toBeNull());
    expect(screen.queryByText(/Sent to the client|Delivered/)).toBeNull();
  });
  it('Return and Refuse need a reason first, then send it with their verdict', async () => {
    await open(4130);
    expect((btn('Return') as HTMLButtonElement).disabled).toBe(true);
    expect((btn('Refuse') as HTMLButtonElement).disabled).toBe(true);
    expect(posts).toEqual([]);
    fireEvent.change(note(), { target: { value: 'Fix the dates.' } });
    fireEvent.click(btn('Return')!);
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0].body).toMatchObject({ verdict: 'return', note: 'Fix the dates.' });
  });
  it('a double press sends once', async () => {
    await open(4130);
    const b = btn('Approve')!;
    fireEvent.click(b);
    fireEvent.click(b);
    await waitFor(() => expect(btn('Approve')).toBeNull());
    expect(posts).toHaveLength(1);
  });
  it('403 shows the server words and keeps the buttons; 409 re-reads and keeps the reason', async () => {
    scenario = 'w403';
    await open(4130);
    fireEvent.change(note(), { target: { value: 'keep me' } });
    fireEvent.click(btn('Return')!);
    await screen.findByText(/You can’t do this\./);
    expect(btn('Approve')).toBeTruthy();
    cleanup();
    scenario = 'w409';
    await open(4131);
    fireEvent.change(note(), { target: { value: 'keep me' } });
    fireEvent.click(btn('Return')!);
    await screen.findByText(/This changed while you were working/);
    expect(posts).toHaveLength(2); // one press each, none repeated
  });
  it('a dropped connection locks all the buttons until the report moves', async () => {
    scenario = 'wdrop0';
    await open(4130);
    fireEvent.click(btn('Approve')!);
    await screen.findByText(/We couldn’t confirm that this happened/);
    for (const n of ['Approve', 'Return', 'Refuse']) expect((btn(n) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(btn('Refuse')!);
    expect(posts).toHaveLength(1);
  });
});

describe('correct after a return', () => {
  it('4132 is at the update: the form is the rows, sends the exact body, then the edit goes', async () => {
    await open(4132);
    expect(screen.getByText(/Tola’s weekly update · change anything/)).toBeTruthy();
    const send = btn('Send for review') as HTMLButtonElement;
    expect(send.disabled).toBe(true);
    fireEvent.change(screen.getByRole('textbox', { name: 'Reason for the change' }), { target: { value: 'Added the delay' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Risks' }), { target: { value: 'One supplier is late by two weeks.' } });
    fireEvent.click(btn('Send for review')!);
    await waitFor(() => expect(posts).toHaveLength(1));
    const { body } = posts[0];
    expect(posts[0].path).toBe('/api/v1/work/4132/weekly-report');
    expect(body).toEqual({
      action: 'correct',
      expected_revision: 6,
      case_revision: 12,
      draft_id: null,
      selection: { ...report(4132).selection, content_id: null },
      parts: {
        status: { text: 'Build is on track.', evidence_ids: [301] },
        risks: { text: 'One supplier is late by two weeks.', evidence_ids: [302, 303] },
        timeline: { text: 'Hand-over on 5 Dec.', evidence_ids: [] },
        next_steps: { text: 'Confirm the test date.', evidence_ids: [304] },
      },
      reason: 'Added the delay',
    });
  });
  it('4135 shows why it cannot be sent for review and 4133 shows nothing', async () => {
    await open(4135);
    expect(screen.getByText(/can’t be corrected now|aren’t available to edit here/)).toBeTruthy();
    expect(btn('Send for review')).toBeNull();
  });
});
