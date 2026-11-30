// @vitest-environment jsdom
// F-106: management accounts reviews, drafting, publishing, uncertain and verified on the live-shaped mock (mock/accounts-publish.mjs):
// the board router, what each board draws and hides, and the safety rules of the writes (claim, decide, recheck, reassess): one request
// per press, no automatic retry, a verdict outside the read's list is never drawn, no resend control, unknown stays "Not recorded".
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import type { AccountingRead } from '@/features/accounts-intake/model';
import { accountingBoard, decideHeld, jobRows, taskCommands } from '@/features/accounts-intake/publishModel';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { PUBLISH_PATH, publishLive, resetPublishLive } from '../mock/accounts-publish.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/8501', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Tunde Bello', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
let scenario: string | undefined;
let gate: Promise<void> | null = null;
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const writes = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST' && PUBLISH_PATH.test(new URL(r.url).pathname));
const sent = async () => Promise.all(writes().map(async ([r]) => ({ path: new URL(r.url).pathname, body: JSON.parse(await r.clone().text()) as Record<string, unknown> })));

beforeEach(() => {
  resetScopedWriteLocks();
  resetPublishLive();
  scenario = undefined;
  gate = null;
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
    const rawBytes = request.method === 'POST' ? Buffer.from(await request.clone().text()) : undefined;
    if (!PUBLISH_PATH.test(url.pathname)) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
    if (gate && request.method === 'POST') await gate;
    const reply = publishLive({ method: request.method.toLowerCase(), url, scenario, csrfOk: request.headers.get('X-CSRFToken') === 't', persona: 'finance_lead', rawBytes }) as [number | 'drop', unknown];
    if (reply[0] === 'drop') throw new TypeError('network');
    return json(reply[0], reply[1]);
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const open = async (id: number, wait: RegExp | string) => {
  render(
    <ToastProvider>
      <LiveWorkItemView id={String(id)} tab="overview" />
    </ToastProvider>,
  );
  await screen.findAllByText(wait);
};
const read = (id: number) => (publishLive({ method: 'get', url: new URL(`http://mock/api/v1/work/${id}/accounting`), scenario: undefined, csrfOk: true, persona: 'finance_lead' }) as [number, AccountingRead])[1];
const text = () => document.body.textContent ?? '';
const button = (name: string | RegExp) => screen.getByRole('button', { name }) as HTMLButtonElement;
const type = (label: string | RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

describe('the board router', () => {
  const base = { state: 'processing', publication: null, delivery_jobs: [], tasks: [], review_stations: [], report_version_id: null, calculated_at: null } as Parameters<typeof accountingBoard>[0];
  it('picks each board from the fixtures', () => {
    expect([8501, 8502, 8503, 8504, 8505].map((id) => accountingBoard(read(id)))).toEqual(['reviews', 'drafting', 'publishing', 'uncertain', 'verified']);
  });
  it('hands the held states to the intake boards', () => {
    for (const state of ['owner_needed', 'setup_needed', 'followup_needed', 'cancelled']) expect(accountingBoard({ ...base, state, calculated_at: '2026-11-29T07:00:00Z' })).toBe('other');
    expect(accountingBoard(base)).toBe('other');
  });
  it('is verified only with a publication; a job that sent without one is publishing', () => {
    expect(accountingBoard(read(8509))).toBe('publishing');
    expect(accountingBoard({ ...read(8505), publication: null })).not.toBe('verified');
  });
  it('is uncertain for an unknown job whatever the state, and shows an unknown word raw', () => {
    expect(accountingBoard({ ...base, state: 'waiting', delivery_jobs: [{ id: 1, status: 'unknown' }] })).toBe('uncertain');
    expect(jobRows({ delivery_jobs: [{ id: 4, status: 'bounced' }] })).toEqual([{ id: 4, label: 'Delivery 1', status: 'Bounced' }]);
    expect(accountingBoard({ ...base, state: 'something_new' })).toBe('other');
  });
});

describe('the decision rules', () => {
  it('draws only the verdicts the task lists', () => {
    const a = read(8508);
    const cmds = taskCommands({ ...a, tasks: [{ ...a.tasks[0], verdicts: ['approve'] }] });
    expect(cmds.map((c) => c.id)).toEqual(['accounting.decide.8803']);
  });
  it('holds return and reject without a note, and any note over 2000', () => {
    expect(decideHeld('return', '  ', '301')).toBeTruthy();
    expect(decideHeld('reject', '', '301')).toBeTruthy();
    expect(decideHeld('approve', '', '301')).toBeNull();
    expect(decideHeld('approve', 'x'.repeat(2001), '301')).toBeTruthy();
    expect(decideHeld('approve', '', '')).toBeTruthy();
  });
});

describe('the reviews board', () => {
  it('draws a row per subject with the status word, no reviewer column, and one claim per press', async () => {
    await open(8501, 'Reviews · one per part');
    expect(text()).toMatch(/Approved/);
    expect(text()).toMatch(/Waiting/);
    expect(text()).toMatch(/Not recorded/);
    expect(text()).toMatch(/after all 2 reviews/);
    expect(screen.queryByText(/Reviewer/)).toBeNull();
    expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull();
    fireEvent.click(button('Take this review'));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await sent()).toEqual([{ path: '/api/v1/tasks/8801/claim', body: { expected_revision: 3 } }]);
    await screen.findByRole('button', { name: 'Approve' });
    expect(writes()).toHaveLength(1);
  });
  it('sends the decision with the task revision, the evidence and the note; return needs a note', async () => {
    await open(8508, 'Reviews · one per part');
    expect(screen.queryByText('Take this review')).toBeNull();
    expect(button('Return with a note').disabled).toBe(true);
    type(/^Note/, 'Check account 4105');
    fireEvent.click(button('Return with a note'));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await sent()).toEqual([{ path: '/api/v1/tasks/8803/decision', body: { expected_revision: 3, verdict: 'return', evidence_id: 301, note: 'Check account 4105' } }]);
  });
  it('disables the decision with no review evidence and sends nothing', async () => {
    await open(8507, 'Reviews · one per part');
    expect(screen.getAllByText('No review evidence is available yet.').length).toBeGreaterThan(0);
    expect(button('Approve').disabled).toBe(true);
    fireEvent.click(button('Approve'));
    await new Promise((r) => setTimeout(r, 30));
    expect(writes()).toHaveLength(0);
  });
  it('sends one request for a double press', async () => {
    let release = () => {};
    gate = new Promise<void>((r) => (release = r));
    await open(8501, 'Reviews · one per part');
    const claim = button('Take this review');
    fireEvent.click(claim);
    fireEvent.click(claim);
    await waitFor(() => expect(writes()).toHaveLength(1));
    release();
    await new Promise((r) => setTimeout(r, 30));
    expect(writes()).toHaveLength(1);
  });
  it('says the record changed on a 409 and does not repeat the write', async () => {
    scenario = 'w409';
    await open(8501, 'Reviews · one per part');
    fireEvent.click(button('Take this review'));
    await screen.findByText(/This changed while you were working/);
    expect(writes()).toHaveLength(1);
  });
  it('never shows the server’s reason for a 403', async () => {
    scenario = 'w403';
    await open(8501, 'Reviews · one per part');
    fireEvent.click(button('Take this review'));
    await screen.findByText('You can’t do this.');
    expect(text()).not.toMatch(/Only the Finance Lead/);
  });
  it('recheck sends its body once; reassess needs a reason and sends the full body', async () => {
    await open(8508, 'Reviews · one per part');
    expect(button('Reassess').disabled).toBe(true);
    type('Why reassess', 'x'.repeat(2001));
    expect(button('Reassess').disabled).toBe(true);
    type('Why reassess', 'Source changed');
    fireEvent.click(button('Reassess'));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await sent()).toEqual([{ path: '/api/v1/work/8508/accounting', body: { action: 'reassess', expected_revision: 3, case_revision: 7, source_id: 501, adjustment_ids: [], reason: 'Source changed' } }]);
    fireEvent.click(await screen.findByRole('button', { name: 'Recheck reviewers' }));
    await waitFor(() => expect(writes()).toHaveLength(2));
    expect((await sent())[1].body).toEqual({ action: 'recheck_reviewers', expected_revision: 4 });
  });
  it('shows no recheck or reassess when the read does not offer them', async () => {
    await open(8507, 'Reviews · one per part');
    expect(screen.queryByRole('button', { name: 'Reassess' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Recheck reviewers' })).toBeNull();
  });
});

describe('the drafting board', () => {
  it('shows what is known and what is missing, and none of the figures or the step list', async () => {
    await open(8502, 'Needed before it can be published');
    expect(text()).toMatch(/Calculated /);
    expect(text()).toMatch(/Mapped accounts/);
    expect(text()).toMatch(/Report template/);
    expect(text()).not.toMatch(/Revenue|Cost of sales|Unallocated|Send for output review|Ask Chidi|step \d of|TEST TEMPLATE/);
    expect(text()).not.toMatch(/₦|NGN \d/);
  });
});

describe('the publishing, uncertain and verified boards', () => {
  it('lists each delivery with its raw status and the receipts count, with no resend control', async () => {
    await open(8503, 'Who has it');
    expect(text()).toMatch(/Delivery 1/);
    expect(text()).toMatch(/Pending/);
    expect(text()).toMatch(/Leased/);
    expect(text()).toMatch(/Receipts recorded/);
    expect(text()).toMatch(/Verified once every recipient has a receipt/);
    expect(text()).toMatch(/Not posted/);
    expect(text()).not.toMatch(/Received/);
    expect(screen.queryByRole('button', { name: /resend|retry|cancel|release/i })).toBeNull();
  });
  it('says it does not know if the report reached everyone, and sends nothing itself', async () => {
    await open(8504, 'We don’t know if the report reached everyone.');
    expect(text()).toMatch(/nobody gets it twice/);
    expect(text()).toMatch(/Unknown/);
    expect(screen.queryByRole('button', { name: /resend|retry|cancel|release|delivered/i })).toBeNull();
    expect(text()).not.toMatch(/delivered/i);
    expect(writes()).toHaveLength(0);
  });
  it('the verified board shows the facts and "Not posted"', async () => {
    await open(8505, 'Not done by this line');
    expect(text()).toMatch(/Receipts/);
    expect(text()).toMatch(/Reviews[\s\S]*2 subjects, all approved/);
    expect(text()).toMatch(/Not posted/);
    expect(text()).not.toMatch(/posted to the ledger/i);
  });
  it('a job that sent without a publication is not verified', async () => {
    await open(8509, 'Not published yet');
    expect(text()).not.toMatch(/Verified \d/);
  });
});

describe('access', () => {
  it('says the record is unavailable, the same for missing and not yours', async () => {
    render(
      <ToastProvider>
        <LiveWorkItemView id="8506" tab="overview" />
      </ToastProvider>,
    );
    await screen.findByText('This record is unavailable.');
  });
});
