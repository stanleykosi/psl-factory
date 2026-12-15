// @vitest-environment jsdom
// F-114B: confirm and complete the go-live milestone, and correct or withdraw a recorded client reply, on the live-shaped mock
// (mock/go-live.mjs, ids 8601 to 8609): what is drawn from the read, the exact bodies, one request per press, and every refusal.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { correctionFor, correctionHeld, correctionInputs, goLiveSections, type CorrectionChoice, type Readback, type Replies, type Reply } from '@/features/go-live/goLiveModel';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { GO_LIVE_PATH, goLiveLive, resetGoLiveLive } from '../mock/go-live.mjs';

import { pickDateTime, pickMonth } from './pickers';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/8601', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Tunde Bello', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
let scenario: string | undefined;
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
let gate: Promise<void> | null = null;
const calls = () => fetchStub.mock.calls.map(([r]) => ({ method: r.method, path: new URL(r.url).pathname }));
const posts = (path?: RegExp) => fetchStub.mock.calls.filter(([r]) => r.method === 'POST' && (!path || path.test(new URL(r.url).pathname)));
const WRITES = /\/work\/\d+\/go-live-(milestone|signoff|signoff\/proofs|replies|replies\/successor)$/;
const writes = (path: RegExp = WRITES) => posts(path);
const sent = async (path: RegExp = WRITES) => Promise.all(writes(path).map(async ([r]) => ({ path: new URL(r.url).pathname, body: JSON.parse(await r.clone().text()) as Record<string, unknown> })));
const sessionReads = () => calls().filter((c) => c.path === '/api/v1/session').length;

beforeEach(() => {
  resetScopedWriteLocks();
  resetGoLiveLive();
  scenario = undefined;
  gate = null;
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
    const rawBytes = request.method === 'POST' ? Buffer.from(await request.clone().text()) : undefined;
    const args = { method: request.method.toLowerCase(), url, scenario, csrfOk: request.headers.get('X-CSRFToken') === 't', persona: 'finance_lead', rawBytes };
    if (!GO_LIVE_PATH.test(url.pathname)) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
    if (gate && request.method === 'POST') await gate;
    const reply = goLiveLive(args) as [number | 'drop', unknown];
    if (reply[0] === 'drop') throw new TypeError('network');
    return json(reply[0], reply[1]);
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const open = async (id: number, wait: RegExp | string = /Delivery recorded|hasn’t been sent|Only the appointed PM/) => {
  render(
    <ToastProvider>
      <LiveWorkItemView id={String(id)} tab="overview" />
    </ToastProvider>,
  );
  await screen.findAllByText(wait);
};
const button = (name: string | RegExp) => screen.getByRole('button', { name }) as HTMLButtonElement;
const choose = (label: string | RegExp, option: RegExp) => {
  fireEvent.click(screen.getByRole('combobox', { name: label }));
  fireEvent.click(screen.getByRole('option', { name: option }));
};
const press = (name: string | RegExp) => fireEvent.click(button(name));
const type = (label: string | RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
/** Opens a select, returns its option words, and picks the first so the list closes. */
const optionsOf = (label: string) => {
  fireEvent.click(screen.getByRole('combobox', { name: label }));
  const options = screen.getAllByRole('option');
  const words = options.map((o) => o.textContent);
  fireEvent.click(options[0]);
  return words;
};
const BASE = { expected_revision: 6, case_revision: 41, acceptance_id: 7001 };
const fillConfirm = (name = 'Go-live', evidence = /#8101/) => {
  if (name) type('Milestone name', name);
  choose('Completion evidence', evidence);
};
const confirmButton = () => button('Confirm and complete milestone');

describe('confirm and complete the milestone', () => {
  it('8601: a name field, both evidence ids with nothing chosen, an optional note, the button off until both are given', async () => {
    await open(8601);
    expect((screen.getByLabelText('Milestone name') as HTMLInputElement).value).toBe('');
    type('Milestone name', 'Go-live');
    expect(confirmButton().disabled).toBe(true);
    expect(optionsOf('Completion evidence')).toEqual(['Completion evidence #8101', 'Completion evidence #8102']);
    expect(confirmButton().disabled).toBe(false);
    expect(writes()).toHaveLength(0);
  });
  it('8601: one POST with the typed name, the read’s acceptance, the chosen evidence and no note key; then Milestone completed from the re-read', async () => {
    await open(8601);
    fillConfirm();
    press('Confirm and complete milestone');
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await sent()).toEqual([{ path: '/api/v1/work/8601/go-live-milestone', body: { action: 'confirm_and_complete', ...BASE, name: 'Go-live', evidence_id: 8101 } }]);
    await screen.findByText('Milestone completed');
    expect(screen.getByText(/Confirmed by the PMO Lead/)).toBeTruthy();
    expect(screen.getByText('#9001')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Confirm and complete milestone' })).toBeNull();
    expect(calls().filter((c) => /draft|completion/.test(c.path))).toEqual([]);
  });
  it('a filled note is sent trimmed', async () => {
    await open(8601);
    fillConfirm();
    type(/^Note/, '  Reviewed the pack  ');
    press('Confirm and complete milestone');
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await sent())[0].body.note).toBe('Reviewed the pack');
  });
  it('8602: the name from the read is shown, not editable, and sent unchanged', async () => {
    await open(8602);
    expect(screen.getByText('Milestone: Go-live')).toBeTruthy();
    expect(screen.queryByLabelText('Milestone name')).toBeNull();
    choose('Completion evidence', /#8102/);
    press('Confirm and complete milestone');
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await sent())[0].body).toEqual({ action: 'confirm_and_complete', ...BASE, name: 'Go-live', evidence_id: 8102 });
  });
  it('8603 (cannot confirm): no confirm control and no invented reason', async () => {
    await open(8603);
    expect(screen.queryByRole('button', { name: /Confirm and complete/ })).toBeNull();
    expect(screen.queryByText(/Confirm and complete/)).toBeNull();
    expect(document.body.textContent).not.toMatch(/not allowed|only the PMO Lead|can’t confirm/i);
  });
  it('8604 (no evidence): says so, the button stays off, nothing is chosen or sent', async () => {
    await open(8604);
    expect(screen.getAllByText('No completion evidence is available yet.').length).toBeGreaterThan(0);
    type('Milestone name', 'Go-live');
    expect(confirmButton().disabled).toBe(true);
    fireEvent.click(confirmButton());
    expect(writes()).toHaveLength(0);
  });
  it('a name over 200 characters or only spaces is refused before any request', async () => {
    await open(8601);
    choose('Completion evidence', /#8101/);
    type('Milestone name', '   ');
    expect(confirmButton().disabled).toBe(true);
    type('Milestone name', 'x'.repeat(201));
    fireEvent.click(confirmButton());
    expect(writes()).toHaveLength(0);
    type('Milestone name', 'a\u0007b');
    expect(confirmButton().disabled).toBe(true);
  });
  it('a double click sends exactly one POST', async () => {
    await open(8601);
    fillConfirm();
    let release = () => {};
    gate = new Promise<void>((resolve) => (release = resolve));
    const once = confirmButton();
    fireEvent.click(once);
    fireEvent.click(once);
    release();
    await waitFor(() => expect(writes()).toHaveLength(1));
    await screen.findByText('Milestone completed');
    expect(writes()).toHaveLength(1);
  });
  it('8605: a 409 says it changed, re-reads, and the next press carries the new revisions', async () => {
    await open(8605);
    fillConfirm();
    press('Confirm and complete milestone');
    await screen.findByText(/This changed while you were working/);
    fillConfirm('', /#8101/);
    press('Confirm and complete milestone');
    await waitFor(() => expect(writes()).toHaveLength(2));
    const bodies = (await sent()).map((s) => s.body);
    expect([bodies[0].expected_revision, bodies[0].case_revision]).toEqual([6, 41]);
    expect([bodies[1].expected_revision, bodies[1].case_revision]).toEqual([7, 42]);
    await screen.findByText('Milestone completed');
  });
  it('8609: a 403 shows the API’s message, nothing is drawn as done', async () => {
    await open(8609);
    fillConfirm();
    press('Confirm and complete milestone');
    await screen.findByText(/Only the PMO Lead can confirm this\./);
    expect(screen.queryByText('Milestone completed')).toBeNull();
    expect(writes()).toHaveLength(1);
  });
  it('csrf_failed: the session is read once, no second POST, "Press the button again"', async () => {
    await open(8601);
    fillConfirm();
    scenario = 'w403csrf';
    const before = sessionReads();
    press('Confirm and complete milestone');
    await screen.findByText('Press the button again.');
    expect(writes()).toHaveLength(1);
    expect(sessionReads()).toBe(before + 1);
  });
  it('a lost answer locks the button with the check-the-page words and sends nothing again', async () => {
    await open(8601);
    fillConfirm();
    scenario = 'wdrop0';
    press('Confirm and complete milestone');
    await screen.findByText(/We couldn’t confirm that this happened\. Check the page before trying again\./);
    expect(confirmButton().disabled).toBe(true);
    expect(writes()).toHaveLength(1);
  });
  it('8606 (completed): Milestone completed, the name, who and when, the note, the record; no form; the row reads Recorded', async () => {
    await open(8606);
    expect(screen.getByText('Milestone completed')).toBeTruthy();
    expect(screen.getByText('Confirmed by the PMO Lead')).toBeTruthy();
    expect(screen.getByText(/Reviewed the sign-off pack\./)).toBeTruthy();
    expect(screen.getByText('#9001')).toBeTruthy();
    expect(screen.getByText('Go-live · Recorded')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Confirm and complete/ })).toBeNull();
    expect(document.body.textContent).not.toMatch(/Hypercare|handover starting/i);
  });
});

describe('correct or withdraw a reply', () => {
  it('8607: the current reply has Correct and Withdraw; a correction offers two outcomes, the read’s channels and the entry’s roles, and is held with "Add a proof first"', async () => {
    await open(8607);
    expect(screen.getByRole('button', { name: 'Correct' })).toBeTruthy();
    fireEvent.click(button('Correct'));
    expect(screen.getByText('Reply being replaced')).toBeTruthy();
    expect(optionsOf('What the client said now')).toEqual(['Changes requested', 'Declined']);
    expect(optionsOf('Channel')).toEqual(['Email', 'Customer portal', 'Meeting', 'Phone', 'Other']);
    expect(optionsOf('Your role')).toEqual(['PM']);
    const send = button('Correct this reply');
    expect(send.disabled).toBe(true);
    expect(screen.getAllByText('Add a proof first').length).toBeGreaterThan(0);
    fireEvent.click(send);
    expect(writes()).toHaveLength(0);
  });
  it('8607: Withdraw asks for the same details with no outcome choice', async () => {
    await open(8607);
    fireEvent.click(button('Withdraw'));
    expect(screen.queryByRole('combobox', { name: 'What the client said now' })).toBeNull();
    expect(screen.getByLabelText('Why you are withdrawing it')).toBeTruthy();
    expect(button('Withdraw this reply').disabled).toBe(true);
  });
  it('4423: the read serves two proofs, none chosen; the correction is held until one is chosen, then one POST carries it and the new reply comes from the re-read', async () => {
    await open(4423);
    fireEvent.click(button('Correct'));
    expect(optionsOf('Record of the client’s reply')).toEqual(['go live response · version 1', 'client feedback · version 1']);
    cleanup();
    await open(4423);
    fireEvent.click(button('Correct'));
    choose('What the client said now', /Declined/);
    type('Client name', 'Ngozi Bello');
    pickDateTime('Replied at', '2026-11-25T11:00');
    choose('Channel', /Email/);
    choose('Your role', /PM/);
    type('Note', 'Now declined');
    fireEvent.click(screen.getByRole('checkbox'));
    expect(screen.getByRole('combobox', { name: 'Record of the client’s reply' }).textContent).toMatch(/Choose a record/);
    expect(button('Correct this reply').disabled).toBe(true);
    choose('Record of the client’s reply', /client feedback/);
    expect(button('Correct this reply').disabled).toBe(false);
    press('Correct this reply');
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(((await sent())[0].body as Record<string, unknown>).evidence_id).toBe(9202);
    await screen.findAllByText(/Reply 2/);
    expect(writes()).toHaveLength(1);
  });
  it('8607 (an older read with no proofs field): no proof list is drawn and the correction stays held with its reason', async () => {
    await open(8607);
    fireEvent.click(button('Correct'));
    expect(screen.queryByRole('combobox', { name: 'Record of the client’s reply' })).toBeNull();
    expect(button('Correct this reply').disabled).toBe(true);
    expect(screen.getAllByText('Add a proof first').length).toBeGreaterThan(0);
  });
  it('8608 (a withdrawn reply) and a read with no corrections draw no control', async () => {
    await open(8608);
    expect(screen.queryByRole('button', { name: /^(Correct|Withdraw)/ })).toBeNull();
    cleanup();
    await open(8601);
    expect(screen.queryByRole('button', { name: /^(Correct|Withdraw)/ })).toBeNull();
  });
});

describe('the correction rules (model)', () => {
  const r = { channels: ['email', 'phone'] } as unknown as Replies;
  const entry = { receipt_id: 51, previous_id: 301, roles: ['PM'] };
  const ok: CorrectionChoice = { mode: 'correct', outcome: 'declined', party: ' Ngozi ', respondedAt: '2026-11-25T11:00', channel: 'email', role: 'PM', note: ' Not now ', attested: true, evidenceId: 9200 };
  const expectedFor = (outcome: string) => ({ receipt_id: 51, previous_id: 301, outcome, party: 'Ngozi', responded_at: new Date('2026-11-25T11:00').toISOString(), channel: 'email', evidence_id: 9200, note: 'Not now', role: 'PM', attested: true });
  it('a correction and a withdrawal body carry the entry’s ids, the attestation and the outcome', () => {
    expect(correctionHeld(r, entry, ok)).toBeNull();
    expect(correctionInputs(entry, ok)).toEqual(expectedFor('declined'));
    const withdraw = { ...ok, mode: 'withdraw' as const, outcome: undefined };
    expect(correctionHeld(r, entry, withdraw)).toBeNull();
    expect(correctionInputs(entry, withdraw)).toEqual(expectedFor('withdrawn'));
  });
  it('is held with no proof, no tick, a withdrawn outcome, a foreign channel or role, a blank note or a bad date', () => {
    expect(correctionHeld(r, entry, { ...ok, evidenceId: null })).toBe('Add a proof first');
    expect(correctionHeld(r, entry, { ...ok, attested: false })).toMatch(/Tick/);
    expect(correctionHeld(r, entry, { ...ok, outcome: 'withdrawn' })).not.toBeNull();
    expect(correctionHeld(r, entry, { ...ok, channel: 'meeting' })).not.toBeNull();
    expect(correctionHeld(r, entry, { ...ok, role: 'CEO' })).not.toBeNull();
    expect(correctionHeld(r, entry, { ...ok, note: '  ' })).not.toBeNull();
    expect(correctionHeld(r, entry, { ...ok, respondedAt: '' })).not.toBeNull();
    expect(correctionHeld(r, entry, { ...ok, party: 'x'.repeat(161) })).not.toBeNull();
  });
  it('the entry is the one whose previous_id is the reply; a withdrawn reply never has one', () => {
    const rr = { corrections: [entry] } as unknown as Replies;
    expect(correctionFor(rr, { id: 301, outcome: 'changes_requested' } as Reply)).toBe(entry);
    expect(correctionFor(rr, { id: 301, outcome: 'withdrawn' } as Reply)).toBeNull();
    expect(correctionFor(rr, { id: 302, outcome: 'changes_requested' } as Reply)).toBeNull();
  });
  it('a hidden reply with an entry still reads "Details not available to you"', async () => {
    const hidden = { id: 301, outcome: 'changes_requested', number: 1, party: null, channel: null, responded_at: null, note: null, evidence_id: null } as unknown as Reply;
    const rb = { signoff: null, access: 'not_pm', decline: null, replies: { channels: [], finding: '', capture: [], corrections: [entry], replies: [hidden], linked_issues: [], reviewed_handoffs: [], milestone: { recorded_id: null, configuration_id: null, name: null, acceptance_id: null, proof_ids: [], owner_decision_ids: [], can_confirm: false, confirmation: null } } } as unknown as Readback;
    const text = JSON.stringify(goLiveSections(rb));
    expect(text).toMatch(/Details not available to you/);
    expect(text).not.toMatch(/null|undefined/);
    expect(correctionFor(rb.replies as Replies, hidden)).toBe(entry);
  });
});
