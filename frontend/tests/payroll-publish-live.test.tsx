// @vitest-environment jsdom
// F-110B: the payroll run's publish, replace, restart, ask-HR and receipt writes on the live work item against the live-shaped mock
// (mock/payroll-publish.mjs): the exact bodies, the gates, the 409, uncertain and csrf paths, and the review and withdraw controls that
// stay off because no read supplies an evidence id.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { payrollFollowupLive, PAYROLL_FOLLOWUP_PATH, PAYROLL_FOLLOWUP_PROJECT_PATH, resetPayrollFollowup } from '../mock/payroll-publish.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/9404', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Tunde Bello', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
let scenario: string | undefined;
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
let sessionReads = 0;
const writes = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST' && /\/(payroll-operations|reviews|corrections|aggregate-receipt)$/.test(new URL(r.url).pathname));
const sent = async () => Promise.all(writes().map(async ([r]) => JSON.parse(await r.clone().text()) as Record<string, unknown>));

beforeEach(() => {
  resetScopedWriteLocks();
  resetPayrollFollowup();
  scenario = undefined;
  sessionReads = 0;
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/session') {
      sessionReads += 1;
      return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
    }
    if (!PAYROLL_FOLLOWUP_PATH.test(url.pathname) && !PAYROLL_FOLLOWUP_PROJECT_PATH.test(url.pathname)) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
    const rawBytes = request.method === 'POST' ? Buffer.from(await request.clone().text()) : undefined;
    const reply = payrollFollowupLive({ method: request.method.toLowerCase(), url, scenario, csrfOk: request.headers.get('X-CSRFToken') === 't', persona: 'finance_lead', rawBytes }) as [number | 'drop', unknown];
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

const open = async (id: number, wait: RegExp | string = 'Inputs') => {
  render(
    <ToastProvider>
      <LiveWorkItemView id={String(id)} tab="overview" />
    </ToastProvider>,
  );
  await screen.findAllByText(wait);
};
const button = (name: string | RegExp) => screen.getByRole('button', { name }) as HTMLButtonElement;
const maybe = (name: string | RegExp) => screen.queryByRole('button', { name }) as HTMLButtonElement | null;
const quiet = () => new Promise((r) => setTimeout(r, 30));
const type = (label: string | RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const choose = async (label: string, option: string | RegExp) => {
  fireEvent.click(screen.getByRole('combobox', { name: label }));
  fireEvent.click(await screen.findByRole('option', { name: option }));
};

describe('review and withdraw stay off', () => {
  it('9401 input review: Approve and Return are off with the evidence line and nothing is sent', async () => {
    await open(9401);
    const approve = screen.getAllByRole('button', { name: 'Approve' }) as HTMLButtonElement[];
    expect(approve).toHaveLength(2);
    expect(approve.every((b) => b.disabled)).toBe(true);
    expect((screen.getAllByRole('button', { name: 'Return' }) as HTMLButtonElement[]).every((b) => b.disabled)).toBe(true);
    expect(screen.getAllByText('No review evidence is available yet.').length).toBeGreaterThan(0);
    fireEvent.click(approve[0]);
    await quiet();
    expect(writes()).toHaveLength(0);
  });
  it('9405 published: Withdraw is off with its reason; the totals draw from the report', async () => {
    await open(9405, 'Totals · version 1');
    expect(button('Withdraw totals').disabled).toBe(true);
    expect(screen.getByText('No evidence is available yet to withdraw these totals.')).toBeTruthy();
    expect(screen.getByText('NGN 99,200,000.00')).toBeTruthy();
    expect(maybe('Publish totals')).toBeNull();
  });
});

describe('review and withdraw from the served lists (API 1.27)', () => {
  it('9413: a card per served subject with its own verdicts; held until a proof is chosen and, for Return, a note; one POST; the re-read changes the verdicts', async () => {
    await open(9413);
    const cards = screen.getAllByRole('region', { name: /^Review input/ });
    expect(cards).toHaveLength(2);
    expect(screen.getAllByRole('combobox', { name: 'Proof to cite' })[0].textContent).toMatch(/Choose a proof record/);
    expect((screen.getAllByRole('button', { name: 'Approve' }) as HTMLButtonElement[]).every((b) => b.disabled)).toBe(true);
    fireEvent.click(screen.getAllByRole('combobox', { name: 'Proof to cite' })[0]);
    expect(screen.getAllByRole('option').map((o) => o.textContent)).toEqual(['payroll review · version 1', 'payroll review · version 2']);
    fireEvent.click(screen.getByRole('option', { name: /version 2/ }));
    expect((screen.getAllByRole('button', { name: 'Return' })[0] as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getAllByRole('button', { name: 'Approve' })[0]);
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await sent())[0]).toMatchObject({ kind: 'payroll', subject: 'input', subject_id: 94131, verdict: 'approve', evidence_id: 9802, note: '', expected_revision: 8, case_revision: 41 });
    await screen.findAllByRole('button', { name: 'Revoke approval' });
    await quiet();
    expect(writes()).toHaveLength(1);
  });
  it('9413: Return needs a note, and sends it as typed', async () => {
    await open(9413);
    fireEvent.click(screen.getAllByRole('combobox', { name: 'Proof to cite' })[1]);
    fireEvent.click(screen.getByRole('option', { name: /version 1/ }));
    const ret = screen.getAllByRole('button', { name: 'Return' })[1] as HTMLButtonElement;
    expect(ret.disabled).toBe(true);
    fireEvent.change(screen.getAllByLabelText('Note (needed to return)')[1], { target: { value: 'Fix the totals' } });
    expect(ret.disabled).toBe(false);
    fireEvent.click(ret);
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await sent())[0]).toMatchObject({ subject_id: 94132, verdict: 'return', note: 'Fix the totals', evidence_id: 9801 });
  });
  it('9414: Withdraw is chosen from the served proofs with a reason; one POST, then the page reads Cancelled from the re-read', async () => {
    await open(9414, 'Totals · version 1');
    expect(button('Withdraw totals').disabled).toBe(true);
    fireEvent.click(screen.getByRole('combobox', { name: 'Proof to cite' }));
    fireEvent.click(screen.getByRole('option', { name: /version 2/ }));
    expect(button('Withdraw totals').disabled).toBe(true);
    type('Why they are withdrawn', ' Wrong period ');
    fireEvent.click(button('Withdraw totals'));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await sent())[0]).toEqual({ action: 'withdraw', expected_revision: 8, case_revision: 41, publication_id: 501, evidence_id: 9802, reason: 'Wrong period' });
    await waitFor(() => expect(screen.queryByRole('combobox', { name: 'Proof to cite' })).toBeNull());
    expect(writes()).toHaveLength(1);
  });
});

describe('publish', () => {
  it('9404: Publish totals asks first, then sends exactly the three members once, and the report comes from the re-read', async () => {
    await open(9404);
    expect(screen.queryByText(/Totals · version/)).toBeNull();
    fireEvent.click(button('Publish totals'));
    await quiet();
    expect(writes()).toHaveLength(0);
    fireEvent.click(button('Publish now'));
    await screen.findAllByText('Totals · version 1');
    expect(await sent()).toEqual([{ action: 'publish', expected_revision: 8, case_revision: 41 }]);
    expect(maybe('Publish totals')).toBeNull();
  });
  it('9401: no complete aggregate, so no Publish; 9405 published, so none either', async () => {
    await open(9401);
    expect(maybe('Publish totals')).toBeNull();
    cleanup();
    await open(9405, 'Totals · version 1');
    expect(maybe('Publish totals')).toBeNull();
  });
  it('9406: a refusal shows the server message and no total', async () => {
    await open(9406);
    fireEvent.click(button('Publish totals'));
    fireEvent.click(button('Publish now'));
    await screen.findByText(/A group is too small to publish\./);
    expect(screen.queryByText('NGN 99,200,000.00')).toBeNull();
  });
  it('9407: a 409 re-reads, says so, sends nothing again, and the next press carries the new revisions', async () => {
    await open(9407);
    fireEvent.click(button('Publish totals'));
    fireEvent.click(button('Publish now'));
    await screen.findByText(/^This changed while you were working\. Showing the latest version\./);
    await quiet();
    expect(writes()).toHaveLength(1);
    fireEvent.click(button('Publish now'));
    await screen.findAllByText('Totals · version 1');
    expect((await sent())[1]).toMatchObject({ expected_revision: 9, case_revision: 42 });
  });
  it('a lost answer locks the form and sends nothing by itself', async () => {
    scenario = 'wdrop';
    await open(9404);
    fireEvent.click(button('Publish totals'));
    fireEvent.click(button('Publish now'));
    await screen.findByText(/We couldn’t confirm that this happened/);
    await quiet();
    expect(writes()).toHaveLength(1);
    // the write ran: the re-read shows it published, so nothing is offered to send again
    expect(maybe(/Publish/)).toBeNull();
  });
  it('9412 effect_uncertain: Publish is off with the check-the-page line and nothing is sent', async () => {
    await open(9412);
    expect(button('Publish totals').disabled).toBe(true);
    fireEvent.click(button('Publish totals'));
    expect(maybe('Publish now')).toBeNull();
    expect(screen.getAllByText(/We couldn’t confirm that this ran\. Check the page before trying again\./).length).toBeGreaterThan(0);
    expect(writes()).toHaveLength(0);
  });
  it('a 403 csrf_failed is not no-access: one session refresh, "Press the button again", no second send', async () => {
    scenario = 'w403csrf';
    await open(9404);
    const before = sessionReads;
    fireEvent.click(button('Publish totals'));
    fireEvent.click(button('Publish now'));
    await screen.findByText('Press the button again.');
    await quiet();
    expect(writes()).toHaveLength(1);
    expect(sessionReads).toBe(before + 1);
    expect(screen.queryByText('This record is unavailable.')).toBeNull();
  });
  it('a 403 shows "You can’t do this." with the server message', async () => {
    scenario = 'w403';
    await open(9404);
    fireEvent.click(button('Publish totals'));
    fireEvent.click(button('Publish now'));
    await screen.findByText(/You can’t do this\./);
    expect(screen.getByText(/Only the payroll operator can do this\./)).toBeTruthy();
  });
});

describe('replace, restart, ask HR', () => {
  it('9405: Replace sends the successor body with a null snapshot when "No snapshot" is chosen, two distinct inputs', async () => {
    await open(9405, 'Totals · version 1');
    fireEvent.click(button('Replace these totals'));
    await screen.findByRole('combobox', { name: 'Request' });
    await choose('Request', /PAY-2026-09/);
    await screen.findByText(/Inputs: SeamlessHR · version 1 and Pension provider · version 1/);
    await choose('HR staff snapshot', 'No snapshot');
    expect(button('Replace with a new run').disabled).toBe(true);
    type('Why they are replaced', 'The match changed.');
    await waitFor(() => expect(button('Replace with a new run').disabled).toBe(false));
    fireEvent.click(button('Replace with a new run'));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await sent()).toEqual([{ action: 'successor', expected_revision: 8, case_revision: 41, publication_id: 501, request_id: 72, inputs: { input_ids: [721, 722], hr_snapshot_id: null }, reason: 'The match changed.' }]);
    await screen.findByText(/A new run starts from its inputs\./);
  });
  it('9408: Start a corrected run needs a reason, sends the read’s own values and the recovery tokens; 9409 has none', async () => {
    await open(9408, 'Already delivered');
    expect(button('Start a corrected run').disabled).toBe(true);
    type('Why a new run is needed', 'The inputs were wrong.');
    fireEvent.click(button('Start a corrected run'));
    await waitFor(() => expect(writes()).toHaveLength(1));
    const [body] = await sent();
    expect(body).toMatchObject({ action: 'restart', expected_revision: 8, case_revision: 41, request_id: 71, configuration_id: 5, inputs: { input_ids: [94081, 94082], hr_snapshot_id: 303 }, reason: 'The inputs were wrong.' });
    expect(String(body.instruction_key)).toMatch(/^restart-[A-Za-z0-9][A-Za-z0-9_.:-]{0,91}$/);
    expect(Object.keys(body).sort()).toEqual(['action', 'case_revision', 'configuration_id', 'expected_revision', 'inputs', 'instruction_key', 'reason', 'request_id']);
    cleanup();
    await open(9409, 'Already delivered');
    expect(maybe('Start a corrected run')).toBeNull();
  });
  it('9402: Ask HR to correct sends the finance-payroll/v1 body from the preselected request; 9403 (null unmatched) has no button', async () => {
    await open(9402, 'Match');
    fireEvent.click(button('Ask HR to correct'));
    await screen.findByText(/Inputs: SeamlessHR/);
    await choose('HR staff snapshot', /Snapshot 303/);
    type('What HR should correct', 'Two rows have no match.');
    await waitFor(() => expect(button('Send to HR').disabled).toBe(false));
    fireEvent.click(button('Send to HR'));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await sent()).toEqual([{ expected_revision: 8, case_revision: 41, line: 'finance-payroll/v1', reason: 'Two rows have no match.', source: { request_id: 71, inputs: { input_ids: [711, 712], hr_snapshot_id: 303 } } }]);
    cleanup();
    await open(9403, 'Match');
    expect(maybe('Ask HR to correct')).toBeNull();
  });
});

describe('the recipient’s receipt', () => {
  it('9410: Confirm I received it sends only the publication id; the receipt shows from the re-read', async () => {
    await open(9410, 'Totals · version 1');
    expect(screen.getByText('None')).toBeTruthy();
    fireEvent.click(button('Confirm I received it'));
    await screen.findByText('Recorded');
    expect(await sent()).toEqual([{ publication_id: 501 }]);
    expect(maybe('Confirm I received it')).toBeNull();
  });
  it('9411: already acknowledged, no button; the page shows only the aggregate (no staff row or name)', async () => {
    await open(9411, 'Totals · version 1');
    expect(maybe('Confirm I received it')).toBeNull();
    expect(screen.getByText('Recorded')).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/Ngozi|Emeka|777000/);
  });
});

describe('no access', () => {
  it('a 404 on the work read draws only the unavailable sentence and no write control', async () => {
    scenario = '404';
    render(
      <ToastProvider>
        <LiveWorkItemView id="9404" tab="overview" />
      </ToastProvider>,
    );
    await screen.findAllByText('This record is unavailable.');
    expect(screen.queryByRole('button', { name: /Publish|Replace|Approve|Ask HR/ })).toBeNull();
  });
  it('nothing is written on load', async () => {
    await open(9404);
    expect(writes()).toHaveLength(0);
  });
});
