// @vitest-environment jsdom
// Line 8 (9 Dec 2026): Tola reads the transcript and suggests the summary, decisions and actions. The PM keeps, edits or removes each
// one, adds more by hand and confirms; nothing is sent before the press. A client attendee can own an action. When Tola could not
// read the notes the page says so in plain words and the PM types the minutes. Against a stubbed fetch (the backend is proven by
// tests/test_minutes_transcript.py).
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { MinutesActions } from '@/features/minutes/MinutesActions';
import { heldReason, minutesCommands, NOTES_TOO_OLD, openingRows, type Readback } from '@/features/minutes/minutesModel';
import { StationViewContext } from '@/features/stations/viewing';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const ctx = { workId: 7, caseId: '686d0676-0220-4507-9d87-c1fb29c11603', revision: 4, caseRevision: 9 };

const suggestion = (n: number, over: Record<string, unknown>) => ({ key: `k${n}`, evidence_id: 55, proposed_owner_id: null, proposed_client_owner: null, proposed_due_on: null, ...over });
const ready = {
  state: 'ready',
  message: null,
  summary: 'Kick-off with Kickvale: the signed scope stands.',
  purpose: 'Kick-off with Kickvale',
  held_at: '2026-12-09T10:00',
};
const readback = (tola: Record<string, unknown>, suggestions: unknown[] = []): Readback =>
  ({
    reference: 'MTG-001',
    stage: 'confirmation',
    next_step: '',
    meeting: null,
    notes: { source: 'upload', filename: 'kickoff.pdf', added_by: 'Camala Chelsea', added_at: '2026-12-09T08:40:00Z' },
    audience: 'client',
    can_confirm: true,
    earlier: null,
    actions: [],
    suggestions,
    tola,
    notes_evidence_id: 55,
    extraction_id: suggestions.length > 0 ? 31 : null,
    expected_revision: 4,
    case_revision: 9,
    document: null,
    returned: null,
    review: { can_review: false, verdicts: [], reviewers: [], history: [] },
    sending: { mode: 'none', can_record_sent: false, record_reason: null, sent: null, can_record_answer: false, answers: [] },
  }) as unknown as Readback;
const suggested = [
  suggestion(1, { kind: 'decision', quote: 'we start from the signed SOW', proposed_title: 'Start from the signed SOW; virtual football waits.' }),
  suggestion(2, { kind: 'action', quote: 'I’ll get the sandbox accounts over by the sixteenth.', proposed_title: 'Send the sandbox accounts.', proposed_client_owner: 'Adaeze Okonkwo', proposed_due_on: '2026-12-16' }),
  suggestion(3, { kind: 'action', quote: 'I’ll share the delivery plan by Saturday the twelfth.', proposed_title: 'Share the delivery plan.', proposed_owner_id: 1, proposed_due_on: '2026-12-12' }),
  suggestion(4, { kind: 'action', quote: 'A weekly report every Friday.', proposed_title: 'Send the weekly report.' }),
];

let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const posts = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST');

beforeEach(() => {
  resetScopedWriteLocks();
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname.endsWith('/meetings/options')) return json(200, { participants: [{ id: 1, label: 'Camala Chelsea' }], owners: [{ id: 1, label: 'Camala Chelsea' }] });
    if (request.method === 'POST') return json(200, { work_id: 7, state: 'ready', revision: 5 });
    return json(404, { code: 'not_found', message: 'Not here.' });
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const open = async (r: Readback) => {
  render(
    <ToastProvider>
      <MinutesActions readback={r} ctx={ctx} commands={minutesCommands(r, ctx)} reload={async () => null} onAccessLost={() => undefined} />
    </ToastProvider>,
  );
  await screen.findByRole('button', { name: 'Confirm decisions and actions' });
  await waitFor(() => expect(fetchStub.mock.calls.some(([r]) => r.url.endsWith('/meetings/options'))).toBe(true));
  await act(async () => {});
};

describe('Tola’s suggestions', () => {
  it('open the form filled in, each with the words it came from, and nothing is sent until the PM confirms', async () => {
    await open(readback(ready, suggested));
    expect(screen.getByText(/Tola read the notes and suggests the summary, decisions and actions below/)).toBeTruthy();
    expect(screen.getByText(/Nothing is recorded until you confirm/)).toBeTruthy();
    expect((screen.getByLabelText('Summary') as HTMLTextAreaElement).value).toBe('Kick-off with Kickvale: the signed scope stands.');
    expect((screen.getByLabelText('What the meeting was about') as HTMLInputElement).value).toBe('Kick-off with Kickvale');
    expect((screen.getByLabelText('Decision 1') as HTMLTextAreaElement).value).toBe('Start from the signed SOW; virtual football waits.');
    expect((screen.getByLabelText('Action 1') as HTMLInputElement).value).toBe('Send the sandbox accounts.');
    expect((screen.getByLabelText('Client attendee’s name') as HTMLInputElement).value).toBe('Adaeze Okonkwo');
    // the words each one came from sit behind its Why?
    expect(screen.queryByText(/we start from the signed SOW/)).toBeNull();
    expect(screen.getAllByRole('button', { name: /^Why\? / })).toHaveLength(4);
    fireEvent.click(screen.getByRole('button', { name: 'Why? Decision 1' }));
    expect(screen.getByText(/we start from the signed SOW/)).toBeTruthy();
    expect(posts()).toHaveLength(0);
  });

  it.each([false, true])('preserves the confirmed time including seconds unless the PM changes it (changed %s)', async (changed) => {
    const saved = '2026-12-06T15:40:59.123456+01:00';
    const earlier = { kind: 'status', occurred_at: saved, participant_ids: [], client_attendee_keys: [], summary: 'Confirmed summary', purpose: 'Handover', decisions: ['Keep date.'] };
    await open({ ...readback(ready, suggested), earlier });
    const field = screen.getByLabelText('When it was held') as HTMLInputElement;
    expect(new Date(field.value).toISOString()).toBe('2026-12-06T14:40:00.000Z');
    const revised = '2026-12-07T12:37';
    if (changed) fireEvent.change(field, { target: { value: revised } });
    fireEvent.change(screen.getByLabelText('Summary'), { target: { value: 'Clarified summary.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Confirm decisions and actions' }));
    await waitFor(() => expect(posts()).toHaveLength(1));
    const payload = await posts()[0][0].clone().json();
    expect(payload.minutes.occurred_at).toBe(changed ? new Date(revised).toISOString() : saved);
  });

  it('can be kept, edited, removed or added to, then confirm sends the PM’s set with a client owner and a PSL owner', async () => {
    await open(readback(ready, suggested));
    fireEvent.change(screen.getByLabelText('Action 1'), { target: { value: 'Send the sandbox accounts and the reporting template.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Remove action 3' }));
    // the removed row stays, struck through, with Put back
    expect(screen.getByRole('button', { name: 'Put back' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Add an action' }));
    fireEvent.change(screen.getByLabelText('Action 4'), { target: { value: 'Ask for the regulator’s contact.' } });
    expect(posts()).toHaveLength(0);
    fireEvent.click(screen.getByRole('button', { name: 'Confirm decisions and actions' }));
    await waitFor(() => expect(posts()).toHaveLength(1));
    const [request] = posts()[0];
    expect(new URL(request.url).pathname).toBe('/api/v1/work/7/minutes/confirmation');
    const body = JSON.parse(await request.clone().text());
    expect(body.extraction_id).toBe(31);
    expect(body.minutes.summary).toBe('Kick-off with Kickvale: the signed scope stands.');
    expect(body.minutes.decisions).toEqual([{ text: 'Start from the signed SOW; virtual football waits.', evidence_id: 55, change_evidence_id: null }]);
    const actions = body.minutes.actions as Record<string, unknown>[];
    expect(actions.map((a) => a.description)).toEqual(['Send the sandbox accounts and the reporting template.', 'Share the delivery plan.', 'Ask for the regulator’s contact.']);
    expect(actions[0]).toMatchObject({ owner_id: null, client_owner: 'Adaeze Okonkwo', evidence_id: 55 });
    expect(actions[1]).toMatchObject({ owner_id: 1 });
    expect(actions[1]).not.toHaveProperty('client_owner');
    expect(actions[2]).toMatchObject({ owner_id: null });
    expect(actions[2]).not.toHaveProperty('client_owner');
  });
});

describe('who was there', () => {
  it('stays marked when Tola’s reading arrives and the form opens again from her suggestions (finding 65)', async () => {
    const view = (r: Readback, at: string) => (
      <ToastProvider>
        <StationViewContext.Provider value={at}>
          <MinutesActions readback={r} ctx={ctx} commands={minutesCommands(r, ctx)} reload={async () => null} onAccessLost={() => undefined} />
        </StationViewContext.Provider>
      </ToastProvider>
    );
    const { rerender } = render(view(readback({ state: 'working', message: null, summary: null, purpose: null, held_at: null }), 'meeting'));
    await waitFor(() => expect(fetchStub.mock.calls.some(([r]) => r.url.endsWith('/meetings/options'))).toBe(true));
    fireEvent.click(await screen.findByRole('checkbox', { name: /Camala Chelsea/ }));
    expect(screen.getByRole('checkbox', { name: /Camala Chelsea/ }).getAttribute('aria-checked')).toBe('true');
    // Tola's reading lands: a new extraction opens the form again
    rerender(view(readback(ready, suggested), 'meeting'));
    expect((await screen.findByRole('checkbox', { name: /Camala Chelsea/ })).getAttribute('aria-checked')).toBe('true');
    rerender(view(readback(ready, suggested), 'actions'));
    expect(screen.getByText(/1 person marked present/)).toBeTruthy();
  });
});

describe('notes that are too old', () => {
  const tooOld = (can: boolean) => ({ ...readback({ state: 'reading', message: null, summary: null, purpose: null, held_at: null }), stage: 'draft', can_confirm: false,
    notes: { source: 'upload', filename: 'kickoff.pdf', added_by: 'Camala Chelsea', added_at: '2026-12-09T08:40:00Z', too_old: true, can_replace: can } }) as Readback;
  const view = (r: Readback) => (
    <ToastProvider>
      <StationViewContext.Provider value="draft">
        <MinutesActions readback={r} ctx={ctx} commands={minutesCommands(r, ctx)} reload={async () => null} onAccessLost={() => undefined} />
      </StationViewContext.Provider>
    </ToastProvider>
  );

  it('says so plainly instead of "Nothing is needed from you now", and the PM uploads the notes again from the step (finding 67)', async () => {
    render(view(tooOld(true)));
    expect(screen.getAllByText(NOTES_TOO_OLD).length).toBeGreaterThan(0);
    expect(screen.queryByText(/Nothing is needed from you now/)).toBeNull();
    const send = screen.getByRole('button', { name: 'Upload the notes again' }) as HTMLButtonElement;
    expect(send.disabled).toBe(true);
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File(['notes'], 'kickoff.txt', { type: 'text/plain' })] } });
    await waitFor(() => expect((screen.getByRole('button', { name: 'Upload the notes again' }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole('button', { name: 'Upload the notes again' }));
    await waitFor(() => expect(posts()).toHaveLength(1));
    const [request] = posts()[0];
    expect(new URL(request.url).pathname).toBe('/api/v1/work/7/minutes/notes');
    expect(request.headers.get('Content-Type') ?? '').toContain('multipart/form-data');
  });

  it('offers no upload to someone who may not add notes, but still says why Tola waits', () => {
    render(view(tooOld(false)));
    expect(screen.getAllByText(NOTES_TOO_OLD).length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: 'Upload the notes again' })).toBeNull();
  });
});

describe('typing the minutes', () => {
  it('when Tola could not read the notes the page says so in plain words and the PM types everything', async () => {
    const why = 'Tola could not read these notes just now. Type the summary, decisions and actions from the notes.';
    await open(readback({ state: 'unavailable', message: why, summary: null, purpose: null, held_at: null }));
    expect(screen.getByText(why)).toBeTruthy();
    expect(screen.queryByText(/Tola suggested this/)).toBeNull();
    expect(screen.getByText(/If the client sent you the actions, add them here yourself/)).toBeTruthy();
    expect(screen.getByText('Say when the meeting was held')).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Confirm decisions and actions' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Add an action' }));
    expect(screen.getByLabelText('Action 1')).toBeTruthy();
    expect(within(document.body).queryByLabelText('Client attendee’s name')).toBeNull();
  });

  it('while Tola is still reading, the PM can already type', async () => {
    await open(readback({ state: 'reading', message: 'Tola is reading the notes. You can type the minutes now if you prefer.', summary: null, purpose: null, held_at: null }));
    expect(screen.getByText('Tola is reading the notes. You can type the minutes now if you prefer.')).toBeTruthy();
    expect((screen.getByLabelText('Summary') as HTMLTextAreaElement).value).toBe('');
    expect(screen.getByRole('button', { name: 'Add a decision' })).toBeTruthy();
  });
});

describe('the rows and what is still missing', () => {
  it('opens with the suggestions, a client owner as a name and a PSL owner by id', () => {
    const { decisions, actions } = openingRows(readback(ready, suggested));
    expect(decisions).toEqual([{ text: 'Start from the signed SOW; virtual football waits.', quote: 'we start from the signed SOW', was: 'Start from the signed SOW; virtual football waits.' }]);
    expect(actions.map((a) => [a.owner, a.client, a.due])).toEqual([
      ['client', 'Adaeze Okonkwo', '2026-12-16'],
      ['1', '', '2026-12-12'],
      ['', '', ''],
    ]);
  });

  it('opens with one empty decision when there is nothing to suggest', () => {
    expect(openingRows(readback({ state: 'unavailable', message: 'x', summary: null, purpose: null, held_at: null })).decisions).toEqual([{ text: '' }]);
  });

  it('says which client attendee still needs a name', () => {
    const base = { when: '2026-12-09T10:00', purpose: 'p', summary: 's', decisions: [{ text: '' }] };
    expect(heldReason({ ...base, actions: [{ description: 'a', owner: 'client', client: '', due: '' }] })).toBe('Name the client attendee who owns action 1');
    expect(heldReason({ ...base, actions: [{ description: 'a', owner: 'client', client: 'Ada', due: '' }] })).toBeNull();
    expect(heldReason({ ...base, actions: [] })).toBe('Add at least one decision or action');
  });
});
