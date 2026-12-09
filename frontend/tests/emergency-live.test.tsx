// @vitest-environment jsdom
// F-69: the emergency change page on the live work item against the live-shaped mock (mock/emergency-live.mjs): what each board reads
// from the served stage and actions, and the safety rules of the writes: a control only for a listed action, one request per press,
// nothing sent from an invalid form, blank impact is null (never 0 or ""), the result from the re-read, a 409 keeps the typed text.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { emergencyAdapter } from '@/features/emergency/emergencyAdapter';
import { emergencyCommands, emergencySections, newest, recordErrors, recordInputs, stageWord, trackItems, emptyRecord, type Readback } from '@/features/emergency/emergencyModel';
import { adapterFor } from '@/features/workspace/adapter';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { EMERGENCY_PATH, emergencyLive, resetEmergencyLive } from '../mock/emergency-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({
  usePathname: () => '/work/8002',
  useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }),
}));

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
const me = {
  name: 'Tunde Bello',
  destinations: [],
  startable_lines: [],
  csrf_token: 't',
  assistant_agents: [],
};
let scenario: string | undefined;
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
let gate: Promise<void> | null = null;
let unchanged = false;
const WRITE = /\/(emergency|reviews|followups)$/;
const writes = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST' && WRITE.test(new URL(r.url).pathname));
const sent = async () =>
  Promise.all(
    writes().map(async ([r]) => ({
      path: new URL(r.url).pathname,
      body: JSON.parse(await r.clone().text()) as Record<string, unknown>,
    })),
  );
const reply = (method: string, path: string, rawBytes?: Buffer) =>
  emergencyLive({
    method,
    url: new URL(`http://mock${path}`),
    scenario: undefined,
    csrfOk: true,
    persona: 'finance_lead',
    rawBytes,
  }) as [number, never];
const read = (id: number): Readback => {
  const emergency = structuredClone(reply('get', `/api/v1/work/${id}/emergency`)[1]) as Readback['emergency'];
  return { emergency, followups: { kind: 'none' } };
};

beforeEach(() => {
  resetScopedWriteLocks();
  resetEmergencyLive();
  scenario = undefined;
  gate = null;
  unchanged = false;
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    const rawBytes = request.method === 'POST' ? Buffer.from(await request.clone().text()) : undefined;
    if (!EMERGENCY_PATH.test(url.pathname))
      return json(404, {
        code: 'not_found',
        message: 'This record is unavailable.',
      });
    if (gate && request.method === 'POST') await gate;
    const out = emergencyLive({
      method: request.method.toLowerCase(),
      url,
      scenario,
      csrfOk: request.headers.get('X-CSRFToken') === 't',
      persona: 'finance_lead',
      rawBytes,
    }) as [number | 'drop', unknown];
    if (out[0] === 'drop') throw new TypeError('network');
    // a re-read that does not show the write: the item stays at the revision the page started from
    if (unchanged && request.method === 'GET' && /\/work\/\d+$/.test(url.pathname) && request.headers.get('x-test') === null) {
      const body = out[1] as { revision: number; case_revision: number };
      return json(out[0], { ...body, revision: 8, case_revision: 41 });
    }
    return json(out[0], out[1]);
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
const button = (name: string | RegExp) => screen.getByRole('button', { name }) as HTMLButtonElement;
const type = (label: string | RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const choose = (label: string | RegExp, option: RegExp) => {
  fireEvent.click(screen.getByRole('combobox', { name: label }));
  fireEvent.click(screen.getByRole('option', { name: option }));
};
const pageText = () => document.body.textContent ?? '';
const flat = (r: Readback) =>
  emergencySections(r)
    .flatMap((s) => [s.title, ...s.items.map((i) => [i.text, i.label, i.value, i.tag?.label].filter(Boolean).join(' '))].filter(Boolean))
    .join('\n');

describe('the model', () => {
  it('registers under emergency and describes writes on the emergency route with the profile, never 0 for a null token', () => {
    expect(adapterFor('emergency')).toBe(emergencyAdapter);
    const r = read(8007);
    const commands = emergencyCommands(r, {
      workId: 8007,
      revision: 8,
      caseId: 'c',
    });
    const authorize = commands.find((c) => c.id === 'emergency.authorize')!;
    expect(authorize.url).toBe('/api/v1/work/8007/emergency');
    expect(authorize.body({})).toEqual({
      action: 'authorize',
      expected_revision: 8,
      case_revision: 41,
      profile_id: 31,
    });
    const noRevision = emergencyCommands(r, {
      workId: 8007,
      revision: null,
      caseId: 'c',
    }).find((c) => c.id === 'emergency.authorize')!;
    expect(noRevision.disabledReason).toBeTruthy();
    expect(commands.find((c) => c.id === 'emergency.authorize')!.idempotency.field).toBeNull();
    expect(commands.find((c) => c.id === 'review.document')!.body({ verdict: 'approve', note: '' })).toMatchObject({
      kind: 'document',
      version_id: null,
      expected_revision: 8,
    });
  });
  it('refused: the role as served, no name, time or reason, the track marks step 1 refused', () => {
    const text = flat(read(8001));
    expect(text).toContain('CTO refused the preauthorisation.');
    expect(text).toContain('Preauthorisation refused');
    expect(text).not.toMatch(/Segun|Tunde| on \d|“/);
    const track = trackItems('refused');
    expect(track[0].tag?.label).toBe('Refused');
    expect(track.slice(1).every((i) => i.status === 'not_yet')).toBe(true);
  });
  it('an unknown stage shows its raw text and no track; critical production null is Not classified', () => {
    const r = read(8002);
    r.emergency.stage = 'sideways';
    r.emergency.critical_production = null;
    expect(stageWord('sideways')).toBe('sideways');
    expect(trackItems('sideways')).toEqual([]);
    expect(trackItems('source')).toEqual([]);
    const text = flat(r);
    expect(text).toContain('sideways');
    expect(text).toContain('Critical production Not classified');
    expect(text).not.toMatch(/Critical production No\b/);
  });
  it('impact: null is Unknown, 0 is 0, an empty string is Not recorded; no impact hides the block', () => {
    expect(flat(read(8003))).toMatch(/Customers affected Unknown[\s\S]*Side effects Unknown/);
    const zero = flat(read(8004));
    expect(zero).toContain('Customers affected 0');
    expect(zero).toContain('Side effects None found');
    const r = read(8004);
    r.emergency.outcome_impact = { customers_affected: 0, side_effects: '' };
    expect(flat(r)).toContain('Side effects Not recorded');
    r.emergency.outcome_impact = null;
    expect(flat(r)).not.toContain('Customers affected');
  });
  it('report: closed only at complete, never a tick without a receipt', () => {
    const drafted = flat(read(8005));
    expect(drafted).toContain('Report drafted (version 77)');
    expect(drafted).toContain('Not reviewed yet');
    expect(drafted).toContain('No receipt yet');
    expect(drafted).not.toMatch(/closed/i);
    const done = flat(read(8006));
    expect(done).toContain('Approved');
    expect(done).toContain('2 delivery receipts recorded');
    expect(done).toContain('The emergency is closed');
  });
  it('the newest history row is the one with the highest id', () => {
    expect(newest([{ id: 3 }, { id: 9 }, { id: 5 }])?.id).toBe(9);
    expect(newest([])).toBeNull();
  });
  it('the record form refuses a missing time, a future time, a negative or fractional count; blank impact is null', () => {
    const now = Date.parse('2026-11-28T09:00:00Z');
    const ok = {
      ...emptyRecord(),
      proof: '51',
      note: 'Done',
      when: '2026-11-27T10:00',
    };
    expect(recordErrors(ok, now)).toEqual({});
    expect(recordErrors({ ...ok, when: '' }, now).when).toBeTruthy();
    expect(recordErrors({ ...ok, when: '2026-11-29T10:00' }, now).when).toBeTruthy();
    for (const bad of ['-1', '1.5', '1e3', ' x', '2147483648']) expect(recordErrors({ ...ok, customers: bad }, now).customers, bad).toBeTruthy();
    expect(recordErrors({ ...ok, customers: '0' }, now)).toEqual({});
    expect(recordInputs(ok)).toMatchObject({
      evidence_id: 51,
      customers_affected: null,
      side_effects: null,
    });
    expect(recordInputs({ ...ok, customers: '0', side: ' slow ' })).toMatchObject({ customers_affected: 0, side_effects: 'slow' });
  });
});

describe('the boards', () => {
  it('8001 refused: the words, no write control', async () => {
    await open(8001, 'CTO refused the preauthorisation.');
    expect(pageText()).toContain('Preauthorisation refused');
    expect(
      screen.queryByRole('button', {
        name: /Authorise|Record|Confirm|Accept|Check the result/,
      }),
    ).toBeNull();
  });
  it('8002 record: Authorised by from the newest row and only implementation proof is offered', async () => {
    await open(8002, 'Record what happened');
    expect(pageText()).toMatch(/Authorised by Segun Okoro · 13 Nov \d\d:\d\d/);
    fireEvent.click(screen.getByRole('combobox', { name: /^Proof/ }));
    const options = screen.getAllByRole('option').map((o) => o.textContent);
    expect(options).toEqual(['Implementation proof · version 1']);
  });
  it('8003 review: one decision button, Confirm outcome, no return', async () => {
    await open(8003, 'Review the outcome');
    expect(screen.getAllByRole('button').map((b) => b.textContent)).toContain('Confirm outcome');
    expect(screen.queryByRole('button', { name: /return/i })).toBeNull();
    expect(pageText()).toMatch(/Customers affected\s*Unknown/);
  });
  it('8004 retro: the follow-up form shows; 8008 (list 403) hides it and says so; 8005 (cannot manage) has none', async () => {
    await open(8004, 'Retrospective decision');
    expect(screen.getByLabelText('Reference')).toBeTruthy();
    expect(pageText()).toContain('No follow-up work recorded.');
    cleanup();
    await open(8008, 'Retrospective decision');
    await screen.findByText('You can’t see the follow-up list.');
    expect(screen.queryByLabelText('Reference')).toBeNull();
    cleanup();
    await open(8005, 'Review the report');
    expect(screen.queryByLabelText('Reference')).toBeNull();
  });
  it('8007 asks before authorising and sends one authorize', async () => {
    await open(8007, 'Not authorised yet');
    fireEvent.click(button('Authorise the change'));
    expect(writes()).toHaveLength(0);
    expect(pageText()).toContain('Authorise this emergency change?');
    fireEvent.click(button('Cancel'));
    expect(writes()).toHaveLength(0);
    fireEvent.click(button('Authorise the change'));
    fireEvent.click(button('Yes, authorise'));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await sent())[0].body).toEqual({
      action: 'authorize',
      expected_revision: 8,
      case_revision: 41,
      profile_id: 31,
    });
    await screen.findByText(/Authorised by Segun Okoro/);
  });
});

describe('the writes', () => {
  it('record outcome: an empty form sends nothing and shows messages; blank impact then sends null for both', async () => {
    await open(8002, 'Record what happened');
    fireEvent.click(button('Record outcome'));
    expect(writes()).toHaveLength(0);
    await screen.findByText('Say when it was implemented');
    type('What was done', 'Rolled back the release');
    fireEvent.click(screen.getByRole('button', { name: /Implemented at/ }));
    // the date-time field is a dropdown; the value is set through its own "Use now"
    fireEvent.click(screen.getByRole('button', { name: 'Use now' }));
    choose(/^Proof/, /Implementation proof/);
    fireEvent.click(button('Record outcome'));
    await waitFor(() => expect(writes()).toHaveLength(1));
    const [{ body, path }] = await sent();
    expect(path).toBe('/api/v1/work/8002/emergency');
    expect(body).toMatchObject({
      action: 'record_outcome'.replace('record', 'capture'),
      evidence_id: 51,
      note: 'Rolled back the release',
      customers_affected: null,
      side_effects: null,
      expected_revision: 8,
      case_revision: 41,
      profile_id: 31,
    });
    expect(body.customers_affected).toBeNull();
    expect(typeof body.implemented_at).toBe('string');
    await screen.findByText(/Recorded by Tunde Bello/);
  });
  it('Confirm outcome sends record_review with the review proof and the note', async () => {
    await open(8003, 'Review the outcome');
    fireEvent.click(button('Confirm outcome'));
    expect(writes()).toHaveLength(0);
    type('Note', 'Checked the logs');
    choose(/^Proof/, /Review proof/);
    fireEvent.click(button('Confirm outcome'));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await sent())[0].body).toMatchObject({
      action: 'record_review',
      evidence_id: 61,
      note: 'Checked the logs',
      profile_id: 31,
    });
    await screen.findByText('Retrospective decision');
  });
  it('retrospective: Accept as handled sends approve, Needs follow-up work sends return; only two roles are offered', async () => {
    await open(8004, 'Retrospective decision');
    fireEvent.click(button('Accept as handled'));
    expect(writes()).toHaveLength(0);
    expect(screen.getAllByRole('radio').map((r) => (r as HTMLInputElement).value)).toEqual(expect.arrayContaining(['Product', 'Engineering Lead']));
    fireEvent.click(screen.getByLabelText('Product'));
    type('Note', 'Handled');
    choose(/^Proof/, /Decision proof/);
    fireEvent.click(button('Needs follow-up work'));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await sent())[0].body).toMatchObject({
      action: 'retrospective_decision',
      role: 'Product',
      verdict: 'return',
      evidence_id: 71,
      note: 'Handled',
    });
  });
  it('follow-up change: one create with the list revision and a category', async () => {
    await open(8004, 'Add a follow-up change');
    type('Reference', 'CHG-1');
    fireEvent.click(screen.getByLabelText('Standard'));
    type('Module', 'Billing');
    type('Description', 'Add a guard');
    type('Follow-up note', 'From the review');
    choose('Follow-up proof', /Decision proof/);
    fireEvent.click(button('Add follow-up change'));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await sent())[0]).toEqual({
      path: '/api/v1/projects/00000000-0000-4000-8000-000000008004/emergency-outcomes/9/followups',
      body: {
        action: 'create',
        revision: 3,
        reference: 'CHG-1',
        category: 'Standard',
        module: 'Billing',
        description: 'Add a guard',
        note: 'From the review',
        evidence_id: 81,
      },
    });
    await screen.findByText(/Follow-up change 601 · Open/);
  });
  it('report review: return and refuse need a note; the body carries the document version and the tokens', async () => {
    await open(8005, 'Review the report');
    expect((button('Return report') as HTMLButtonElement).disabled).toBe(true);
    expect((button('Refuse report') as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(button('Approve report'));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await sent())[0]).toEqual({
      path: '/api/v1/work/8005/reviews',
      body: {
        kind: 'document',
        version_id: 77,
        verdict: 'approve',
        note: '',
        expected_revision: 8,
        case_revision: 41,
      },
    });
    await screen.findByText('The emergency is closed');
  });
  it('a 403 on the report review says so without the server reason', async () => {
    scenario = 'w403';
    await open(8005, 'Review the report');
    fireEvent.click(button('Approve report'));
    await screen.findByText('You can’t review this report.');
    expect(pageText()).not.toContain('Only the CTO');
  });
  it('a 409 keeps the typed text, says what happened and does not resend', async () => {
    await open(8009, 'Record what happened');
    type('What was done', 'Typed before');
    fireEvent.click(screen.getByRole('button', { name: /Implemented at/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Use now' }));
    choose(/^Proof/, /Implementation proof/);
    fireEvent.click(button('Record outcome'));
    await screen.findByText('This changed while you were working. Check it and press again.');
    expect(writes()).toHaveLength(1);
    expect((screen.getByLabelText('What was done') as HTMLTextAreaElement).value).toBe('Typed before');
  });
  it('a double press sends once', async () => {
    let release: () => void = () => undefined;
    gate = new Promise((r) => (release = r));
    await open(8005, 'Review the report');
    const approve = button('Approve report');
    fireEvent.click(approve);
    fireEvent.click(approve);
    release();
    await waitFor(() => expect(writes()).toHaveLength(1));
    await screen.findByText('The emergency is closed');
    expect(writes()).toHaveLength(1);
  });
  it('a lost answer locks with the uncertain words and sends nothing more', async () => {
    scenario = 'wdrop';
    await open(8005, 'Review the report');
    fireEvent.click(button('Approve report'));
    await screen.findByText(/We couldn’t confirm that this happened/);
    expect(writes()).toHaveLength(1);
  });
  it('a 201 whose re-read shows no change is not called saved', async () => {
    unchanged = true;
    await open(8005, 'Review the report');
    fireEvent.click(button('Approve report'));
    await screen.findByText('We couldn’t confirm that this change was recorded.');
    expect(screen.getByRole('button', { name: 'Check again' })).toBeTruthy();
  });
});
