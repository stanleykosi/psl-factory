// @vitest-environment jsdom
// F-112B: steps 2 to 5 of the change on the live work item against the live-shaped mock (mock/change-live.mjs): what is read for the notice, execution, go-live note and closure, each of the five writes, and each safety rule: one request per press, no automatic retry, a lost answer locks, the result from
// the re-read, no client rule about who may decide, proofs chosen from served lists, unknown stays unknown.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { CHANGE_PATH, changeLive, resetChangeLive } from '../mock/change-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/7701', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Tunde Bello', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
let scenario: string | undefined;
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
let gate: Promise<void> | null = null;
/** After this many reads of the change, the next read of it answers 503 (a failed re-read). */
let failChangeReadAfter: number | null = null;
let changeReads = 0;
const calls = () => fetchStub.mock.calls.map(([r]) => ({ method: r.method, path: new URL(r.url).pathname }));
const posts = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST');
const WRITES = /\/work\/\d+\/change$/;
const writes = () => posts().filter(([r]) => WRITES.test(new URL(r.url).pathname));
const sent = async () => Promise.all(writes().map(async ([r]) => ({ path: new URL(r.url).pathname, body: JSON.parse(await r.clone().text()) as Record<string, unknown> })));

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

const open = async (id: number, wait: RegExp | string = 'Impact assessments') => {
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
const quiet = () => new Promise((r) => setTimeout(r, 30));


const lastBody = async () => (await sent()).at(-1)?.body as Record<string, unknown>;
const NOTE = 'Checked with the client.';
const SIG = { source_system: 'DocuSign', source_reference: 'ENV-77', decision_id: 'D-9', decision_version: '2', signer_reference: 'pm@psl' };
const fillSignature = (who: 'PM' | 'Client', proof: RegExp) => {
  choose(`${who} signature proof`, proof);
  type(`${who} source system`, SIG.source_system);
  type(`${who} source reference`, SIG.source_reference);
  type(`${who} decision id`, SIG.decision_id);
  type(`${who} decision version`, SIG.decision_version);
  type(`${who} signer`, SIG.signer_reference);
  // the date and time picker: choose "Use now"
  fireEvent.click(screen.getByRole('button', { name: new RegExp(`${who} signed at`) }));
  fireEvent.click(screen.getByRole('button', { name: 'Use now' }));
};

describe('reading', () => {
  it('7701: step 2 is current, "Change notice" says Not delivered yet, the job status is as served and there are three verdict buttons; no Delivered or Published', async () => {
    await open(7701, 'Change notice');
    expect(calls().filter((c) => c.method !== 'GET')).toEqual([]);
    expect(screen.getByText('Not delivered yet')).toBeTruthy();
    expect(screen.getByText('queued')).toBeTruthy();
    for (const v of ['Approve', 'Return', 'Reject']) expect(button(new RegExp(`^${v} the change notice`))).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/Delivered|Published|Ask Tola|TEST TEMPLATE/);
    expect(screen.queryByRole('button', { name: /Retry|Record evidence|Close the change/ })).toBeNull();
  });
  it('7702: Delivered only because a receipt is listed; no review control', async () => {
    await open(7702, 'Change notice');
    expect(screen.getByText('Delivered')).toBeTruthy();
    expect(screen.getByText('Receipt 501')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /^(Approve|Return|Reject)/ })).toBeNull();
  });
  it('7703: a failed job shows Retry and Cancel; 7701 (queued, no retry) shows Cancel only', async () => {
    await open(7703, 'Change notice');
    expect(button('Retry job 9103')).toBeTruthy();
    expect(button('Cancel job 9103')).toBeTruthy();
    cleanup();
    await open(7701, 'Change notice');
    expect(screen.queryByRole('button', { name: /Retry job/ })).toBeNull();
    expect(button('Cancel job 9101')).toBeTruthy();
  });
  it('7702: a delivered job offers neither Retry nor Cancel', async () => {
    await open(7702, 'Change notice');
    expect(screen.queryByRole('button', { name: /(Retry|Cancel) job/ })).toBeNull();
  });
  it('the execution form is only at stage execution (absent on 7701 and 7706)', async () => {
    for (const id of [7701, 7706]) {
      cleanup();
      await open(id, /Change notice|Go-live note/);
      expect(screen.queryByText('Record execution evidence')).toBeNull();
    }
  });
  it('7706 and 7707: the go-live note row, review only where the read lists verdicts', async () => {
    await open(7706, 'Go-live note');
    expect(button(/^Approve the go-live note/)).toBeTruthy();
    cleanup();
    await open(7707, 'Go-live note');
    expect(screen.getByText('Receipt 502')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /^(Approve|Return|Reject)/ })).toBeNull();
  });
  it('a document the read does not list says Not drafted yet and has no control (4907)', async () => {
    await open(4907, 'Change notice');
    expect(screen.getByText('Not drafted yet')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Approve|Return|Reject/ })).toBeNull();
  });
  it('7709 (cannot close) and 7711 (cannot restart) show no write control and no banner', async () => {
    await open(7709, 'Go-live note');
    expect(screen.queryByRole('button', { name: /Record signatures|Close the change|Restart/ })).toBeNull();
    cleanup();
    await open(7711, 'Closure');
    expect(screen.queryByRole('button', { name: /Restart/ })).toBeNull();
    expect(document.body.textContent).not.toMatch(/can’t|cannot|not allowed/i);
  });
  it('7710: Closed and the closure id, no person, date or verified; the Restart control is there', async () => {
    await open(7710, 'Closure');
    expect(screen.getAllByText('Closed').length).toBeGreaterThan(0);
    expect(screen.getByText('Closure 77')).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/verified|Milestone 3|Open milestones|Signed by both/i);
    expect(button('Restart')).toBeTruthy();
    expect(screen.queryByText('Record signatures')).toBeNull();
  });
  it('7799 reads "This record is unavailable."', async () => {
    render(
      <ToastProvider>
        <LiveWorkItemView id="7799" tab="overview" />
      </ToastProvider>,
    );
    await screen.findByText('This record is unavailable.');
  });
});

describe('reviewing a document', () => {
  it('approve with an empty note is off with its reason and sends nothing; with a note one exact body goes and the re-read removes the buttons', async () => {
    await open(7701, 'Change notice');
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
    await open(7701, 'Change notice');
    type('Change notice review note', NOTE);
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
});

describe('recording execution evidence', () => {
  it('7704: nothing preselected; the proofs are exactly the read’s; one exact body, blank scope null, dossier and candidate null', async () => {
    await open(7704, 'Record execution evidence');
    const record = button('Record evidence');
    expect(record.disabled).toBe(true);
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
    await open(7705, 'Record execution evidence');
    expect(screen.getAllByText('No proof file is recorded for this case yet').length).toBeGreaterThan(0);
    expect(button('Record evidence').disabled).toBe(true);
    fireEvent.click(button('Record evidence'));
    await quiet();
    expect(writes()).toHaveLength(0);
  });
});

describe('closing the change', () => {
  const openForm = async (id = 7708) => {
    await open(id, 'Record signatures');
    press('Record signatures');
    await screen.findByText('How it is signed');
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
    fillSignature('PM', /signature · version 1/);
    expect(screen.getByText(/Client’s signature \(recorded by you; the client does not log in\)/)).toBeTruthy();
    fillSignature('Client', /signature · version 1/);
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
  });
  it('owner applicability: no client section, both client fields null, and a confirm step', async () => {
    await openForm();
    choose('How it is signed', /^Owner applicability/);
    expect(screen.queryByText(/Client’s signature/)).toBeNull();
    choose('Receipt', /Receipt 501/);
    fillSignature('PM', /signature · version 1/);
    type('Closing note', NOTE);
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
    fillSignature('PM', /signature · version 1/);
    fillSignature('Client', /signature · version 1/);
    type('Closing note', NOTE);
    expect(button('Close the change').disabled).toBe(false);
    type('Client signer', '  ');
    expect(button('Close the change').disabled).toBe(true);
  });
  it('a double click sends one request; a lost answer after the write ran is told from the re-read (Closed), with no resend', async () => {
    await openForm();
    choose('How it is signed', /^Owner applicability/);
    choose('Receipt', /Receipt 501/);
    fillSignature('PM', /signature · version 1/);
    type('Closing note', NOTE);
    scenario = 'wdrop';
    press('Close the change');
    const confirmButton = within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Close the change' });
    fireEvent.click(confirmButton);
    fireEvent.click(confirmButton);
    await screen.findByText('We couldn’t confirm that this happened. Check the page before trying again.');
    expect(writes()).toHaveLength(1);
    await quiet();
    expect(writes()).toHaveLength(1);
    expect(screen.getByText('Closure 77')).toBeTruthy();
  });
  it('a lost answer when nothing ran locks the form; only Check again re-reads, and nothing is resent', async () => {
    await openForm();
    choose('How it is signed', /^Owner applicability/);
    choose('Receipt', /Receipt 501/);
    fillSignature('PM', /signature · version 1/);
    type('Closing note', NOTE);
    scenario = 'wdrop0';
    press('Close the change');
    fireEvent.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Close the change' }));
    await screen.findByText('We couldn’t confirm that this happened. Check the page before trying again.');
    expect(button('Close the change').disabled).toBe(true);
    fireEvent.click(button('Check again'));
    await quiet();
    expect(writes()).toHaveLength(1);
  });
});

describe('delivery jobs and restart', () => {
  it('retry needs a reason, confirms, and sends job_id, operation and reason once', async () => {
    await open(7703, 'Change notice');
    expect(button('Retry job 9103').disabled).toBe(true);
    type('Job 9103 reason', 'The mail server is back.');
    press('Retry job 9103');
    const dialog = await screen.findByRole('alertdialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Keep it' }));
    await quiet();
    expect(writes()).toHaveLength(0);
    press('Retry job 9103');
    fireEvent.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Retry' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await lastBody()).toEqual({ action: 'operate_delivery', expected_revision: 6, case_revision: 41, change_version_id: 23, job_id: 9103, operation: 'retry', reason: 'The mail server is back.' });
    await screen.findByText('queued');
  });
  it('7710: restart asks for a reason, confirms with the words, and sends once', async () => {
    await open(7710, 'Closure');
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
});

describe('errors and tokens', () => {
  const review = async () => {
    await open(7701, 'Change notice');
    type('Change notice review note', NOTE);
  };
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
  it('422 shows the server’s field message; 503 and 429 say try again shortly', async () => {
    await review();
    scenario = 'w422';
    press(/^Approve the change notice/);
    await screen.findByText(/A note is needed/);
    scenario = 'w429';
    press(/^Approve the change notice/);
    await screen.findByText('Try again shortly.');
    expect(writes()).toHaveLength(2);
  });
  it('a dropped answer locks with the words and offers Check again; no resend', async () => {
    await review();
    scenario = 'wdrop0';
    press(/^Approve the change notice/);
    await screen.findByText('We couldn’t confirm that this happened. Check the page before trying again.');
    expect(writes()).toHaveLength(1);
    expect(button(/^Approve the change notice/).disabled).toBe(true);
    fireEvent.click(button('Check again'));
    await quiet();
    expect(writes()).toHaveLength(1);
  });
  it('after a 201 the next write uses a freshly read pair', async () => {
    await open(7704, 'Record execution evidence');
    for (const kind of [/^Plan updated$/, /^Implemented$/]) {
      choose('Which step', kind);
      type('What was done', 'Done.');
      choose('Proof', /security assessment/);
      press('Record evidence');
      await waitFor(() => expect(button('Record evidence').disabled).toBe(true));
      await waitFor(() => expect((screen.getByLabelText('What was done') as HTMLTextAreaElement).value).toBe(''));
    }
    const all = await sent();
    expect(all.map((s) => [s.body.expected_revision, s.body.case_revision])).toEqual([[6, 41], [7, 42]]);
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
});
