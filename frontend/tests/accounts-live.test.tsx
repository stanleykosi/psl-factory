// @vitest-environment jsdom
// F-105: management accounts on the live-shaped mock (mock/accounts.mjs): the intake page (list, findings, units, line start, submit)
// and the work page's accounting panel in each state. Safety rules of the writes: one request per press, no automatic retry, a lost
// answer reuses the key and says so, the result from the re-read, a 403 never shows the server's reason, unknown stays unknown.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { AccountsIntakePage } from '@/features/accounts-intake/AccountsIntakeView';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { ACCOUNTS_PATH, accountsLive, accountsStart, isAccountsStart, resetAccountsLive } from '../mock/accounts.mjs';
// @ts-expect-error plain ESM module without type declarations
import { parseMultipart } from '../mock/received-bids.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/projects/x/accounts', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Tunde Bello', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
const CASE = '00000000-0000-4000-8000-000000007450';
const fakeParts = () => ({ fields: { case_revision: '7', head_id: '77', decision_id: '88', source_evidence_id: '302', idempotency_key: 'k', reference: 'x', extracted_at: 'x', completeness: 'complete' }, files: { file: { filename: 'tb-corrected.csv', bytes: 3 } } });
let scenario: string | undefined;
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
let sessionReads = 0;
const isWrite = (r: Request) => r.method === 'POST' && /\/(accounting-intake(\/\d+|\/files)?|accounting|corrected-extract|work)$/.test(new URL(r.url).pathname);
const writes = () => fetchStub.mock.calls.filter(([r]) => isWrite(r));
const bodies = async () => Promise.all(writes().map(async ([r]) => ({ path: new URL(r.url).pathname, body: r.headers.get('content-type')?.startsWith('application/json') ? (JSON.parse(await r.clone().text()) as Record<string, unknown>) : {} })));

beforeEach(() => {
  resetScopedWriteLocks();
  resetAccountsLive();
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
    const multipart = request.headers.get('content-type')?.startsWith('multipart/') === true;
    // jsdom's File cannot be read back through a Request body, so the body of a multipart write is checked in the browser spec
    // (e2e/accounts-intake.spec.ts); here the mock is given the parts the page was asked to send
    const rawBytes = request.method === 'POST' && !multipart ? Buffer.from(await request.clone().arrayBuffer()) : undefined;
    const csrfOk = request.headers.get('X-CSRFToken') === 't';
    let reply: [number | 'drop', unknown];
    if (ACCOUNTS_PATH.test(url.pathname)) {
      reply = accountsLive({ method: request.method.toLowerCase(), url, scenario, csrfOk, persona: 'finance_lead', rawBytes, contentType: request.headers.get('content-type'), parseMultipart: multipart ? fakeParts : parseMultipart });
    } else if (request.method === 'POST' && /\/cases\/[^/]+\/files$/.test(url.pathname)) {
      return json(200, { upload_id: 8801, name: 'tb.csv', size: 3, sha256: 'a'.repeat(64), download_url: '/api/v1/cases/x/files/8801/download' });
    } else if (request.method === 'POST' && url.pathname === '/api/v1/work' && isAccountsStart(rawBytes?.toString('utf8') ?? '')) {
      reply = accountsStart({ raw: rawBytes?.toString('utf8') ?? '', scenario, csrfOk, persona: 'finance_lead' });
    } else return json(404, { code: 'not_found', message: 'This record is unavailable.' });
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

const button = (name: string | RegExp) => screen.getByRole('button', { name }) as HTMLButtonElement;
const type = (label: string | RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const choose = (label: string | RegExp, option: RegExp) => {
  fireEvent.click(screen.getByRole('combobox', { name: label }));
  fireEvent.click(screen.getByRole('option', { name: option }));
};
const quiet = () => new Promise((r) => setTimeout(r, 30));
const openIntake = async (caseId = CASE) => {
  render(
    <ToastProvider>
      <AccountsIntakePage caseId={caseId} />
    </ToastProvider>,
  );
  await screen.findByRole('heading', { name: 'Submissions' });
};
const openWork = async (id: number, wait: RegExp | string) => {
  render(
    <ToastProvider>
      <LiveWorkItemView id={String(id)} tab="overview" />
    </ToastProvider>,
  );
  await screen.findAllByText(wait);
};

const submitForm = () => within(screen.getByRole('form', { name: 'Submit a trial balance' }));
function fillSubmit() {
  const form = submitForm();
  fireEvent.change(form.getByLabelText('Reference'), { target: { value: 'TB October' } });
  fireEvent.change(form.getByLabelText('Entity'), { target: { value: 'PSL Ltd' } });
  fireEvent.change(form.getByLabelText('Period'), { target: { value: '2026-10' } });
  fireEvent.change(form.getByLabelText('Currency'), { target: { value: 'NGN' } });
  fireEvent.change(form.getByLabelText('Accounting basis'), { target: { value: 'IFRS' } });
  fireEvent.click(form.getByRole('button', { name: /Extracted at/ }));
  fireEvent.click(screen.getByRole('button', { name: 'Use now' }));
  fireEvent.click(form.getByRole('radio', { name: 'Partial' }));
  choose('Evidence for the trial balance', /Evidence 301/);
  choose('Source evidence', /Evidence 302/);
}

describe('the intake page', () => {
  it('lists the four submissions newest first, the held one with both findings and their lines, the legacy one as text', async () => {
    await openIntake();
    const cards = screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent);
    expect(cards).toEqual(['Submission 9004', 'Submission 9003', 'Submission 9002', 'Submission 9001']);
    const held = document.getElementById('submission-9001') as HTMLElement;
    expect(within(held).getByText('period_mismatch')).toBeTruthy();
    expect(within(held).getByText('Row period 2026-09 differs from declared 2026-10')).toBeTruthy();
    expect(within(held).getByText('Line 88')).toBeTruthy();
    expect(within(held).getByText('Line 212')).toBeTruthy();
    expect(within(held).getByText('The file wasn’t accepted.')).toBeTruthy();
    expect(within(held).getByText('2 findings. Nothing has started.')).toBeTruthy();
    const legacy = document.getElementById('submission-9004') as HTMLElement;
    expect(within(legacy).getByText('Control total did not match')).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/WHAT'S WRONG|File held until corrected|Period is 2026-09, you declared/i);
    expect(document.body.textContent).not.toMatch(/\b\d+ rows\b/);
  });
  it('says the list is empty for a project with no submissions, with the form', async () => {
    await openIntake('00000000-0000-4000-8000-000000007453');
    expect(screen.getByText('No trial balances submitted yet.')).toBeTruthy();
    expect(screen.getByRole('form', { name: 'Submit a trial balance' })).toBeTruthy();
  });
  it('shows exactly "This record is unavailable." for a project the person cannot see', async () => {
    scenario = '404';
    render(<ToastProvider><AccountsIntakePage caseId={CASE} /></ToastProvider>);
    expect(await screen.findByText('This record is unavailable.')).toBeTruthy();
  });
  it('shows the signed-out state on a 401', async () => {
    scenario = '401';
    render(<ToastProvider><AccountsIntakePage caseId={CASE} /></ToastProvider>);
    expect(await screen.findByText(/signed out/i)).toBeTruthy();
  });
});

describe('recording an uploaded file as evidence (API 1.27)', () => {
  const upload = async () => {
    const input = screen.getByRole('form', { name: 'Submit a trial balance' }).querySelector('input[type=file]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File(['a,b'], 'tb.csv', { type: 'text/csv' })] } });
    await screen.findByText('Record this file as evidence');
  };
  it('says the file is not evidence yet; one press sends one request, and the evidence is chosen only once the re-read lists it', async () => {
    await openIntake();
    await upload();
    expect(screen.getAllByText('This file is not yet recorded as evidence.').length).toBeGreaterThan(0);
    expect(writes().filter((r) => /accounting-intake\/files$/.test(new URL(r[0].url).pathname))).toHaveLength(0);
    fireEvent.click(button('Record this file as evidence'));
    await waitFor(() => expect(screen.queryByText('Record this file as evidence')).toBeNull());
    const sent = (await bodies()).filter((b) => /accounting-intake\/files$/.test(b.path));
    expect(sent).toHaveLength(1);
    expect(sent[0].body).toEqual({ case_revision: 7, upload_id: 8801 });
    expect(screen.getByRole('combobox', { name: 'Evidence for the trial balance' }).textContent).toMatch(/Evidence 9401 · version 1 · financial_input/);
  });
  it('a lost answer says so and locks; nothing is sent again by itself', async () => {
    await openIntake();
    await upload();
    scenario = 'wdrop0';
    fireEvent.click(button('Record this file as evidence'));
    await screen.findByText('We couldn’t confirm that this happened. Check the page before trying again.');
    await quiet();
    expect((await bodies()).filter((b) => /accounting-intake\/files$/.test(b.path))).toHaveLength(1);
  });
});

describe('submitting', () => {
  it('sends control_total null for a blank, the latest case_revision and one key; says Submitted from the re-read', async () => {
    await openIntake();
    fillSubmit();
    fireEvent.click(button('Submit trial balance'));
    await screen.findByText('Submitted.');
    const sent = await bodies();
    expect(sent).toHaveLength(1);
    expect(sent[0].path).toBe('/api/v1/projects/00000000-0000-4000-8000-000000007450/accounting-intake');
    expect(sent[0].body).toMatchObject({ case_revision: 7, evidence_id: 301, reference: 'TB October', context: { entity: 'PSL Ltd', period: '2026-10', currency: 'NGN', completeness: 'partial', control_total: null, source_evidence_id: 302 } });
    expect(typeof sent[0].body.idempotency_key).toBe('string');
    expect(sent[0].body).not.toHaveProperty('correction');
    expect(screen.getByRole('heading', { name: 'Submission 9005' })).toBeTruthy();
  });
  it('holds Submit with its reason until the form is complete, and a file with no evidence says so', async () => {
    await openIntake();
    expect(button('Submit trial balance').disabled).toBe(true);
    expect(screen.getByText('Choose the trial balance file.')).toBeTruthy();
    fireEvent.click(button('Submit trial balance'));
    await quiet();
    expect(writes()).toHaveLength(0);
  });
  it('after a lost answer says so, re-reads, and sends the same key on the next press; the list has one new submission', async () => {
    await openIntake();
    fillSubmit();
    scenario = 'wdrop';
    fireEvent.click(button('Submit trial balance'));
    await screen.findByText('We couldn’t confirm that this happened. Check the page before trying again.');
    await waitFor(() => expect(button('Submit trial balance').disabled).toBe(false));
    scenario = undefined;
    fireEvent.click(button('Submit trial balance'));
    await screen.findByText('Submitted.');
    const sent = await bodies();
    expect(sent).toHaveLength(2);
    expect(sent[1].body.idempotency_key).toBe(sent[0].body.idempotency_key);
    expect(screen.getAllByRole('heading', { level: 3 }).filter((h) => h.textContent === 'Submission 9005')).toHaveLength(1);
    expect(screen.queryByRole('heading', { name: 'Submission 9006' })).toBeNull();
  });
  it('makes a new key for the next submit after a definitive answer', async () => {
    await openIntake();
    fillSubmit();
    fireEvent.click(button('Submit trial balance'));
    await screen.findByText('Submitted.');
    fillSubmit();
    fireEvent.click(button('Submit trial balance'));
    await waitFor(async () => expect(await bodies()).toHaveLength(2));
    const sent = await bodies();
    expect(sent[1].body.idempotency_key).not.toBe(sent[0].body.idempotency_key);
  });
  it('409: says it changed, keeps what was typed and re-reads', async () => {
    await openIntake('00000000-0000-4000-8000-000000007451');
    fillSubmit();
    const reads = fetchStub.mock.calls.filter(([r]) => r.method === 'GET' && /accounting-intake$/.test(new URL(r.url).pathname)).length;
    fireEvent.click(button('Submit trial balance'));
    await screen.findByText('This changed while you were working. Check and submit again.');
    expect((submitForm().getByLabelText('Reference') as HTMLInputElement).value).toBe('TB October');
    expect((submitForm().getByLabelText('Period') as HTMLInputElement).value).toBe('2026-10');
    await waitFor(() => expect(fetchStub.mock.calls.filter(([r]) => r.method === 'GET' && /accounting-intake$/.test(new URL(r.url).pathname)).length).toBeGreaterThan(reads));
  });
  it('422: shows the field message beside period', async () => {
    await openIntake('00000000-0000-4000-8000-000000007452');
    fillSubmit();
    fireEvent.click(button('Submit trial balance'));
    expect(await screen.findAllByText('Period must be YYYY-MM')).not.toHaveLength(0);
    expect(submitForm().getByLabelText('Period').getAttribute('aria-invalid')).toBe('true');
  });
  it('403 csrf_failed: refreshes the session, says to press again, and does not say no access', async () => {
    await openIntake();
    fillSubmit();
    scenario = 'w403csrf';
    const before = sessionReads;
    fireEvent.click(button('Submit trial balance'));
    await screen.findByText('Press submit again.');
    expect(sessionReads).toBeGreaterThan(before);
    expect(document.body.textContent).not.toMatch(/can’t do this|no access/i);
  });
  it('403: says it can not be done and never the server reason', async () => {
    await openIntake();
    fillSubmit();
    scenario = 'w403';
    fireEvent.click(button('Submit trial balance'));
    await screen.findByText('You can’t do this.');
    expect(document.body.textContent).not.toContain('Only the Finance Lead');
  });
});

describe('units and the line start', () => {
  it('shows the unit group with nothing chosen and Confirm held until unit, note and evidence are set; sends the live body', async () => {
    await openIntake();
    const units = screen.getByRole('form', { name: 'Confirm the units of submission 9002' });
    const radios = within(units).getAllByRole('radio') as HTMLInputElement[];
    expect(radios.map((r) => r.checked)).toEqual([false, false, false]);
    expect(within(units).getByText('Whole units')).toBeTruthy();
    expect(within(units).getByText('Check one total against the source before you confirm.')).toBeTruthy();
    expect(within(units).getByText('This is a new submission of the same file; the first one stays held.')).toBeTruthy();
    const confirm = within(units).getByRole('button', { name: 'Confirm units' }) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    fireEvent.click(within(units).getByRole('radio', { name: 'Thousands' }));
    expect(confirm.disabled).toBe(true);
    fireEvent.change(within(units).getByLabelText('Note'), { target: { value: 'Matches the control total' } });
    expect(confirm.disabled).toBe(true);
    fireEvent.click(within(units).getByRole('combobox', { name: /Evidence/ }));
    fireEvent.click(screen.getByRole('option', { name: /Evidence 301/ }));
    expect(confirm.disabled).toBe(false);
    fireEvent.click(confirm);
    await screen.findByText('Units confirmed. This is a new submission.');
    const sent = await bodies();
    expect(sent).toHaveLength(1);
    expect(sent[0].body).toEqual({ action: 'confirm_units', case_revision: 7, unit: 'thousands_currency', evidence_id: 301, note: 'Matches the control total' });
    const first = document.getElementById('submission-9002') as HTMLElement;
    expect(within(first).getByText(/Replaced by a newer submission/)).toBeTruthy();
    expect(within(first).queryByRole('button')).toBeNull();
  });
  it('starts the line from an accepted source with an empty adjustment list and one key, then links to the work', async () => {
    await openIntake();
    const card = document.getElementById('submission-9003') as HTMLElement;
    fireEvent.click(within(card).getByRole('button', { name: 'Start management accounts' }));
    await screen.findByText('Started.');
    const sent = await bodies();
    expect(sent).toHaveLength(1);
    expect(sent[0].body).toMatchObject({ line: 'finance-accounts/v1', case_id: CASE, case_revision: 7, intake: { source_id: 501, adjustment_ids: [] } });
    expect(typeof sent[0].body.idempotency_key).toBe('string');
    expect(sent[0].body).not.toHaveProperty('background');
    expect(within(card).getByRole('link', { name: 'Open the work' }).getAttribute('href')).toBe('/work/7410');
  });
});

describe('the accounting panel', () => {
  it('7401 investigating: the heading, the finding, no review, delivery or publish control, and not posted to the ledger', async () => {
    await openWork(7401, 'Chidi is investigating the accounts.');
    expect(screen.getByText('Investigating October’s accounts')).toBeTruthy();
    expect(await screen.findByText('Not posted to the ledger')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /review|publish|deliver|recheck|reassess/i })).toBeNull();
    expect(screen.queryByText(/Calculated/)).toBeNull();
  });
  it('7401 mapping: three rows, the null amount as Not recorded, Show more rows asks after_row from the last numeric source_line', async () => {
    await openWork(7401, 'Mapped rows');
    expect(await screen.findByText('4100 Service revenue')).toBeTruthy();
    expect(screen.getByText('Not recorded')).toBeTruthy();
    expect(screen.getByText(/Unit: Whole units/)).toBeTruthy();
    fireEvent.click(button('Show more rows'));
    await screen.findByText('6100 Office costs');
    const asked = fetchStub.mock.calls.map(([r]) => new URL(r.url)).filter((u) => /accounting-mappings\/61$/.test(u.pathname));
    expect(asked.map((u) => u.searchParams.get('after_row'))).toEqual([null, '14']);
    expect(screen.queryByRole('button', { name: 'Show more rows' })).toBeNull();
  });
  it('7402 owner needed: the finding, Next and a link to delegation only', async () => {
    await openWork(7402, 'No one can review.');
    expect(screen.getByText('No one holds Finance review rights for this entity.')).toBeTruthy();
    expect(screen.getByText('Next: Give a person Finance review rights.')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Open delegation' }).getAttribute('href')).toBe('/setup/delegation');
    expect(screen.queryByRole('link', { name: 'Open Finance rules' })).toBeNull();
  });
  it('7403 setup needed: each missing setting Not set and the link to the Finance rules', async () => {
    await openWork(7403, 'Calculation is held.');
    expect(screen.getByText('Statement contract')).toBeTruthy();
    expect(screen.getByText('BU metrics for allocation')).toBeTruthy();
    expect(screen.getAllByText('Not set')).toHaveLength(2);
    expect(screen.getByRole('link', { name: 'Open Finance rules' }).getAttribute('href')).toBe('/setup/rules/finance');
  });
  it('7405 offers Recheck reviewers and Reassess, the earlier version link; reassess needs a reason; both send the live bodies', async () => {
    await openWork(7405, 'Chidi is investigating the accounts.');
    expect(screen.getByRole('link', { name: 'Replaces an earlier version' }).getAttribute('href')).toBe('/work/7401');
    const reassess = button('Reassess');
    expect(reassess.disabled).toBe(true);
    fireEvent.click(button('Recheck reviewers'));
    await waitFor(async () => expect(await bodies()).toHaveLength(1));
    expect((await bodies())[0].body).toEqual({ action: 'recheck_reviewers', expected_revision: 3 });
    await screen.findByText(/Done\./);
    type('Why reassess', 'New information');
    await waitFor(() => expect(button('Reassess').disabled).toBe(false));
    fireEvent.click(button('Reassess'));
    await waitFor(async () => expect(await bodies()).toHaveLength(2));
    expect((await bodies())[1].body).toEqual({ action: 'reassess', expected_revision: 4, case_revision: 7, source_id: 501, adjustment_ids: [], reason: 'New information' });
  });
  it('7405 409: says it changed in the page words and no server reason', async () => {
    await openWork(7405, 'Chidi is investigating the accounts.');
    scenario = 'w409';
    fireEvent.click(button('Recheck reviewers'));
    await screen.findByText('This changed while you were working. Check and try again.');
    expect(document.body.textContent).not.toContain('Someone changed this since you opened it.');
  });
  it('7404 returned: the reason in quotes, the declared scope read only, and the upload sends multipart with head and decision and no hand-set content type', async () => {
    await openWork(7404, 'Returned for rework.');
    expect(screen.getByText('“Account 4105 includes October rent twice”')).toBeTruthy();
    for (const v of ['PSL Ltd', '2026-10', 'NGN', 'IFRS']) expect(screen.getAllByText(v).length).toBeGreaterThan(0);
    expect(document.body.textContent).not.toMatch(/Ada Okafor|returned the source on/);
    const form = await screen.findByRole('form', { name: 'Upload a corrected extract' });
    await waitFor(() => expect(within(form).getByRole('combobox', { name: 'Source evidence' })).toBeTruthy());
    const submit = within(form).getByRole('button', { name: 'Upload corrected extract' }) as HTMLButtonElement;
    expect(submit.disabled).toBe(true);
    const input = form.querySelector('input[type=file]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File(['a,b'], 'tb-corrected.csv', { type: 'text/csv' })] } });
    fireEvent.change(within(form).getByLabelText('Reference'), { target: { value: 'TB October v2' } });
    fireEvent.click(within(form).getByRole('button', { name: /Extracted at/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Use now' }));
    fireEvent.click(within(form).getByRole('radio', { name: 'Complete' }));
    fireEvent.click(within(form).getByRole('combobox', { name: 'Source evidence' }));
    fireEvent.click(screen.getByRole('option', { name: /Evidence 302/ }));
    await waitFor(() => expect(submit.disabled).toBe(false));
    fireEvent.click(submit);
    await screen.findByText(/Done\./);
    expect(writes()).toHaveLength(1);
    const request = writes()[0][0];
    expect(new URL(request.url).pathname).toBe('/api/v1/work/7404/accounting/corrected-extract');
    expect(request.headers.get('content-type')).toMatch(/^multipart\/form-data; boundary=/);
  });
  it('7499 reads exactly "This record is unavailable."', async () => {
    render(<ToastProvider><LiveWorkItemView id="7499" tab="overview" /></ToastProvider>);
    expect(await screen.findByText('This record is unavailable.')).toBeTruthy();
  });
});
