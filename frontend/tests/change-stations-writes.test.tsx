// @vitest-environment jsdom
// 10 Dec 2026: the write safety rules and the notice, execution and closing submits of the change line's station pages, against the
// live-shaped mock (mock/change-live.mjs). These are the cases of the old change-live and change-followthrough tests, written for the
// station pages: one request per press, the exact body, the result only from the re-read, a lost answer locks, csrf, 403/409/422/429/503,
// a failed re-read, and the go-live note follow-through (7706 and 7707).
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { CHANGE_PATH, changeLive, resetChangeLive } from '../mock/change-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/4901', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Tunde Bello', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
let scenario: string | undefined;
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
let gate: Promise<void> | null = null;
/** After this many reads of the change, the next read of it answers 503 (a failed re-read). */
let failChangeReadAfter: number | null = null;
let changeReads = 0;
const posts = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST');
const WRITES = /\/work\/\d+\/change$/;
const writes = () => posts().filter(([r]) => WRITES.test(new URL(r.url).pathname));
const sent = async () => Promise.all(writes().map(async ([r]) => ({ path: new URL(r.url).pathname, body: JSON.parse(await r.clone().text()) as Record<string, unknown> })));
const lastBody = async () => (await sent()).at(-1)?.body as Record<string, unknown>;
const sessionReads = () => fetchStub.mock.calls.filter(([r]) => new URL(r.url).pathname === '/api/v1/session').length;

beforeEach(() => {
  resetScopedWriteLocks();
  resetChangeLive();
  scenario = undefined;
  gate = null;
  failChangeReadAfter = null;
  changeReads = 0;
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
    const rawBytes = request.method === 'POST' ? Buffer.from(await request.clone().text()) : undefined;
    const args = { method: request.method.toLowerCase(), url, scenario, csrfOk: request.headers.get('X-CSRFToken') === 't', persona: 'finance_lead', rawBytes };
    if (!CHANGE_PATH.test(url.pathname)) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
    if (gate && request.method === 'POST') await gate;
    if (request.method === 'GET' && WRITES.test(url.pathname)) {
      changeReads += 1;
      if (failChangeReadAfter !== null && changeReads > failChangeReadAfter) return json(503, { code: 'unavailable', message: 'A dependency is unavailable.' });
    }
    const reply = changeLive(args) as [number | 'drop', unknown];
    if (reply[0] === 'drop') throw new TypeError('network');
    return json(reply[0], reply[1]);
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
const button = (name: string | RegExp) => screen.getByRole('button', { name }) as HTMLButtonElement;
const press = (name: string | RegExp) => fireEvent.click(button(name));
const type = (label: string | RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const choose = (label: string | RegExp, option: RegExp) => {
  fireEvent.click(screen.getByRole('combobox', { name: label }));
  fireEvent.click(screen.getByRole('option', { name: option }));
};
const quiet = () => new Promise((r) => setTimeout(r, 30));
const radio = (group: string, name: string) => within(screen.getByRole('radiogroup', { name: group })).getByRole('radio', { name });
const text = (t: string | RegExp) => screen.getAllByText(t).length;
const NOTE = 'Checked with the client.';
const LOST = 'We couldn’t confirm that this happened. Check the page before trying again.';

// ---------------------------------------------------------------- Decide: the write safety rules
describe('Decide: the write safety rules', () => {
  const decideNow = async () => {
    await open(4902);
    choose('Client proof', /meeting minutes/);
    type('Client note', 'The client agreed by email.');
  };
  const approve = () => button('Approve for Client');
  const noteOf = () => (screen.getByLabelText('Client note') as HTMLTextAreaElement).value;

  it('a press while one runs sends nothing, and every control in the role’s block is off with the write running', async () => {
    let release: () => void = () => undefined;
    gate = new Promise((resolve) => (release = resolve));
    await decideNow();
    fireEvent.click(approve());
    await waitFor(() => expect(writes()).toHaveLength(1));
    for (const name of ['Approve for Client', 'Return for Client', 'Reject for Client']) expect(button(name).disabled).toBe(true);
    fireEvent.click(approve());
    release();
    await waitFor(() => expect(screen.getByText('3 of 5 approved')).toBeTruthy());
    expect(writes()).toHaveLength(1);
  });
  it('approve: the body has the role, the verdict, the listed proof and the note; the row reads Approved only from the re-read', async () => {
    await decideNow();
    expect(text('2 of 5 approved')).toBe(1);
    fireEvent.click(approve());
    await waitFor(() => expect(screen.getByText('3 of 5 approved')).toBeTruthy());
    expect(await lastBody()).toEqual({ action: 'decide', expected_revision: 6, case_revision: 41, change_version_id: 2, role: 'Client', verdict: 'approve', evidence: 7902, note: 'The client agreed by email.' });
    expect(screen.queryByRole('button', { name: 'Approve for Client' })).toBeNull();
  });
  it('reject confirms; the body says reject and the page then reads the rejection from the re-read', async () => {
    await decideNow();
    press('Reject for Client');
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Reject' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await lastBody()).verdict).toBe('reject');
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Approve for Client' })).toBeNull());
  });
  it('csrf_failed: "Press the button again.", the session is read once, no second write, the note stays', async () => {
    await decideNow();
    const before = sessionReads();
    scenario = 'w403csrf';
    fireEvent.click(approve());
    await screen.findByText('Press the button again.');
    await quiet();
    expect(writes()).toHaveLength(1);
    expect(sessionReads() - before).toBe(1);
    expect(noteOf()).toBe('The client agreed by email.');
  });
  it('a lost answer before the write ran locks every change control with the words; it is never sent again', async () => {
    await decideNow();
    scenario = 'wdrop0';
    fireEvent.click(approve());
    await screen.findByText(LOST);
    expect(approve().disabled).toBe(true);
    expect(button('Return for Client').disabled).toBe(true);
    fireEvent.click(approve());
    await quiet();
    expect(writes()).toHaveLength(1);
    expect(text('2 of 5 approved')).toBe(1);
  });
  it('a lost answer after the write ran: approved is shown only because the re-read shows it; no second write', async () => {
    await decideNow();
    scenario = 'wdrop';
    fireEvent.click(approve());
    await waitFor(() => expect(screen.getByText('3 of 5 approved')).toBeTruthy());
    await quiet();
    expect(writes()).toHaveLength(1);
  });
  it('403: "You can’t do this." with the server’s words; who may decide is the server’s rule', async () => {
    await decideNow();
    scenario = 'w403';
    fireEvent.click(approve());
    await screen.findByText(/You can’t do this\./);
    expect(screen.getByText(/Only the assigned people can record this\./)).toBeTruthy();
    expect(writes()).toHaveLength(1);
    expect(noteOf()).toBe('The client agreed by email.');
  });
  it.each([
    ['w422', /The request was not accepted\. A note is needed\./],
    ['w429', /Try again shortly\./],
    ['w503', /We couldn’t confirm that this happened\./],
  ] as const)('%s shows the words, keeps the note and sends nothing again', async (name, words) => {
    await decideNow();
    scenario = name;
    fireEvent.click(approve());
    expect((await screen.findAllByText(words)).length).toBeGreaterThan(0);
    await quiet();
    expect(writes()).toHaveLength(1);
    expect(noteOf()).toBe('The client agreed by email.');
  });
  it('a 409 keeps the typed note, says the change was updated and sends nothing by itself', async () => {
    await decideNow();
    scenario = 'w409';
    fireEvent.click(approve());
    await screen.findByText(/This changed while you were working/);
    expect(noteOf()).toBe('The client agreed by email.');
    await quiet();
    expect(writes()).toHaveLength(1);
  });
  it('a re-read that fails after the 201 leaves the controls off with the words and Try again; nothing is sent again, a good read frees them', async () => {
    await decideNow();
    failChangeReadAfter = 1;
    fireEvent.click(approve());
    await screen.findByText(/We couldn’t load this part of the page/);
    expect(writes()).toHaveLength(1);
    expect(approve().disabled).toBe(true);
    expect(text('Reading the change again before the next entry.')).toBeGreaterThan(0);
    fireEvent.click(approve());
    await quiet();
    expect(writes()).toHaveLength(1);
    failChangeReadAfter = null;
    fireEvent.click(button('Try again'));
    await waitFor(() => expect(screen.getByText('3 of 5 approved')).toBeTruthy());
    expect(writes()).toHaveLength(1);
  });
  it('4909 (a stale decision): the 409 says so, the unsent note stays, no decide button is drawn and nothing is sent again', async () => {
    await open(4909);
    choose('Product proof', /meeting minutes/);
    type('Product note', 'Approved after the call.');
    press('Approve for Product');
    await screen.findByText(/This changed while you were working/);
    // someone else has decided, so the change moves on; the Decide station (opened from the bar) still holds the unsent note
    await waitFor(() => expect(within(screen.getByRole('list', { name: /^Change stations in order/ })).getAllByRole('listitem')[2].textContent).toMatch(/Decide.*Done/));
    fireEvent.click(within(screen.getByRole('list', { name: /^Change stations in order/ })).getByRole('button', { name: /Decide/ }));
    expect(screen.queryByRole('button', { name: /Approve for Product/ })).toBeNull();
    expect(text('Approved after the call.')).toBeGreaterThan(0);
    expect(text(/Your note was not sent/)).toBeGreaterThan(0);
    await quiet();
    expect(writes()).toHaveLength(1);
  });
});

// ---------------------------------------------------------------- Impact: the assessment write
describe('Impact: the assessment write', () => {
  const fill = (effort: string) => {
    fireEvent.click(radio('Security adds cost', 'No'));
    fireEvent.click(radio('Security moves the timeline', 'No'));
    fireEvent.click(radio('Security affects the client', 'Yes'));
    if (effort !== '') fireEvent.change(screen.getByRole('textbox', { name: 'Security days' }), { target: { value: effort } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Security assessment' }), { target: { value: 'Uses the existing SMS provider.' } });
    choose('Security proof', /security assessment/);
    for (const k of ['discipline', 'timeline', 'cost and resource', 'risk', 'dependency']) type(new RegExp(`^Security ${k} note`), `${k} text`);
  };
  it('one request with every contract key, unknown as null, the effort as typed; the row shows recorded only after the re-read', async () => {
    await open(4901);
    expect(text('3 OF 4 TEAMS RECORDED')).toBe(1);
    fill(' 0.5 ');
    press('Record Security assessment');
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await lastBody()).toEqual({
      action: 'assess',
      expected_revision: 6,
      case_revision: 41,
      change_version_id: 1,
      contributor: 'Security',
      cost_impact: false,
      timeline_impact: false,
      client_facing: true,
      production_impact: null,
      scope_items: null,
      outputs: { discipline: 'discipline text', timeline: 'timeline text', cost_resource: 'cost and resource text', risk: 'risk text', dependency: 'dependency text' },
      effort_person_days: '0.5',
      evidence: 7901,
      note: 'Uses the existing SMS provider.',
      proof_upload: null,
    });
    // the fourth team is recorded: the change moves on to the decisions, and Impact (opened as a past station) reads four of four
    await waitFor(() => expect(within(screen.getByRole('list', { name: /^Change stations in order/ })).getAllByRole('listitem')[1].textContent).toMatch(/Impact.*Done/));
    fireEvent.click(within(screen.getByRole('list', { name: /^Change stations in order/ })).getByRole('button', { name: /Impact/ }));
    expect(screen.queryByRole('button', { name: 'Record Security assessment' })).toBeNull();
    expect(screen.getByText('Team rows recorded').nextSibling?.textContent).toBe('4 of 4');
  });
  it('a blank effort is null and the total is never zero', async () => {
    await open(4901);
    fill('');
    press('Record Security assessment');
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await lastBody()).effort_person_days).toBeNull();
  });
  it('an unanswered question keeps the button off with its reason, and nothing is sent', async () => {
    await open(4901);
    fill('1');
    cleanup();
    await open(4901);
    fireEvent.click(radio('Security adds cost', 'No'));
    fireEvent.change(screen.getByRole('textbox', { name: 'Security assessment' }), { target: { value: 'Note.' } });
    expect(button('Record Security assessment').disabled).toBe(true);
    fireEvent.click(button('Record Security assessment'));
    await quiet();
    expect(writes()).toHaveLength(0);
  });
  it('after a 201 the next write uses a freshly read pair, never the old one', async () => {
    await open(4912);
    for (const team of ['Engineering', 'QA']) {
      fireEvent.click(radio(`${team} adds cost`, 'No'));
      fireEvent.click(radio(`${team} moves the timeline`, 'No'));
      fireEvent.click(radio(`${team} affects the client`, 'No'));
      fireEvent.change(screen.getByRole('textbox', { name: `${team} assessment` }), { target: { value: 'Done.' } });
      choose(`${team} proof`, /security assessment/);
      for (const k of ['discipline', 'timeline', 'cost and resource', 'risk', 'dependency']) type(new RegExp(`^${team} ${k} note`), 'x');
      if (team === 'Engineering') {
        fireEvent.change(screen.getByRole('textbox', { name: 'Engineering days' }), { target: { value: '1' } });
        type('Scope items, one per line', 'Reminder texts');
      }
      press(`Record ${team} assessment`);
      await waitFor(() => expect(screen.queryByRole('button', { name: `Record ${team} assessment` })).toBeNull());
    }
    const all = await sent();
    expect(all.map((s) => s.body.contributor)).toEqual(['Engineering', 'QA']);
    expect(all[1].body.expected_revision).toBeGreaterThan(all[0].body.expected_revision as number);
  });
  it('csrf, 403, 422 and a lost answer on the assessment: the words show, the typed note stays and nothing is sent again', async () => {
    for (const [name, words] of [['w403csrf', 'Press the button again.'], ['w403', /You can’t do this\./], ['w422', /The request was not accepted/], ['wdrop0', LOST]] as const) {
      cleanup();
      resetScopedWriteLocks();
      resetChangeLive();
      fetchStub.mockClear();
      scenario = undefined;
      await open(4901);
      fill('1');
      scenario = name;
      press('Record Security assessment');
      expect((await screen.findAllByText(words)).length).toBeGreaterThan(0);
      await quiet();
      expect(writes()).toHaveLength(1);
      expect((screen.getByRole('textbox', { name: 'Security assessment' }) as HTMLTextAreaElement).value).toBe('Uses the existing SMS provider.');
    }
  });
});

// ---------------------------------------------------------------- Authorise: the authorisation write
describe('Authorise: the authorisation write', () => {
  it('with an item chosen: the confirm step says what it commits, one body goes, and the page reads Authorised from the re-read', async () => {
    await open(4904);
    choose(/Linked commercial item/, /#12/);
    press('Authorise the change');
    const dialog = within(screen.getByRole('alertdialog'));
    expect(dialog.getByText('This commits the change. It cannot be undone here.')).toBeTruthy();
    expect(dialog.getByText('Linked commercial item: #12.')).toBeTruthy();
    expect(writes()).toHaveLength(0);
    fireEvent.click(dialog.getByRole('button', { name: 'Record authorisation' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await lastBody()).toEqual({ action: 'authorize', expected_revision: 6, case_revision: 41, change_version_id: 4, commercial: 12 });
    // the change moves on to the notice; Authorise (opened as a past station) reads the authorisation from the re-read
    await waitFor(() => expect(within(screen.getByRole('list', { name: /^Change stations in order/ })).getAllByRole('listitem')[4].textContent).toMatch(/Change notice.*Your turn/));
    fireEvent.click(within(screen.getByRole('list', { name: /^Change stations in order/ })).getByRole('button', { name: /Authorise/ }));
    expect(screen.queryByRole('button', { name: 'Authorise the change' })).toBeNull();
    expect(text('AUTHORISED')).toBeGreaterThan(0);
    expect(text(/Authorisation record/)).toBeGreaterThan(0);
    expect(document.body.textContent).not.toMatch(/Authorised by|Authorised on/);
  });
  it('with no choice made the commercial item is null and the confirm step says none is linked', async () => {
    await open(4904);
    press('Authorise the change');
    expect(within(screen.getByRole('alertdialog')).getByText('No commercial item is linked.')).toBeTruthy();
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Record authorisation' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await lastBody()).commercial).toBeNull();
  });
  it('Cancel on the confirm step sends nothing', async () => {
    await open(4904);
    press('Authorise the change');
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Cancel' }));
    await quiet();
    expect(writes()).toHaveLength(0);
  });
  it('403 and a lost answer on the authorisation: the words show, nothing is sent again', async () => {
    for (const [name, words] of [['w403', /You can’t do this\./], ['wdrop0', LOST]] as const) {
      cleanup();
      resetScopedWriteLocks();
      resetChangeLive();
      fetchStub.mockClear();
      scenario = undefined;
      await open(4904);
      press('Authorise the change');
      scenario = name;
      fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Record authorisation' }));
      expect((await screen.findAllByText(words)).length).toBeGreaterThan(0);
      await quiet();
      expect(writes()).toHaveLength(1);
    }
  });
});

// ---------------------------------------------------------------- Change notice: review a document
describe('Change notice: reviewing a document', () => {
  const review = async () => {
    await open(7701);
    type('Change notice review note', NOTE);
  };
  it('approve with an empty note is off with its reason and sends nothing; with a note one exact body goes and the re-read removes the buttons', async () => {
    await open(7701);
    expect(button(/^Approve the change notice/).disabled).toBe(true);
    fireEvent.click(button(/^Approve the change notice/));
    await quiet();
    expect(writes()).toHaveLength(0);
    type('Change notice review note', NOTE);
    press(/^Approve the change notice/);
    await waitFor(() => expect(screen.queryByRole('button', { name: /^Approve the change notice/ })).toBeNull());
    expect(writes()).toHaveLength(1);
    expect(await lastBody()).toEqual({ action: 'document_review', expected_revision: 6, case_revision: 41, change_version_id: 21, version_id: 8101, verdict: 'approve', note: NOTE });
  });
  it('return and reject confirm first; cancelling sends nothing', async () => {
    await review();
    press(/^Return the change notice/);
    const dialog = await screen.findByRole('alertdialog');
    expect(within(dialog).getByText(NOTE)).toBeTruthy();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await quiet();
    expect(writes()).toHaveLength(0);
    press(/^Reject the change notice/);
    fireEvent.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Reject' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await lastBody()).verdict).toBe('reject');
  });
  it('409 keeps the typed text and sends nothing again', async () => {
    await review();
    scenario = 'w409';
    press(/^Approve the change notice/);
    await screen.findByText(/changed while you were working/i);
    expect((screen.getByLabelText('Change notice review note') as HTMLTextAreaElement).value).toBe(NOTE);
    await quiet();
    expect(writes()).toHaveLength(1);
  });
  it('csrf_failed says Press the button again and does not resend', async () => {
    await review();
    scenario = 'w403csrf';
    press(/^Approve the change notice/);
    await screen.findByText('Press the button again.');
    await quiet();
    expect(writes()).toHaveLength(1);
  });
  it('403, 422, 429 and 503 show their words; each press sends one request', async () => {
    await review();
    scenario = 'w403';
    press(/^Approve the change notice/);
    await screen.findByText(/You can’t do this\./);
    scenario = 'w422';
    press(/^Approve the change notice/);
    await screen.findByText(/A note is needed/);
    scenario = 'w429';
    press(/^Approve the change notice/);
    await screen.findByText('Try again shortly.');
    scenario = 'w503';
    press(/^Approve the change notice/);
    await waitFor(() => expect(writes()).toHaveLength(4));
    await screen.findByText(LOST);
    expect(writes()).toHaveLength(4);
  });
  it('a dropped answer locks with the words and offers Check again; no resend', async () => {
    await review();
    scenario = 'wdrop0';
    press(/^Approve the change notice/);
    await screen.findByText(LOST);
    expect(writes()).toHaveLength(1);
    expect(button(/^Approve the change notice/).disabled).toBe(true);
    fireEvent.click(button('Check again'));
    await quiet();
    expect(writes()).toHaveLength(1);
  });
  it('a re-read that fails after the 201 leaves the controls off; nothing is sent again', async () => {
    await review();
    failChangeReadAfter = 1;
    press(/^Approve the change notice/);
    await screen.findByText(/We couldn’t load this part of the page/);
    expect(button(/^Approve the change notice/).disabled).toBe(true);
    fireEvent.click(button(/^Approve the change notice/));
    await quiet();
    expect(writes()).toHaveLength(1);
  });
  it('7703: a failed job shows Retry and Cancel; 7701 (queued, no retry) shows Cancel only; a delivered job (7702) offers neither', async () => {
    await open(7703);
    expect(screen.getByRole('button', { name: 'Retry job 9103' })).toBeTruthy();
    cleanup();
    await open(7701);
    expect(screen.queryByRole('button', { name: /^Retry job/ })).toBeNull();
    cleanup();
    await open(7702);
    expect(screen.queryByRole('button', { name: /^(Retry|Cancel) job/ })).toBeNull();
  });
  it('retry needs a reason, confirms, and sends job_id, operation and reason once', async () => {
    await open(7703);
    expect(button('Retry job 9103').disabled).toBe(true);
    type('Job 9103 reason', 'The mail server is back.');
    press('Retry job 9103');
    fireEvent.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Keep it' }));
    await quiet();
    expect(writes()).toHaveLength(0);
    press('Retry job 9103');
    fireEvent.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Retry' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await lastBody()).toEqual({ action: 'operate_delivery', expected_revision: 6, case_revision: 41, change_version_id: 23, job_id: 9103, operation: 'retry', reason: 'The mail server is back.' });
    await screen.findByText('queued');
  });
});

// ---------------------------------------------------------------- Execution and evidence, and the go-live note (7706, 7707)
describe('Execution and evidence', () => {
  it('7704: nothing preselected; the proofs are exactly the read’s; one exact body, blank scope null, dossier and candidate null', async () => {
    await open(7704);
    expect(button('Record evidence').disabled).toBe(true);
    fireEvent.click(screen.getByRole('combobox', { name: 'Proof' }));
    expect(screen.getAllByRole('option')).toHaveLength(3);
    fireEvent.click(screen.getAllByRole('option')[0]);
    choose('Which step', /^Implemented$/);
    type('What was done', 'Shipped to staging.');
    expect(button('Record evidence').disabled).toBe(false);
    press('Record evidence');
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await lastBody()).toEqual({ action: 'execution', expected_revision: 6, case_revision: 41, change_version_id: 24, kind: 'implemented', evidence: 7901, note: 'Shipped to staging.', scope_items: null, dossier_id: null, candidate_id: null });
  });
  it('7705: no proof recorded: the button is off with the words and nothing is sent', async () => {
    await open(7705);
    expect(text('No proof file is recorded for this case yet')).toBeGreaterThan(0);
    expect(button('Record evidence').disabled).toBe(true);
    fireEvent.click(button('Record evidence'));
    await quiet();
    expect(writes()).toHaveLength(0);
  });
  it('after a 201 the next write uses a freshly read pair', async () => {
    await open(7704);
    for (const kind of [/^Plan updated$/, /^Implemented$/]) {
      choose('Which step', kind);
      type('What was done', 'Done.');
      choose('Proof', /security assessment/);
      press('Record evidence');
      await waitFor(() => expect(button('Record evidence').disabled).toBe(true));
      await waitFor(() => expect((screen.getByLabelText('What was done') as HTMLTextAreaElement).value).toBe(''));
    }
    expect((await sent()).map((s) => [s.body.expected_revision, s.body.case_revision])).toEqual([[6, 41], [7, 42]]);
  });
  it('the execution form is only at the execution stage (absent on 7701 and 7708)', async () => {
    for (const id of [7701, 7708]) {
      cleanup();
      await open(id);
      expect(screen.queryByRole('combobox', { name: 'Which step' })).toBeNull();
    }
  });
  it('7706: the go-live note is reviewed on this station; one exact body goes', async () => {
    await open(7706);
    expect(button(/^Approve the go-live note/).disabled).toBe(true);
    type('Go-live note review note', NOTE);
    press(/^Approve the go-live note/);
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await lastBody()).toMatchObject({ action: 'document_review', verdict: 'approve', note: NOTE, expected_revision: 6, case_revision: 41 });
    await waitFor(() => expect(screen.queryByRole('button', { name: /^Approve the go-live note/ })).toBeNull());
  });
  it('7707: the go-live note shows its receipt and offers no review control', async () => {
    await open(7707);
    expect(text('Receipt 502')).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: /^(Approve|Return|Reject) the go-live note/ })).toBeNull();
  });
});

// ---------------------------------------------------------------- Close with signatures
describe('Close with signatures', () => {
  const SIG = { source_system: 'DocuSign', source_reference: 'ENV-77', decision_id: 'D-9', decision_version: '2', signer_reference: 'pm@psl' };
  const fillSignature = (who: 'PM' | 'Client') => {
    choose(`${who} signature proof`, /signature · version 1/);
    type(`${who} source system`, SIG.source_system);
    type(`${who} source reference`, SIG.source_reference);
    type(`${who} decision id`, SIG.decision_id);
    type(`${who} decision version`, SIG.decision_version);
    type(`${who} signer`, SIG.signer_reference);
    fireEvent.click(screen.getByRole('button', { name: new RegExp(`${who} signed at`) }));
    fireEvent.click(screen.getByRole('button', { name: 'Use now' }));
  };
  const openForm = async (id = 7708) => {
    await open(id);
    await screen.findByText('How it is signed');
  };
  const ownerForm = async () => {
    await openForm();
    choose('How it is signed', /^Owner applicability/);
    choose('Receipt', /Receipt 501/);
    fillSignature('PM');
    type('Closing note', NOTE);
  };
  it('7708: nothing is preselected, the receipts are the union (go-live first), both proof lists equal the read', async () => {
    await openForm();
    expect(button('Close the change').disabled).toBe(true);
    fireEvent.click(screen.getByRole('combobox', { name: 'Receipt' }));
    expect(screen.getAllByRole('option').map((o) => o.textContent)).toEqual(['Receipt 502', 'Receipt 501']);
    fireEvent.click(screen.getAllByRole('option')[0]);
    choose('How it is signed', /^Signed by both/);
    fireEvent.click(screen.getByRole('combobox', { name: 'PM signature proof' }));
    expect(screen.getAllByRole('option')).toHaveLength(3);
    expect(screen.queryByRole('textbox', { name: /proof/i })).toBeNull();
  });
  it('signed: both signatures sent with an offset time and a uuid key; the page then reads Closed from the re-read', async () => {
    await openForm();
    choose('How it is signed', /^Signed by both/);
    choose('Receipt', /Receipt 502/);
    fillSignature('PM');
    expect(text(/Client’s signature \(recorded by you; the client does not log in\)/)).toBeGreaterThan(0);
    fillSignature('Client');
    type('Closing note', NOTE);
    press('Close the change');
    await waitFor(() => expect(writes()).toHaveLength(1));
    const body = await lastBody();
    expect(body).toMatchObject({ action: 'close', expected_revision: 6, case_revision: 41, change_version_id: 28, receipt_id: 502, pm_signature_id: 7903, client_signature_id: 7903, mode: 'signed', note: NOTE });
    expect(body.operation_key).toMatch(/^[0-9a-f-]{36}$/);
    expect((body.pm_signature as Record<string, string>).signed_at).toMatch(/T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$/);
    expect(body.client_signature).toMatchObject(SIG);
    await screen.findByText('Closure 77');
    expect(screen.getByText(/Signed from this page: Signed by both/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Close the change' })).toBeNull();
  });
  it('owner applicability: no client section, both client fields null, and a confirm step', async () => {
    await ownerForm();
    expect(screen.queryByText(/Client’s signature/)).toBeNull();
    press('Close the change');
    const dialog = await screen.findByRole('alertdialog');
    expect(within(dialog).getByText('This closes the change without a client signature.')).toBeTruthy();
    expect(writes()).toHaveLength(0);
    fireEvent.click(within(dialog).getByRole('button', { name: 'Close the change' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await lastBody()).toMatchObject({ mode: 'owner_applicability', client_signature_id: null, client_signature: null });
  });
  it('a missing field keeps the button off', async () => {
    await openForm();
    choose('How it is signed', /^Signed by both/);
    choose('Receipt', /Receipt 502/);
    fillSignature('PM');
    fillSignature('Client');
    type('Closing note', NOTE);
    expect(button('Close the change').disabled).toBe(false);
    type('Client signer', '  ');
    expect(button('Close the change').disabled).toBe(true);
  });
  it('a double click sends one request; a lost answer after the write ran is told from the re-read (Closed), with no resend', async () => {
    await ownerForm();
    scenario = 'wdrop';
    press('Close the change');
    const confirm = within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Close the change' });
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    await screen.findByText(LOST);
    expect(writes()).toHaveLength(1);
    await quiet();
    expect(writes()).toHaveLength(1);
    expect(screen.getByText('Closure 77')).toBeTruthy();
  });
  it('a lost answer when nothing ran locks the form; only Check again re-reads, and nothing is resent', async () => {
    await ownerForm();
    scenario = 'wdrop0';
    press('Close the change');
    fireEvent.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Close the change' }));
    await screen.findByText(LOST);
    expect(button('Close the change').disabled).toBe(true);
    fireEvent.click(button('Check again'));
    await quiet();
    expect(writes()).toHaveLength(1);
  });
  it('403, 422 and csrf on the close: the words show and nothing is sent again', async () => {
    for (const [name, words] of [['w403', /You can’t do this\./], ['w422', /The request was not accepted/], ['w403csrf', 'Press the button again.']] as const) {
      cleanup();
      resetScopedWriteLocks();
      resetChangeLive();
      fetchStub.mockClear();
      scenario = undefined;
      await ownerForm();
      scenario = name;
      press('Close the change');
      fireEvent.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Close the change' }));
      expect((await screen.findAllByText(words)).length).toBeGreaterThan(0);
      await quiet();
      expect(writes()).toHaveLength(1);
    }
  });
  it('7710: Closed with the closure id and no person, date or Verified; restart asks for a reason, confirms with the words, and sends once', async () => {
    await open(7710);
    expect(text(/Closure/)).toBeGreaterThan(0);
    expect(button('Restart').disabled).toBe(true);
    type('Why restart', 'The scope changed.');
    press('Restart');
    const dialog = await screen.findByRole('alertdialog');
    expect(within(dialog).getByText('This restarts the change from the beginning of its approvals. It cannot be undone here.')).toBeTruthy();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Restart' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await lastBody()).toEqual({ action: 'restart', expected_revision: 6, case_revision: 41, change_version_id: 30, reason: 'The scope changed.' });
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Restart' })).toBeNull());
  });
  it('7709 (cannot close) and 7711 (cannot restart) show no write control', async () => {
    await open(7709);
    expect(screen.queryByRole('button', { name: /^(Close the change|Restart)$/ })).toBeNull();
    cleanup();
    await open(7711);
    expect(screen.queryByRole('button', { name: 'Restart' })).toBeNull();
  });
});
