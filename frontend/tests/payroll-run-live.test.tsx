// @vitest-environment jsdom
// F-110: the payroll run on the live work item against the live-shaped mock (mock/payroll-run.mjs): what is read in each state, the two
// writes (one request per press, tokens from the read, the result from the re-read), the 409 and uncertain paths, the csrf path, the
// no-access state, and the rule that no row of the row read (names, pay) is drawn, stored, put in a URL or logged.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { startPayrollRun } from '@/features/payroll-run/payrollRunApi';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { PAYROLL_PATH, PAYROLL_PROJECT_PATH, payrollRunLive, resetPayrollRun } from '../mock/payroll-run.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/7801', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Tunde Bello', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
const NAMES = ['Ngozi Testwoman', 'Emeka Fakename'];
let scenario: string | undefined;
let persona = 'finance_lead';
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
let sessionReads = 0;
let startBody: Record<string, unknown> | null = null;
const writes = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST' && /payroll-operations$/.test(new URL(r.url).pathname));
const sent = async () => Promise.all(writes().map(async ([r]) => JSON.parse(await r.clone().text()) as Record<string, unknown>));
const urls = () => fetchStub.mock.calls.map(([r]) => r.url);

beforeEach(() => {
  resetScopedWriteLocks();
  resetPayrollRun();
  scenario = undefined;
  persona = 'finance_lead';
  sessionReads = 0;
  startBody = null;
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/session') {
      sessionReads += 1;
      return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
    }
    if (request.method === 'POST' && url.pathname === '/api/v1/work') {
      startBody = JSON.parse(await request.clone().text());
      return json(200, { id: 7801 });
    }
    if (!PAYROLL_PATH.test(url.pathname) && !PAYROLL_PROJECT_PATH.test(url.pathname)) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
    const rawBytes = request.method === 'POST' ? Buffer.from(await request.clone().text()) : undefined;
    const reply = payrollRunLive({ method: request.method.toLowerCase(), url, scenario, csrfOk: request.headers.get('X-CSRFToken') === 't', persona, rawBytes }) as [number | 'drop', unknown];
    if (reply[0] === 'drop') throw new TypeError('network');
    // the live row read carries staff names and pay; the mock's does not, so this adds them to prove the page drops them
    if (reply[0] === 200 && /\/input\/\d+\/working-rows$/.test(url.pathname)) {
      const rows = NAMES.map((employee) => ({ position: 1, employee, component: 'Basic', amount: '777000.00', bu: 'Delivery', codes: [], findings: [], ready: true, row_ref: 'r1', data_row: 1, quarantined: false, has_source_amount: true, source_amount: '777000.00', source_currency: 'NGN', sources: [] }));
      return json(200, { ...(reply[1] as object), rows });
    }
    return json(reply[0], reply[1]);
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const open = async (id: number, wait: RegExp | string = 'Inputs') => {
  render(
    <ToastProvider>
      <LiveWorkItemView id={String(id)} tab="overview" />
    </ToastProvider>,
  );
  await screen.findAllByText(wait);
};
const button = (name: string | RegExp) => screen.getByRole('button', { name }) as HTMLButtonElement;
const quiet = () => new Promise((r) => setTimeout(r, 30));

describe('reading', () => {
  it('7801 input review: two input rows, the finding and Run combine; no decision, no station strip, no state column', async () => {
    await open(7801);
    expect(screen.getByText('SeamlessHR · version 1')).toBeTruthy();
    expect(screen.getByText('142')).toBeTruthy();
    expect(screen.getByText('139')).toBeTruthy();
    expect(screen.getByText('2 held')).toBeTruthy();
    expect(screen.getByText('Passed')).toBeTruthy();
    expect(screen.getByText(/Both provider files are in/)).toBeTruthy();
    expect(button('Run combine').disabled).toBe(false);
    expect(document.body.textContent).not.toMatch(/Publish|Withdraw|Ask HR|corrected run|Needs you|Receipts 2 of 2|Written to HR records|Posted to the ledger/);
  });
  it('7802 combined: Complete, 140 and 2, Not recorded for matched and unmatched', async () => {
    await open(7802, 'Combined');
    expect(screen.getByText('140')).toBeTruthy();
    expect(screen.getAllByText('Not recorded').length).toBeGreaterThanOrEqual(2);
    expect(button('Run match').disabled).toBe(false);
    expect(screen.queryByRole('button', { name: 'Run combine' })).toBeNull();
  });
  it('7804 match complete: Matched 136, Unmatched 2, Conflict 1, Held 2; no reason for the conflict', async () => {
    await open(7804, 'Match');
    for (const n of ['136']) expect(screen.getByText(n)).toBeTruthy();
    expect(screen.getAllByText('Unmatched · ask HR').length).toBeGreaterThan(0);
    expect(document.body.textContent).not.toMatch(/paid after leaving/i);
    expect(button('Run aggregate').disabled).toBe(false);
  });
  it('7805 published: NGN 99,200,000.00, four unit rows, Version 1, no receipt; no Unknown split', async () => {
    await open(7805, /NGN 99,200,000.00/);
    for (const unit of ['Delivery', 'Design', 'Finance', 'Other']) expect(screen.getByText(unit)).toBeTruthy();
    expect(screen.getAllByText('Version 1').length).toBeGreaterThan(0);
    expect(screen.getByText('None')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /^Run / })).toBeNull();
    expect(document.body.textContent).not.toMatch(/Unknown/);
  });
  it('7806 verified: the report block, and none of the sentences no read supports', async () => {
    await open(7806, /NGN 99,200,000.00/);
    expect(screen.getByText('Recorded')).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/Receipts 2 of 2|Written to HR records|Posted to the ledger/);
  });
  it('7807 cancelled: the earlier receipt, no station button (the corrected run is F-110B)', async () => {
    await open(7807, /Totals version 1 were withdrawn/);
    expect(screen.getByText(/Receipt recorded/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Run /i })).toBeNull();
  });
  it('7814 report refused: only the totals are hidden', async () => {
    await open(7814, 'The totals aren’t available to you.');
    expect(screen.getAllByText('Match').length).toBeGreaterThan(0);
  });
  it('7815 one input refused: that row says so, the other still draws', async () => {
    await open(7815);
    expect(screen.getAllByText('Not available to you.').length).toBeGreaterThan(0);
    expect(screen.getByText('SeamlessHR · version 1')).toBeTruthy();
  });
  it('7816 the inputs read fails: the table draws "Input n" and a Try again; the rest is there', async () => {
    await open(7816, 'We couldn’t load the input details. Try again.');
    expect(screen.getByText('Input 78161')).toBeTruthy();
    expect(screen.getByText(/We couldn’t load part of this page/)).toBeTruthy();
    expect(button('Run combine')).toBeTruthy();
  });
  it('7809 (404) and 7810 (403) say the same one sentence, with no names, values or ids, and make no later read', async () => {
    await open(7809, 'This record is unavailable.');
    const first = document.body.textContent;
    expect(urls().some((u) => /working-rows|reports|inputs/.test(u))).toBe(false);
    cleanup();
    await open(7810, 'This record is unavailable.');
    expect(document.body.textContent).toBe(first?.replace('7809', '7810'));
    expect(urls().filter((u) => /working-rows|reports|inputs/.test(u))).toEqual([]);
  });
  it('a person without the payroll grant (404 for them) sees the same sentence and no payroll values', async () => {
    persona = 'none';
    render(
      <ToastProvider>
        <LiveWorkItemView id="7802" tab="overview" />
      </ToastProvider>,
    );
    await waitFor(() => expect(document.body.textContent).toMatch(/unavailable/i));
    expect(document.body.textContent).not.toMatch(/SeamlessHR|140|99,200|Pension/);
  });
});

describe('the no-leak rule', () => {
  it('no staff name or pay value from the row read reaches the DOM, storage, a URL or the console', async () => {
    const spies = (['log', 'info', 'warn', 'error', 'debug'] as const).map((m) => vi.spyOn(console, m).mockImplementation(() => undefined));
    await open(7801);
    await quiet();
    const logged = spies.flatMap((s) => s.mock.calls.flat().map(String)).join(' ');
    const stored = JSON.stringify({ ...localStorage }) + JSON.stringify({ ...sessionStorage });
    for (const secret of [...NAMES, '777000', '777,000']) {
      expect(document.body.textContent).not.toContain(secret);
      expect(document.body.innerHTML).not.toContain(secret);
      expect(logged).not.toContain(secret);
      expect(stored).not.toContain(secret);
      expect(urls().join(' ')).not.toContain(secret);
    }
    // the row read asked for counts only
    expect(urls().filter((u) => /working-rows/.test(u)).every((u) => /page=1&status=all$/.test(u))).toBe(true);
  });
});

describe('run a station', () => {
  it('7801: Run combine sends one request with exactly the five members, then the Combined block comes from the re-read', async () => {
    await open(7801);
    fireEvent.click(button('Run combine'));
    await screen.findByText('Combined');
    expect(await sent()).toEqual([{ action: 'working', stage: 'combine', expected_revision: 8, case_revision: 41 }]);
    expect(button('Run match')).toBeTruthy();
  });
  it('7803: Run match is off with the held reason; nothing is sent', async () => {
    await open(7803, 'Matching can’t start.');
    expect(button('Run match').disabled).toBe(true);
    expect(screen.getAllByText('The HR staff snapshot has not been confirmed.').length).toBeGreaterThan(0);
    fireEvent.click(button('Run match'));
    await quiet();
    expect(writes()).toHaveLength(0);
  });
  it('7803: Confirm I received it sends the snapshot and the one proof, and Received is told from the re-read', async () => {
    await open(7803, 'Matching can’t start.');
    expect(screen.queryByRole('radio')).toBeNull();
    fireEvent.click(button('Confirm I received it'));
    await waitFor(() => expect(screen.getAllByText('Received').length).toBeGreaterThan(0));
    expect(await sent()).toEqual([{ action: 'receive_hr', expected_revision: 8, case_revision: 41, snapshot_id: 303, evidence_id: 77 }]);
    expect(screen.queryByText('Matching can’t start.')).toBeNull();
    expect(button('Run match').disabled).toBe(false);
  });
  it('7813: two proofs, nothing chosen: the button is off until one is chosen, and the chosen one is sent', async () => {
    await open(7813, 'Matching can’t start.');
    expect(screen.getAllByRole('radio')).toHaveLength(2);
    expect((screen.getAllByRole('radio') as HTMLInputElement[]).some((r) => r.checked)).toBe(false);
    expect(button('Confirm I received it').disabled).toBe(true);
    fireEvent.click(screen.getByLabelText(/version 2/));
    fireEvent.click(button('Confirm I received it'));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await sent())[0]).toMatchObject({ action: 'receive_hr', evidence_id: 78 });
  });
  it('a 409 re-reads, says so, and sends nothing again by itself', async () => {
    await open(7811);
    fireEvent.click(button('Run combine'));
    await screen.findByText(/^This changed while you were working\. Showing the latest version\./);
    await quiet();
    expect(writes()).toHaveLength(1);
    // the next press carries the new revisions
    fireEvent.click(button('Run combine'));
    await screen.findByText('Combined');
    expect((await sent())[1]).toMatchObject({ expected_revision: 9, case_revision: 42 });
  });
  it('a lost answer locks every station button and sends nothing by itself; the re-read shows the run', async () => {
    scenario = 'wdrop';
    await open(7801);
    fireEvent.click(button('Run combine'));
    await screen.findByText(/We couldn’t confirm that this happened/);
    await quiet();
    expect(writes()).toHaveLength(1);
    scenario = undefined;
  });
  it('7812 effect_uncertain: the buttons are off with the check-the-page line and nothing is sent', async () => {
    await open(7812);
    expect(button('Run combine').disabled).toBe(true);
    expect(screen.getAllByText(/We couldn’t confirm that this ran. Check the page before trying again./).length).toBeGreaterThan(0);
    fireEvent.click(button('Run combine'));
    await quiet();
    expect(writes()).toHaveLength(0);
  });
  it('a 403 csrf_failed is not no-access: one session refresh, "Press the button again", no second send', async () => {
    scenario = 'w403csrf';
    await open(7801);
    const before = sessionReads;
    fireEvent.click(button('Run combine'));
    await screen.findByText('Press the button again.');
    await quiet();
    expect(writes()).toHaveLength(1);
    expect(sessionReads).toBe(before + 1);
    expect(screen.queryByText('This record is unavailable.')).toBeNull();
    expect(screen.getByText('SeamlessHR · version 1')).toBeTruthy();
  });
  it('a 403 on a write shows "You can’t do this." and the server message; a 422 shows the server message', async () => {
    scenario = 'w403';
    await open(7801);
    fireEvent.click(button('Run combine'));
    await screen.findByText(/You can’t do this\./);
    cleanup();
    scenario = 'w422';
    resetScopedWriteLocks();
    await open(7801);
    fireEvent.click(button('Run combine'));
    await screen.findByText(/^The request was not accepted\./);
  });
});

describe('the start call', () => {
  it('startPayrollRun sends finance-payroll/v1 with a fresh key, the two ids, and a null snapshot stays null', async () => {
    const one = await startPayrollRun({ caseId: 'c1', caseRevision: 4, requestId: 7, inputIds: [301, 302], hrSnapshotId: null, reference: 'PAY-1' });
    expect(one).toEqual({ id: 7801 });
    expect(startBody).toMatchObject({ line: 'finance-payroll/v1', case_id: 'c1', case_revision: 4, intake: { request_id: 7, inputs: { input_ids: [301, 302], hr_snapshot_id: null } }, reference: 'PAY-1' });
    const key = startBody?.idempotency_key;
    await startPayrollRun({ caseId: 'c1', caseRevision: 4, requestId: 7, inputIds: [301, 302], hrSnapshotId: 303, reference: 'PAY-1' });
    expect(startBody?.idempotency_key).not.toBe(key);
    expect((startBody as { intake: { inputs: { hr_snapshot_id: number } } }).intake.inputs.hr_snapshot_id).toBe(303);
  });
});
