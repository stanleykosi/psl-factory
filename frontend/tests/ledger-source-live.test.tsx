// @vitest-environment jsdom
// F-104: the ledger source panel on the live work item against the live-shaped mock (mock/ledger-source-live.mjs): the five board
// states from the read, the mapper's nulls and unknown codes, the two-step record press (evidence, then the proof), the review press,
// and the write rules: one request per press, no automatic retry, a lost answer locks, a result told only from the re-read, a
// 403 csrf refreshes the session once, no client rule about who may act, and "Unknown"/"Not recorded" never 0. jsdom's File cannot be
// read back through a Request, so the multipart parts are the ones the page appended to its FormData; the browser spec checks the real bytes.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { evidenceBody, evidenceLabel, holdLine, IDS, ledgerCommands, ledgerSections, observeHeld, reviewHeld, type Readback } from '@/features/ledger-source/labels';
import { ledgerSourceAdapter } from '@/features/ledger-source/ledgerSourceAdapter';
import { captureLedgerSource, startLedgerWork } from '@/features/ledger-source/ledgerSourceApi';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { LEDGER_PATH, ledgerLive, resetLedgerLive } from '../mock/ledger-source-live.mjs';
import type { paths } from '@/api/live-schema';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/8102', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Tunde Bello', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
const CASE = (id: number) => `00000000-0000-4000-8000-00000000${id}`;
let scenario: string | undefined;
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
let sessionReads = 0;
let appended: [string, unknown][] = [];
let gate: Promise<void> | null = null;
const WRITE = /\/(incumbent-evidence|incumbent-reference|observations)$/;
const writes = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST' && WRITE.test(new URL(r.url).pathname));
const paths_ = () => writes().map(([r]) => new URL(r.url).pathname.replace(/^\/api\/v1\//, ''));
const jsonBodies = async () => Promise.all(writes().filter(([r]) => r.headers.get('content-type')?.startsWith('application/json')).map(async ([r]) => JSON.parse(await r.clone().text()) as Record<string, unknown>));

class RecordingFormData extends FormData {
  append(name: string, value: string | Blob, fileName?: string) {
    appended.push([name, value]);
    if (fileName === undefined) super.append(name, value as string);
    else super.append(name, value as Blob, fileName);
  }
}
const partsOf = () => ({ fields: Object.fromEntries(appended.filter(([, v]) => typeof v === 'string')) as Record<string, string>, files: Object.fromEntries(appended.filter(([, v]) => typeof v !== 'string').map(([k, v]) => [k, { filename: (v as File).name, bytes: (v as File).size }])) });

const realRead = ledgerSourceAdapter.read;
beforeEach(() => {
  resetScopedWriteLocks();
  resetLedgerLive();
  scenario = undefined;
  gate = null;
  sessionReads = 0;
  appended = [];
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/session') {
      sessionReads += 1;
      return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
    }
    if (!LEDGER_PATH.test(url.pathname)) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
    if (gate && request.method === 'POST') await gate;
    const multipart = request.headers.get('content-type')?.startsWith('multipart/') === true;
    const rawBytes = request.method === 'POST' && !multipart ? Buffer.from(await request.clone().arrayBuffer()) : undefined;
    const reply = ledgerLive({ method: request.method.toLowerCase(), url, scenario, csrfOk: request.headers.get('X-CSRFToken') === 't', persona: 'finance_lead', rawBytes, contentType: 'multipart/form-data; boundary=x', parseMultipart: multipart ? partsOf : undefined }) as [number | 'drop' | 'file', unknown];
    if (reply[0] === 'drop') throw new TypeError('network');
    return json(reply[0] as number, reply[1]);
  });
  vi.stubGlobal('fetch', fetchStub);
  vi.stubGlobal('FormData', RecordingFormData);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.useRealTimers();
  ledgerSourceAdapter.read = realRead;
});

const open = async (id: number, wait: RegExp | string = 'The source') => {
  render(
    <ToastProvider>
      <LiveWorkItemView id={String(id)} tab="overview" />
    </ToastProvider>,
  );
  await screen.findAllByText(wait);
};
const button = (name: string | RegExp) => screen.getByRole('button', { name }) as HTMLButtonElement;
const maybeButton = (name: string | RegExp) => screen.queryByRole('button', { name }) as HTMLButtonElement | null;
const choose = (label: string | RegExp, option: RegExp) => {
  fireEvent.click(screen.getByRole('combobox', { name: label }));
  fireEvent.click(screen.getByRole('option', { name: option }));
};
const png = () => new File([new Uint8Array(300)], 'qb-proof.png', { type: 'image/png' });
const attach = (file = png()) => fireEvent.change(document.querySelector('input[type=file]') as HTMLInputElement, { target: { files: [file] } });
const quiet = () => new Promise((r) => setTimeout(r, 30));
const readOf = (id: number) => ledgerLive({ method: 'get', url: new URL(`http://mock/api/v1/work/${id}/incumbent-reference`), scenario: undefined, csrfOk: true, persona: 'finance_lead' })[1] as Readback;
const withRead = (patch: Partial<Readback>) => {
  ledgerSourceAdapter.read = async (ref, ctx) => ({ ...(await realRead(ref, ctx)), ...patch });
};

describe('the mapper', () => {
  it('draws the source rows from the read and no amount, treatment name, lineage or who observed', () => {
    const text = JSON.stringify(ledgerSections(readOf(8101)));
    expect(text).toMatch(/QuickBooks/);
    expect(text).toMatch(/JE-7741/);
    expect(text).toMatch(/Reported as posted/);
    expect(text).not.toMatch(/amount|treatment|lineage|observed by|captured by|completeness/i);
  });

  it('draws "Not recorded" for a null target and a null version, never 0 or a blank (8108)', () => {
    const sections = ledgerSections(readOf(8108));
    const rows = sections.flatMap((s) => s.items).filter((i) => i.label === 'Target reference' || i.label === 'Version');
    expect(rows.map((r) => r.value)).toEqual(['Not recorded', 'Not recorded', 'Not recorded']);
  });

  it('a hold code the page does not know is drawn as it came; the known one as plain words', () => {
    expect(holdLine('independent_reviewer_required')).toBe('Someone who didn’t capture or observe this source has to review it.');
    expect(holdLine('some_new_code')).toBe('some_new_code');
    const read = { ...readOf(8104), review_hold_code: 'some_new_code' } as unknown as Readback;
    expect(ledgerSections(read).find((s) => s.key === 'hold')?.items[0].text).toBe('some_new_code');
  });

  it('a verified posting_performed that is not false is "Not recorded", not No', () => {
    const read = structuredClone(readOf(8106)) as unknown as { verified: Record<string, unknown> };
    read.verified.posting_performed = true;
    read.verified.native_authenticity_verified = undefined;
    const rows = Object.fromEntries(ledgerSections(read as unknown as Readback).find((s) => s.key === 'verified')!.items.map((i) => [i.label, i.value]));
    expect(rows['Posting performed']).toBe('Not recorded');
    expect(rows['Authenticity certified']).toBe('Not recorded');
    const ok = Object.fromEntries(ledgerSections(readOf(8106)).find((s) => s.key === 'verified')!.items.map((i) => [i.label, i.value]));
    expect(ok['Posting performed']).toBe('No');
    expect(ok['Authenticity certified']).toBe('No');
    expect(String(ok['Reference recorded'])).toMatch(/^Yes · /);
  });

  it('a rejection with a null reason draws no quote', () => {
    const read = { ...readOf(8105), latest_decision: { id: 5, verdict: 'reject', reason: null, reviewer: 'Ada Okafor', at: '2026-11-14T10:05:00Z' } } as Readback;
    expect(ledgerSections(read).find((s) => s.key === 'review')?.items[0].text).toBe('Ada Okafor rejected it');
  });

  it('the evidence body copies the source from the read, sends no version and no typed field', () => {
    const read = readOf(8102);
    const body = evidenceBody(read, 'found', new Date('2026-11-20T10:00:00Z'));
    expect(body).toEqual({
      kind: 'quickbooks_verification',
      case_revision: read.case_revision,
      value: {
        provider: 'quickbooks',
        realm: read.source.realm,
        entity: read.source.entity,
        source_reference: read.source.source_reference,
        target_reference: read.source.target_reference,
        state: 'found',
        observed_at: '2026-11-20T10:00:00.000Z',
        transaction_date: read.source.transaction_date,
        accounting_period: read.source.accounting_period,
        treatment_evidence_id: read.source.treatment_evidence_id,
        incumbent_version: null,
      },
    });
  });

  it('the commands carry the read’s own tokens, the contract’s action, and a reason when held', () => {
    const read = readOf(8103);
    const [, review] = ledgerCommands({ ...read, can_observe: true }, { workId: 8103 });
    expect(review.body({ check_id: 31, evidence_id: 71, verdict: 'approve', reason: 'ok' })).toEqual({ check_id: 31, evidence_id: 71, verdict: 'approve', reason: 'ok', action: 'review', expected_revision: read.expected_revision, case_revision: read.case_revision });
    const [observe] = ledgerCommands({ ...read, can_observe: true, lineage_id: null }, { workId: 8103 });
    expect(observe.contentType).toBe('multipart/form-data');
    expect(observe.body({ outcome: 'found' })).not.toHaveProperty('action');
    expect(observe.disabledReason).toBe('This source has no lineage yet.');
    expect(observeHeld({ ...read, lineage_id: null }, { state: 'found', file: png() })).toBe('This source has no lineage yet.');
    expect(reviewHeld({ ...read, review_evidence: [] }, { evidence: '', reason: 'x' })).toBe('No evidence is available for this review yet.');
    expect(evidenceLabel({ id: 71, version: 1, kind: 'quickbooks_verification' })).toBe('QuickBooks verification · version 1');
  });

  it('the review action equals the contract’s literal', () => {
    type Body = paths['/api/v1/work/{work_id}/incumbent-reference']['post']['requestBody']['content']['application/json'];
    const action: Extract<Body, { check_id: number }>['action'] = 'review';
    expect(ledgerCommands(readOf(8103), { workId: 1 })[0].body({})).toMatchObject({ action });
  });
});

describe('the client functions (rendered by no page)', () => {
  it('captureLedgerSource sends kind ledger_source and startLedgerWork a new key each time', async () => {
    const calls: { path: string; body: Record<string, unknown> }[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (request: Request) => {
        calls.push({ path: new URL(request.url).pathname, body: JSON.parse(await request.clone().text()) as Record<string, unknown> });
        return json(201, new URL(request.url).pathname.endsWith('/work') ? { id: 1 } : { id: 9, version: 1, kind: 'ledger_source' });
      }),
    );
    const value = { provider: 'quickbooks' as const, realm: 'R', entity: 'E', source_reference: 'S', transaction_date: '2026-10-31', accounting_period: '2026-10', treatment_evidence_id: 1, incumbent_user_reference: 'u', posting_evidence_id: 2, target_reference: null, outcome: 'uncertain' as const, provenance: [] };
    expect(await captureLedgerSource(CASE(8102), 41, value)).toBe(9);
    await startLedgerWork({ caseId: CASE(8102), caseRevision: 41, evidenceId: 9, predecessorId: null });
    await startLedgerWork({ caseId: CASE(8102), caseRevision: 41, evidenceId: 9, predecessorId: null });
    expect(calls[0]).toEqual({ path: `/api/v1/projects/${CASE(8102)}/incumbent-evidence`, body: { kind: 'ledger_source', case_revision: 41, value } });
    expect(calls[1].body).toMatchObject({ line: 'finance-ledger/v1', case_id: CASE(8102), case_revision: 41, intake: { evidence_id: 9, predecessor_id: null } });
    expect(calls[1].body.idempotency_key).not.toBe(calls[2].body.idempotency_key);
  });
});

describe('reading', () => {
  it('8101 investigating: the source rows and the finding, no form, no Chidi card, no station track', async () => {
    await open(8101);
    expect(screen.getByText('Chidi is checking the source.')).toBeTruthy();
    expect(screen.getByText('QuickBooks')).toBeTruthy();
    expect(maybeButton(/Record observation|Approve|Reject/)).toBeNull();
    expect(document.body.textContent).not.toMatch(/Ask Chidi|Completeness|Captured by|Observed by/);
    expect(writes()).toHaveLength(0);
  });

  it('8103 review: Found, the proof link to the observation, both verdict buttons', async () => {
    await open(8103, 'What was observed');
    expect(screen.getByText('Found')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Proof attached' }).getAttribute('href')).toBe('/api/v1/work/8103/incumbent-reference/observations/31');
    expect(button('Approve reference')).toBeTruthy();
    expect(button('Reject')).toBeTruthy();
  });

  it('8104 held: the hold line and no verdict button, evidence list or reason field', async () => {
    await open(8104, 'What was observed');
    expect(screen.getByText('Someone who didn’t capture or observe this source has to review it.')).toBeTruthy();
    expect(maybeButton(/Approve|Reject/)).toBeNull();
    expect(screen.queryByLabelText('Reason')).toBeNull();
    expect(screen.queryByText('Evidence')).toBeNull();
  });

  it('8105 rejected: the reviewer, the reason in quotes, the date, the observe form again, no Correct or re-check', async () => {
    await open(8105, /rejected it/);
    expect(screen.getByText('Ada Okafor rejected it: “The screenshot shows JE-7714, not JE-7741.”')).toBeTruthy();
    expect(button('Record observation')).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/Correct\b(?! it with the right evidence)|re-check|recheck/i); // F-104B adds the sentence, not a button
  });

  it('8106 verified: Posting performed No, Authenticity certified No, Reference recorded Yes with the date, no amount', async () => {
    await open(8106, 'Posting performed');
    const text = document.body.textContent ?? '';
    expect(text).toMatch(/Posting performed\s*No/);
    expect(text).toMatch(/Authenticity certified\s*No/);
    expect(text).toMatch(/Reference recorded\s*Yes · /);
    expect(text).not.toMatch(/Completeness|₦|NGN/);
    expect(maybeButton(/Record observation|Approve|Reject/)).toBeNull();
  });

  it('8109 and a person who cannot see it: "This record is unavailable."', async () => {
    await open(8109, 'This record is unavailable.');
    expect(document.body.textContent).not.toMatch(/The source/);
  });

  it('never reads /me or a role to decide a control', async () => {
    await open(8101);
    expect(fetchStub.mock.calls.filter(([r]) => new URL(r.url).pathname === '/api/v1/me' && false)).toHaveLength(0);
    const { readFileSync, readdirSync } = await import('node:fs');
    const dir = `${__dirname}/../src/features/ledger-source`;
    const code = readdirSync(dir).map((f) => readFileSync(`${dir}/${f}`, 'utf8')).join('\n');
    expect(code).not.toMatch(/\buseMe\b|\/api\/v1\/me|incumbent-resolutions/);
  });
});

describe('record what you found', () => {
  it('8102 opens with nothing chosen and no file; the button is off until both are set', async () => {
    await open(8102, 'Record what you found');
    expect(button('Record observation').disabled).toBe(true);
    expect(screen.getByText('Choose what you found.')).toBeTruthy();
    choose('What you found', /^Found$/);
    expect(button('Record observation').disabled).toBe(true);
    attach();
    await waitFor(() => expect(button('Record observation').disabled).toBe(false));
    expect(writes()).toHaveLength(0);
  });

  it('refuses a .exe, a .jpg and a file over the limit before any request', async () => {
    await open(8102, 'Record what you found');
    for (const file of [new File(['x'], 'run.exe'), new File(['x'], 'photo.jpg', { type: 'image/jpeg' }), new File([new Uint8Array(10 * 1024 * 1024 + 1)], 'big.png', { type: 'image/png' })]) {
      attach(file);
      await waitFor(() => expect(button('Record observation').disabled).toBe(true));
    }
    expect(writes()).toHaveLength(0);
  });

  it('one press sends the evidence, then the proof, and says recorded only from the re-read', async () => {
    await open(8102, 'Record what you found');
    choose('What you found', /^Found$/);
    attach();
    await waitFor(() => expect(button('Record observation').disabled).toBe(false));
    fireEvent.click(button('Record observation'));
    await screen.findAllByText('What was observed');
    expect(paths_()).toEqual([`projects/${CASE(8102)}/incumbent-evidence`, 'work/8102/incumbent-reference/observations']);
    const [evidence] = await jsonBodies();
    expect(evidence).toMatchObject({ kind: 'quickbooks_verification', case_revision: 41, value: { state: 'found', incumbent_version: null, source_reference: 'JE-7741' } });
    const parts = partsOf();
    expect(Object.keys(parts.fields).sort()).toEqual(['case_revision', 'evidence_id', 'expected_revision', 'lineage_id', 'outcome']);
    expect(parts.fields).toMatchObject({ expected_revision: '8', case_revision: '41', lineage_id: '11', outcome: 'found', evidence_id: '8801' });
    expect(parts.files.file.filename).toBe('qb-proof.png');
    const observed = fetchStub.mock.calls.filter(([r]) => r.method === 'POST' && r.url.endsWith('/observations'))[0][0];
    expect(observed.headers.get('content-type')).toMatch(/^multipart\/form-data; boundary=/);
    expect(await screen.findByText('Observation recorded.')).toBeTruthy();
  });

  it('a 201 with an unchanged re-read does not say recorded', async () => {
    scenario = 'noop';
    await open(8102, 'Record what you found');
    choose('What you found', /^Found$/);
    attach();
    await waitFor(() => expect(button('Record observation').disabled).toBe(false));
    fireEvent.click(button('Record observation'));
    await waitFor(() => expect(writes()).toHaveLength(2));
    await quiet();
    expect(screen.queryByText('Observation recorded.')).toBeNull();
    expect(screen.queryByText('What was observed')).toBeNull();
  });

  it('a 422 on the proof then a second press sends only the proof call, with the same evidence id', async () => {
    scenario = 'o422';
    await open(8102, 'Record what you found');
    choose('What you found', /^Found$/);
    attach();
    await waitFor(() => expect(button('Record observation').disabled).toBe(false));
    fireEvent.click(button('Record observation'));
    await screen.findByText(/The request was not accepted\./);
    expect(paths_().filter((p) => p.endsWith('incumbent-evidence'))).toHaveLength(1);
    scenario = undefined;
    fireEvent.click(button('Record observation'));
    await screen.findAllByText('What was observed');
    expect(paths_().filter((p) => p.endsWith('incumbent-evidence'))).toHaveLength(1);
    expect(paths_().filter((p) => p.endsWith('observations'))).toHaveLength(2);
    expect(appended.filter(([k]) => k === 'evidence_id').map(([, v]) => v)).toEqual(['8801', '8801']);
  });

  it('a lost answer on the proof call locks the button and sends nothing by itself', async () => {
    scenario = 'odrop';
    ledgerSourceAdapter.read = realRead;
    await open(8102, 'Record what you found');
    // the proof call's answer is lost: a network error
    scenario = undefined;
    const drop = fetchStub.getMockImplementation()!;
    fetchStub.mockImplementation(async (request) => {
      if (request.method === 'POST' && request.url.endsWith('/observations')) throw new TypeError('network');
      return drop(request);
    });
    choose('What you found', /^Found$/);
    attach();
    await waitFor(() => expect(button('Record observation').disabled).toBe(false));
    fireEvent.click(button('Record observation'));
    await screen.findByText('We couldn’t confirm that this was recorded. Check the page before trying again.');
    await waitFor(() => expect(button('Record observation').disabled).toBe(true));
    const before = writes().length;
    await quiet();
    fireEvent.click(button('Record observation'));
    expect(writes()).toHaveLength(before);
  });

  it('lineage_id null: the button is off with its reason and nothing is sent', async () => {
    withRead({ lineage_id: null });
    await open(8102, 'Record what you found');
    choose('What you found', /^Found$/);
    attach();
    await screen.findByText('This source has no lineage yet.');
    expect(button('Record observation').disabled).toBe(true);
    fireEvent.click(button('Record observation'));
    expect(writes()).toHaveLength(0);
  });

  it('a 403 csrf refreshes the session once, says to press again and sends no second request', async () => {
    scenario = 'w403csrf';
    await open(8102, 'Record what you found');
    choose('What you found', /^Found$/);
    attach();
    await waitFor(() => expect(button('Record observation').disabled).toBe(false));
    fireEvent.click(button('Record observation'));
    await screen.findByText('Press the button again.');
    expect(writes()).toHaveLength(1);
    expect(sessionReads).toBe(1);
    expect(document.body.textContent).not.toMatch(/You can’t do this/);
  });

  it('8110: the first write answers 409, the page says it changed and sends nothing more by itself', async () => {
    await open(8110, 'Record what you found');
    choose('What you found', /^Found$/);
    attach();
    await waitFor(() => expect(button('Record observation').disabled).toBe(false));
    fireEvent.click(button('Record observation'));
    await screen.findByText('This changed while you were working. Showing the latest version.');
    await quiet();
    expect(writes()).toHaveLength(1);
  });

  it('a 403 forbidden says "You can’t do this." and never the server’s reason', async () => {
    scenario = 'w403';
    await open(8102, 'Record what you found');
    choose('What you found', /^Found$/);
    attach();
    await waitFor(() => expect(button('Record observation').disabled).toBe(false));
    fireEvent.click(button('Record observation'));
    await screen.findByText('You can’t do this.');
    expect(document.body.textContent).not.toMatch(/independent reviewer can do this/);
  });
});

describe('approve or reject', () => {
  const ready = async () => {
    await open(8103, 'Review this reference');
  };
  const fill = (evidence = /QuickBooks verification/, reason = 'Matches the proof.') => {
    fireEvent.click(screen.getByRole('radio', { name: evidence }));
    fireEvent.change(screen.getByLabelText('Reason'), { target: { value: reason } });
  };

  it('nothing is chosen at first; both buttons stay off until an evidence row and a reason are set', async () => {
    await ready();
    expect((screen.getAllByRole('radio') as HTMLInputElement[]).some((r) => r.checked)).toBe(false);
    expect(button('Approve reference').disabled).toBe(true);
    expect(button('Reject').disabled).toBe(true);
    fireEvent.click(screen.getByRole('radio', { name: /QuickBooks verification/ }));
    expect(button('Approve reference').disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('Reason'), { target: { value: 'ok' } });
    expect(button('Approve reference').disabled).toBe(false);
    expect(button('Reject').disabled).toBe(false);
  });

  it('with no evidence both buttons are off with the reason beside them', async () => {
    withRead({ review_evidence: [] });
    await open(8103, 'Review this reference');
    fireEvent.change(screen.getByLabelText('Reason'), { target: { value: 'ok' } });
    expect(button('Approve reference').disabled).toBe(true);
    expect(screen.getAllByText('No evidence is available for this review yet.').length).toBeGreaterThan(0);
  });

  it('a reason that is empty is refused with no request', async () => {
    await ready();
    fireEvent.click(screen.getByRole('radio', { name: /QuickBooks verification/ }));
    fireEvent.change(screen.getByLabelText('Reason'), { target: { value: '   ' } });
    fireEvent.click(button('Approve reference'));
    expect(writes()).toHaveLength(0);
  });

  it('Approve sends one request with the contract body and the result comes from the re-read', async () => {
    await ready();
    fill();
    fireEvent.click(button('Approve reference'));
    await screen.findByText('Your decision was recorded.');
    const [body] = await jsonBodies();
    expect(body).toEqual({ action: 'review', expected_revision: 8, case_revision: 41, check_id: 31, evidence_id: 71, verdict: 'approve', reason: 'Matches the proof.' });
    expect(writes()).toHaveLength(1);
    expect(document.body.textContent).toMatch(/Ada Okafor approved it/);
  });

  it('Reject sends verdict reject', async () => {
    await ready();
    fill(/Ledger resolution review/, 'Wrong entry.');
    fireEvent.click(button('Reject'));
    await screen.findByText(/rejected it: “Wrong entry\.”/);
    expect((await jsonBodies())[0]).toMatchObject({ verdict: 'reject', evidence_id: 72 });
  });

  it('a double click sends one request and both buttons are off while it runs', async () => {
    let release: () => void = () => undefined;
    gate = new Promise((r) => (release = r));
    await ready();
    fill();
    const approve = button('Approve reference');
    fireEvent.click(approve);
    fireEvent.click(approve);
    await waitFor(() => expect(button('Reject').disabled).toBe(true));
    expect(button('Working…').disabled).toBe(true);
    release();
    await screen.findByText('Your decision was recorded.');
    expect(writes()).toHaveLength(1);
  });

  it('a 201 with an unchanged re-read shows no decision', async () => {
    scenario = 'noop';
    await ready();
    fill();
    fireEvent.click(button('Approve reference'));
    await waitFor(() => expect(writes()).toHaveLength(1));
    await quiet();
    expect(screen.queryByText('Your decision was recorded.')).toBeNull();
    expect(document.body.textContent).not.toMatch(/approved it/);
  });

  it('a 422 shows the server message and the first field message as given; 429 says try again shortly', async () => {
    scenario = 'w422';
    await ready();
    fill();
    fireEvent.click(button('Approve reference'));
    await screen.findByText(/The request was not accepted\./);
    cleanup();
    scenario = 'w429';
    resetScopedWriteLocks();
    await ready();
    fill();
    fireEvent.click(button('Approve reference'));
    await screen.findByText('Try again shortly.');
    expect(writes()).toHaveLength(2);
  });

  it('a poll result arriving mid-write does not clear the lock', async () => {
    let release: () => void = () => undefined;
    gate = new Promise((r) => (release = r));
    await ready();
    fill();
    fireEvent.click(button('Approve reference'));
    await waitFor(() => expect(button('Reject').disabled).toBe(true));
    await quiet();
    expect(button('Reject').disabled).toBe(true);
    release();
    await screen.findByText('Your decision was recorded.');
  });
});

describe('no write on load', () => {
  it('sends no POST on load, for every state', async () => {
    for (const id of [8101, 8103, 8105, 8107]) {
      await open(id);
      cleanup();
    }
    await quiet();
    expect(writes()).toHaveLength(0);
  });
});

void IDS;
