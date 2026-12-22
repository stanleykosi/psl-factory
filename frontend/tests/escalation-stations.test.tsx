// @vitest-environment jsdom
// L09 Escalation on the station boards (10 Dec 2026): The problem, Decide to escalate, Draft the message, Review, Send and confirm. The fetch
// stand-in is the escalation mock itself (mock/escalation-live.mjs), so the reads (work, tracking, the escalation) and the writes (decide, send for
// review, review, record the send, the client's answer) are its own shapes. 7202 is the decision (the reader's turn), 7205 the draft, 7206 the
// review, 7213 the send where the PM records it, 7214 a recorded send with the client's answer, 7207 verified, 7208 an uncertain delivery.
import { readFileSync } from 'node:fs';

import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { stationOf, wordCount, type Readback } from '@/features/escalation/escalationModel';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { ESCALATION_PATH, escalationLive, resetEscalationLive } from '../mock/escalation-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/7202', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Camala Chelsea', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const writes = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST' && /\/(reviews|escalation)$/.test(new URL(r.url).pathname));
const sent = async () => Promise.all(writes().map(async ([r]) => ({ path: new URL(r.url).pathname, body: JSON.parse(await r.clone().text()) as Record<string, unknown> })));
const phoneWidth = () => vi.stubGlobal('matchMedia', (q: string) => ({ matches: q.includes('max-width'), media: q, addEventListener: () => {}, removeEventListener: () => {} }));

beforeEach(() => {
  resetScopedWriteLocks();
  resetEscalationLive();
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
    if (!ESCALATION_PATH.test(url.pathname)) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
    const rawBytes = request.method === 'POST' ? Buffer.from(await request.clone().text()) : undefined;
    const [status, body] = escalationLive({ method: request.method.toLowerCase(), url, scenario: undefined, csrfOk: request.headers.get('X-CSRFToken') === 't', persona: 'pm', rawBytes }) as [number, unknown];
    return json(status, body);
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
  await screen.findAllByLabelText('Receipt');
};
const bar = () => screen.getByRole('list', { name: /Escalation stations in order/ });
const station = (n: number, name: RegExp) => fireEvent.click(within(bar()).getByRole('button', { name: new RegExp(`^0${n}.*${name.source}`) }));
const readback = (id: number) => (escalationLive({ method: 'get', url: new URL(`http://mock/api/v1/work/${id}/escalation`), scenario: undefined, csrfOk: true, persona: 'pm' }) as [number, Readback])[1];
const receipt = () => screen.getByLabelText('Receipt');
const line = (label: string) => within(receipt()).getByText(label).nextSibling?.textContent;

describe('the words the stations use', () => {
  it('the station on screen without a tracking read follows the records: no message is the problem or the decision, a message is the draft, the review or the send', () => {
    expect(stationOf(readback(7201))).toBe('problem');
    expect(stationOf(readback(7202))).toBe('decide');
    expect(stationOf(readback(7205))).toBe('draft');
    expect(stationOf(readback(7206))).toBe('review');
    expect(stationOf(readback(7213))).toBe('send');
    expect(stationOf(readback(7208))).toBe('send');
  });
  it('words are counted by whitespace and an empty paragraph has none', () => {
    expect(wordCount('  The dashboard   build starts Monday. ')).toBe(5);
    expect(wordCount('')).toBe(0);
  });
});

describe('five stations: the problem, decide, draft, review, send', () => {
  it('the bar names the five, the current one is the reader’s turn, and each station draws its own page', async () => {
    await open(7202, 'What is being decided');
    expect(within(bar()).getAllByRole('listitem')).toHaveLength(5);
    for (const name of ['The problem', 'Decide to escalate', 'Draft the message', 'Review', 'Send and confirm']) expect(bar().textContent).toContain(name);
    expect(within(bar()).getByText('Your turn')).toBeTruthy();
    expect(within(bar()).getAllByText('Done')).toHaveLength(1);
    // the problem: what was raised and what Tola read, all read only; what the factory does not read yet says PSL to confirm
    station(1, /The problem/);
    expect(screen.getByRole('group', { name: 'What is the problem?' }).textContent).toContain('The signed form is three weeks late');
    expect(screen.getByRole('group', { name: 'ISS-0042 issue' }).textContent).toBe('Data-access form not signed · Open');
    expect(screen.getByRole('group', { name: 'Holding up' }).textContent).toBe('Cutover');
    expect(line('Issue')).toBe('ISS-0042');
    expect(line('Days open')).toBe('12');
    expect(line('Plan, mail and changes')).toBe('PSL to confirm');
    expect(within(receipt()).getAllByRole('button').map((b) => b.textContent)).toEqual(['The escalation’s records']);
    // the draft and the send have nothing to do yet
    station(3, /Draft the message/);
    expect(screen.getByText('Tola is drafting the message')).toBeTruthy();
    station(5, /Send and confirm/);
    expect(screen.getByText('Waiting for the note to be sent')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Record the send' })).toBeNull();
  });

  it('deciding sends one decision, and the page moves to the draft only when the re-read shows it', async () => {
    await open(7202, 'What is being decided');
    expect(screen.getByRole('group', { name: 'Escalate to' }).textContent).toBe('The client');
    for (const name of ['Urgency', 'Reply needed by', 'Copy to']) expect(within(screen.getByRole('group', { name })).queryByText(/./)).toBeTruthy();
    expect(within(receipt()).getAllByText('PSL to confirm')).toHaveLength(3);
    fireEvent.click(within(receipt()).getByRole('button', { name: 'Escalate and let Tola draft' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await sent()).toEqual([{ path: '/api/v1/work/7202/escalation', body: { action: 'decide_client_action', expected_revision: 8, case_revision: 41, request_id: 8800, role: 'PMO Lead', verdict: 'approve', note: '', delegated: false } }]);
    await screen.findAllByText(/Tola’s draft/);
    expect(within(bar()).getAllByText('Done')).toHaveLength(2);
    station(2, /Decide to escalate/);
    expect(screen.getAllByText(/Kemi Adebayo|PMO Lead/).length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: /Escalate and let Tola draft|Don’t escalate/ })).toBeNull();
  });

  it('not escalating and returning wait for a reason and say why; with one, the press is sent trimmed', async () => {
    await open(7202, 'What is being decided');
    const no = within(receipt()).getByRole('button', { name: 'Don’t escalate' }) as HTMLButtonElement;
    expect(no.disabled).toBe(true);
    expect(within(receipt()).getByText('Add a note to return or refuse')).toBeTruthy();
    fireEvent.change(within(receipt()).getByLabelText('Reason, needed to return or not escalate'), { target: { value: '  Their new lead starts Monday.  ' } });
    fireEvent.click(within(receipt()).getByRole('button', { name: 'Don’t escalate' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await sent())[0].body).toMatchObject({ verdict: 'reject', note: 'Their new lead starts Monday.' });
    // the later stations are not on this line's path
    await waitFor(() => expect(within(bar()).getAllByText('Skipped').length).toBeGreaterThan(0));
  });

  it('the draft shows Tola’s message read only, and Send for review sends one request; the page moves to Review from the re-read', async () => {
    await open(7205, 'Tola’s draft');
    expect(screen.getByRole('group', { name: 'Subject' }).textContent).toBe('Escalation to the client');
    expect(screen.getByRole('group', { name: 'What we need' }).textContent).toContain('The signed data-access form');
    expect(line('Paragraphs')).toBe('2');
    expect(line('Tone')).toBe('PSL to confirm');
    expect(screen.queryByRole('textbox', { name: 'What we need' })).toBeNull();
    fireEvent.click(within(receipt()).getByRole('button', { name: 'Send for review' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await sent())[0].body).toEqual({ action: 'request_communication_review', expected_revision: 8, case_revision: 41, version_id: 9101 });
    await screen.findByText(/Read only · the note as the client will see it/);
  });

  it('a verified escalation: every station is done and readable, past stations change nothing, and a receipt is what says it was received', async () => {
    await open(7207, 'Send it');
    expect(within(bar()).getAllByText('Done')).toHaveLength(5);
    expect(screen.getAllByText('VERIFIED').length).toBeGreaterThan(0);
    expect(screen.getByText(/A receipt records that the message was received/)).toBeTruthy();
    for (const [n, name] of [[2, /Decide to escalate/], [3, /Draft the message/], [4, /Review/]] as const) {
      station(n, name);
      expect(screen.queryByRole('button', { name: /^(Escalate and let Tola draft|Don’t escalate|Send for review|Approve|Return|Record the send|Ask Tola)/ })).toBeNull();
    }
    expect(writes()).toHaveLength(0);
  });
});

describe('the review and Download PDF', () => {
  it('Download PDF is at the top of the right panel, before the review chain, and prints the note the client will see', async () => {
    const print = vi.fn();
    vi.stubGlobal('print', print);
    await open(7206, /Read only · the note as the client will see it/);
    const download = within(receipt()).getByRole('button', { name: 'Download PDF' });
    const body = receipt().querySelector('.sl-receipt__body') as HTMLElement;
    expect(body.firstElementChild?.textContent).toBe('What the client will see');
    expect(download.compareDocumentPosition(within(receipt()).getByLabelText('Review')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    const page = screen.getByLabelText('The escalation, as the client will see it');
    expect(within(page).getAllByRole('heading', { level: 2 }).map((h) => h.textContent)).toEqual(['What we need', 'By when']);
    expect(page.textContent).toContain('Amara Nwosu (sponsor)');
    fireEvent.click(download);
    expect(print).toHaveBeenCalledTimes(1);
    const css = readFileSync('src/features/escalation/escalation.css', 'utf8');
    expect(css).toMatch(/\.esc-doc \{ display: none; \}/);
    expect(css).toMatch(/@media print[^]*body:not\(\.shell-check-session\):has\(\.esc-doc\) \* \{ visibility: hidden/);
  });

  it('is on the Review station only, and not before there is a note to download', async () => {
    await open(7206, /Read only · the note as the client will see it/);
    station(3, /Draft the message/);
    await screen.findAllByText(/Tola’s draft/);
    expect(screen.queryByRole('button', { name: 'Download PDF' })).toBeNull();
    station(5, /Send and confirm/);
    expect(screen.queryByRole('button', { name: 'Download PDF' })).toBeNull();
    cleanup();
    await open(7202, 'What is being decided');
    expect(screen.queryByRole('button', { name: 'Download PDF' })).toBeNull();
  });

  it('Approve and Return sit in the panel; Return waits for a reason; approving sends one review and the page moves to Send from the re-read', async () => {
    await open(7206, /Read only · the note as the client will see it/);
    expect(within(receipt()).getAllByRole('button').map((b) => b.textContent).filter((t) => /^(Download PDF|Approve|Return)$/.test(t ?? ''))).toEqual(['Download PDF', 'Approve', 'Return']);
    expect((within(receipt()).getByRole('button', { name: 'Return' }) as HTMLButtonElement).disabled).toBe(true);
    const chain = within(receipt()).getByLabelText('Review');
    const lines = within(chain).getAllByRole('listitem').map((li) => li.textContent);
    expect(lines[0]).toMatch(/^✓TolaDrafted · /);
    expect(lines[1]).toMatch(/^2The PMO LeadYour approval is needed$/);
    expect(lines[2]).toMatch(/^3The project’s PMSends it after approval$/);
    fireEvent.click(within(receipt()).getByRole('button', { name: 'Approve' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await sent()).toEqual([{ path: '/api/v1/work/7206/reviews', body: { kind: 'document', expected_revision: 8, case_revision: 41, version_id: 9101, verdict: 'approve', note: '' } }]);
    await screen.findByText(/Approved by Kemi Adebayo/);
    expect(screen.queryByRole('button', { name: /^(Approve|Return)$/ })).toBeNull();
  });
});

describe('send and confirm', () => {
  it('where sending is not set up the PM records it: who, how, where and when; one request, and the send shows only from the re-read', async () => {
    await open(7213, 'Send it');
    expect((within(receipt()).getByRole('button', { name: 'Record the send' }) as HTMLButtonElement).disabled).toBe(true);
    expect(within(receipt()).getByText('Say who it was sent to')).toBeTruthy();
    fireEvent.change(screen.getByRole('textbox', { name: 'Who it was sent to' }), { target: { value: 'Amara Nwosu' } });
    fireEvent.click(screen.getByRole('radio', { name: 'WhatsApp' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Where (address, link or place)' }), { target: { value: '+234 800 000 0000' } });
    fireEvent.click(within(receipt()).getByRole('button', { name: 'Record the send' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    const [call] = await sent();
    expect(call.body).toMatchObject({ action: 'record_sent', sent_to: 'Amara Nwosu', how: 'whatsapp', where: '+234 800 000 0000' });
    expect(call.body.sent_on).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    await waitFor(() => expect(screen.getByRole('group', { name: 'Sent to' }).textContent).toBe('Amara Nwosu'));
    expect(screen.queryByRole('button', { name: 'Record the send' })).toBeNull();
  });

  it('the client’s answer is written and dated after the send, one request; an answer already recorded is read only', async () => {
    await open(7214, 'The client’s reply');
    expect(screen.getByRole('group', { name: /^Answer / }).textContent).toContain('We will sign on Friday.');
    fireEvent.change(screen.getByRole('textbox', { name: 'What the client said' }), { target: { value: 'Signed form attached to the email.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Record the answer' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await sent())[0].body).toMatchObject({ action: 'record_answer', answer: 'Signed form attached to the email.' });
    await screen.findAllByText(/Signed form attached to the email\./);
  });

  it('an uncertain delivery keeps its recovery: the check, retry and cancel with a reason, and cancel asks first', async () => {
    await open(7208, 'Delivery');
    expect(screen.getByRole('button', { name: 'Check original delivery' })).toBeTruthy();
    const retry = screen.getByRole('button', { name: 'Retry' }) as HTMLButtonElement;
    expect(retry.disabled).toBe(true);
    fireEvent.change(screen.getByRole('textbox', { name: 'Reason (needed to retry or cancel)' }), { target: { value: 'The mail provider confirmed nothing left.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(screen.getByText('Cancel this job?')).toBeTruthy();
    expect(writes()).toHaveLength(0);
    fireEvent.click(screen.getByRole('button', { name: 'Yes, cancel' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await sent())[0].body).toMatchObject({ action: 'recover_delivery', job_id: 9401, operation: 'cancel' });
  });
});

describe('the Costing row rules', () => {
  it('a row is label, field, Why? and nothing after it; there are no source chips and no Keep, Edit or Remove buttons', async () => {
    await open(7202, 'What is being decided');
    station(1, /The problem/);
    const row = screen.getByRole('group', { name: 'ISS-0042 issue' }).closest('.st-row') as HTMLElement;
    expect(row.lastElementChild?.textContent).toBe('Why?');
    expect(row.querySelector('.sl-source__chip, .sl-source')).toBeNull();
    expect(screen.queryByRole('button', { name: /^(Keep|Edit|Remove)\b/ })).toBeNull();
    expect(within(row).queryByRole('button', { name: /^Remove/ })).toBeNull();
  });

  it('what is not recorded says so on its row, as a quiet note only as wide as its words, never as zero or a blank', async () => {
    await open(7202, 'What is being decided');
    const row = screen.getByRole('group', { name: 'Urgency' }).closest('.st-row') as HTMLElement;
    expect(within(row).getByText('PSL to confirm').className).toBe('st-note');
    expect(screen.getByRole('group', { name: 'Urgency' }).textContent).toBe('Not recorded');
    const css = readFileSync('src/features/stations/stations.css', 'utf8');
    expect(/\.st-note \{[^}]*\}/.exec(css)?.[0]).toMatch(/flex: none/);
    expect(/\.st-choices \{[^}]*\}/.exec(css)?.[0]).toMatch(/inline-flex/);
    expect(/\.st-was \{[^}]*\}/.exec(css)?.[0]).toMatch(/position: absolute/);
  });

  it('the summary is sticky and only as tall as its content, and updates with the message', async () => {
    await open(7205, 'Tola’s draft');
    const css = readFileSync('src/features/work-item/live/station-layout.css', 'utf8');
    const rule = /\.sl-receipt \{[^}]*\}/.exec(css)?.[0] ?? '';
    expect(rule).toMatch(/position: sticky/);
    expect(rule).toMatch(/align-self: start/);
    expect(line('Words')).toBe(String(wordCount('The signed data-access form for the Lagoon Health migration.') + wordCount('Friday 4 December, so cutover can start on schedule.')));
  });

  it('there is room above the confirm bar on a phone', () => {
    const css = readFileSync('src/features/work-item/live/station-layout.css', 'utf8');
    expect(css).toMatch(/\.sl-sticky/);
    expect(css).toMatch(/padding-bottom/);
  });
});

describe('on a phone', () => {
  it('the bar is the compact one, the work comes before the receipt card, and the decision is in the sticky bar', async () => {
    phoneWidth();
    await open(7206, /Read only/);
    const phoneBar = screen.getByRole('region', { name: 'Stations' });
    expect(within(phoneBar).getByText(/4 of 5/)).toBeTruthy();
    expect(within(phoneBar).getAllByRole('button', { name: /^Station 0\d/ })).toHaveLength(5);
    const work = screen.getByRole('region', { name: 'Review' });
    expect(work.compareDocumentPosition(receipt()) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(receipt()).getByRole('button', { name: 'Download PDF' })).toBeTruthy();
    const sticky = screen.getByRole('region', { name: 'Your action' });
    expect(within(sticky).getAllByRole('button').map((b) => b.textContent)).toEqual(['Approve', 'Return']);
    fireEvent.click(within(phoneBar).getByRole('button', { name: /^Station 03, Draft/ }));
    await screen.findAllByText(/Tola’s draft/);
  });

  it('the text boxes take 16px text and Download PDF is a full-width tap target', () => {
    const css = readFileSync('src/features/escalation/escalation.css', 'utf8');
    expect(css).toMatch(/\.esc-area \{ min-height: 88px; font-size: 16px; \}/);
    expect(css).toMatch(/\.esc-download \{ width: 100%; min-height: 44px/);
  });
});

describe('the read it relies on', () => {
  it('the readback carries the issue behind the escalation and the review trail the stations are drawn from', () => {
    const r = readback(7206);
    expect(r.problem?.reference).toBe('ISS-0042');
    expect(r.trail).toEqual({ drafted_at: '2026-11-26T15:00:00Z', decision: null });
    expect(readback(7207).trail?.decision?.verdict).toBe('approve');
  });
});
