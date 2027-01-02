// @vitest-environment jsdom
// The income schedule's held, review, verify and export pages, and the account mapping list. Made-up figures only.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { MappingView } from '@/features/finance/reports/MappingView';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { workLive } from '../mock/work-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/9401', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const ID = 9401;
const CASE = '5b0c2f8e-3c1d-4e55-9a51-1c2d3e4f5a61';
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Bisi Ade', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
const HEADER = { entity: 'PSL Group', period: 'November 2026', finance_lead: 'Ada Okafor', preparer: 'Bisi Ade' };
const tokens = { expected_revision: 5, case_revision: 40 };

type Line = { line: string; panel: string; label: string; stations: [string, string][]; current: string; read: Record<string, unknown> };

const LINES: Record<string, Line> = {
  schedules: {
    line: 'finance-schedules/v1',
    panel: 'schedules-stations',
    label: 'Schedule stations in order',
    stations: [['inventory', 'Inventory'], ['ask', 'Ask the owners'], ['wait', 'Waiting for evidence'], ['review', 'Review'], ['verify', 'Verified'], ['export', 'Export']],
    current: 'inventory',
    read: {
      ...tokens,
      kind: 'inventory',
      holds: [],
      fixes: [],
      accounts: [],
      accounts_total: 0,
      no_postings: [],
      no_postings_total: 0,
      no_postings_words: 'No postings in QuickBooks this month',
      confirm: null,
      correction: null,
      stage: 'preparation',
      investigated: true,
      texts: {},
      header: HEADER,
      workbook: 'The workbook is attached',
      coverage: 'partial',
      schedules: [
        { key: 'Debtors ageing', purpose: 'Ages what clients owe.', feeds: ['Management accounts'], owner_id: null, owner: null, owner_named_in_workbook: false, needs: ['An owner'], restricted: false, request: null, reminded: false, delivery: null, reply: null },
        { key: 'Prepayments', purpose: 'Spreads what was paid ahead.', feeds: [], owner_id: 12, owner: 'Tunde Bello', owner_named_in_workbook: true, needs: [], restricted: false, request: null, reminded: false, delivery: null, reply: null },
      ],
      people: [{ id: 12, name: 'Tunde Bello', role: null }, { id: 13, name: 'Ngozi Eze', role: null }],
      inventory: null,
      requests: null,
      reminder: null,
      monthly_performance: { policy: 'undecided', recorded: null },
      rules: 'not_confirmed',
      review_hold: null,
      reviewers: ['Adaeze Nwosu'],
      can_record: true,
      can_review: false,
      links: 0,
      mine: [],
      replies: 0,
    },
  },
};

// the income line's own five stations, as the tracking read answers them
LINES.income = {
  ...LINES.schedules,
  stations: [['investigate', 'Investigate'], ['prepare', 'Prepare the schedule'], ['review', 'Review the schedule'], ['verify', 'Verify'], ['export', 'Export (optional)']],
};

let current: Line;
let schedule: Record<string, unknown> | null;
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const writes = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST');
const item = () => {
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4101'), scenario: undefined, csrfOk: true, persona: 'finance_lead' }) as [number, Record<string, unknown>];
  return { ...template, id: ID, case_id: CASE, title: 'Finance line', line: current.line, state: 'waiting', status_label: 'Waiting', reference: null, output_url: null, tracking_url: `/api/v1/work/${ID}/tracking`, agent: null, blocker: null, revision: 5, case_revision: 40, actions: [], available_control: [], current_activity: null, tasks: [], panels: [{ key: current.panel, url: `/api/v1/work/${ID}/${current.panel}`, contract_path: `/api/v1/work/{work_id}/${current.panel}` }] };
};
const tracking = () => {
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4102/tracking'), scenario: undefined, csrfOk: true, persona: 'finance_lead' }) as [number, Record<string, unknown>];
  const at = current.stations.findIndex(([key]) => key === current.current);
  const stations = current.stations.map(([key, label], i) => ({ key, label, role: 'Finance', agent: false, status: i < at ? 'done' : i === at ? 'current' : 'todo' }));
  return { ...template, work_id: ID, line: { stations, current_station: current.current, closed: false, next_step: { text: 'Check Chidi’s work, then record it.', for_you: true, target: current.panel, button: 'Go to the page' } } };
};

beforeEach(() => {
  schedule = null;
  resetScopedWriteLocks();
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
    if (url.pathname === `/api/v1/work/${ID}`) return json(200, item());
    if (url.pathname === `/api/v1/work/${ID}/tracking`) return json(200, tracking());
    if (url.pathname === `/api/v1/work/${ID}/${current.panel}`) return json(200, current.read);
    if (url.pathname === `/api/v1/work/${ID}/finance-schedule`) return schedule ? json(200, schedule) : json(403, { code: 'forbidden', message: 'You can’t do this.' });
    if (url.pathname.endsWith('/accounting-mappings/61')) return json(200, { id: 61, period: '2026-11', has_more_rows: false,
      rows: [{ origin: 'import', account: 'travel', account_name: 'Travel', report_line: 'opex', line_label: 'Operating expenses', unit: null, unit_label: 'Shared costs' }] });
    if (url.pathname.endsWith('/schedule-maps/confirmation')) return json(201, { confirmed: true });
    if (url.pathname.endsWith('/schedule-maps/drawing')) {
      // the read that follows offers the new draft with the ordinary confirmation
      current.read.confirm = { ...(current.read.confirm as Record<string, unknown>), label: 'Confirm the account maps for November 2026', redraw: false, said: null };
      return json(201, { drawn: true });
    }
    if (request.method === 'POST') return json(200, {});
    return json(404, { code: 'not_found', message: 'This record is unavailable.' });
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const open = async (which: keyof typeof LINES, wait: RegExp | string, patch: Record<string, unknown> = {}, at?: string) => {
  current = { ...LINES[which], current: at ?? LINES[which].current, read: { ...LINES[which].read, ...patch } };
  render(
    <ToastProvider>
      <LiveWorkItemView id={String(ID)} tab="overview" />
    </ToastProvider>,
  );
  await screen.findAllByText(wait);
  await screen.findAllByLabelText('Receipt');
};
const body = async (i = 0) => JSON.parse(await writes()[i][0].clone().text()) as Record<string, unknown>;

const REF = ['0123456789abcdef0123456789abcdef', 'fedcba9876543210fedcba9876543210'];
const line = (account: string, journal: string | null, day: string | null, amount: string | null, group = 'breakdown') => ({ account, journal, line: '1', day, amount, currency: 'NGN', unit: null, group });
const row = (key: string, of: ReturnType<typeof line>, needs: string[] = []) => ({ key, purpose: `${of.account} · A breakdown row.`, feeds: ['revenue'], owner_id: null, owner: null, owner_named_in_workbook: false, needs, restricted: false, request: null, reminded: false, delivery: null, reply: null, line: of });
const ROWS = [row(REF[0], line('Consulting', '1042', '2026-11-12', '1800.00')), row(REF[1], line('Training', '1066', '2026-11-29', '-250.00'))];
const TOTALS = { count: 2, total: '1550.00', quickbooks_total: '1550.00', label: 'Income in November 2026, from QuickBooks', difference: '0', allowed: '1', result: 'same', total_after: null, currency: 'NGN', unit: null, by_account: false, line_label: 'Revenue' };
const APPROVED = { verdict: 'approve', by: 'Ada Okafor', at: '2027-01-01T20:22:00', note: 'Agreed.' };
const income = (more: Record<string, unknown> = {}) => ({ kind: 'income', stage: 'output_review', inventory: null, workbook: null, schedules: ROWS, income: TOTALS, decision: null, check: { state: 'not_reviewed', at: null }, rules: 'confirmed', drawn_from_books: true, ...more });
const proof = [
  { id: 31, version: 1, kind: 'finance_review', label: 'Finance review note · 28 Dec 10:12', at: '2026-12-28T10:12:00Z' },
  { id: 32, version: 1, kind: 'finance_adjustment', label: 'Adjustment record · 29 Dec 11:00', at: '2026-12-29T11:00:00Z' },
];
const scheduleRead = (review_verdicts: string[], more: Record<string, unknown> = {}) => ({
  ...tokens, schedule_id: 9, kind: 'income', stage: 'output_review', finding: '', fixes: [], correction: null, ledger_posted: false, duplicates: [], returned: null, review_id: null, review_verdicts, can_export: false,
  review_hold_code: null, evidence: proof, exports: [], income: null, inventory: null, result: null, ...more,
});
// the station pages only: the work item's own heading names the line "Schedules"
const heard = () => {
  const page = document.querySelector('.fls')!;
  return [page.textContent ?? '', ...[...page.querySelectorAll('[aria-label]')].map((e) => e.getAttribute('aria-label'))].join(' | ');
};
const choose = (box: string, option: RegExp) => {
  fireEvent.click(screen.getByRole('combobox', { name: new RegExp(box) }));
  fireEvent.click(screen.getByRole('option', { name: option }));
};

describe('the income review', () => {
  it('shows the total against QuickBooks and each line with its journal, never a code or an inventory word', async () => {
    schedule = scheduleRead(['approve', 'return', 'reject']);
    await open('schedules', /What you are reviewing · income schedule/, income(), 'review');
    expect(screen.getByText('Matches QuickBooks')).toBeTruthy();
    expect(screen.getByText('Accounts mapped to Revenue')).toBeTruthy();
    expect(screen.getByText('Journal 1042, line 1 · 12 Nov 2026')).toBeTruthy();
    expect(screen.getByText('Journal 1066, line 1 · 29 Nov 2026 · Reduces income')).toBeTruthy();
    expect(screen.getByText('Approving posts nothing to QuickBooks.')).toBeTruthy();
    expect(heard()).not.toMatch(/schedules\b|A breakdown row|Nothing missing|−₦1,800|[0-9a-f]{32}|PSL to confirm|VERIFIED/);
  });

  it.each([
    ['within', { result: 'within', difference: '0.40' }, /The income lines are ₦0\.40 apart from QuickBooks, within the difference Finance allows\./],
    ['apart', { result: 'apart', difference: '250.00' }, /Does not match QuickBooks/],
    ['unknown', { result: 'unknown', total: null, difference: null }, /Not known yet/],
  ])('says when the totals are %s', async (_, patch, words) => {
    await open('schedules', /What you are reviewing/, income({ income: { ...TOTALS, ...patch } }), 'review');
    expect(screen.getAllByText(words).length).toBeGreaterThan(0);
    expect(screen.queryByText('₦0')).toBeNull();
  });

  it('keeps added lines apart from the match and shows a currency that is not naira', async () => {
    const extra = row('c'.repeat(32), { ...line('Grant', '9', '2026-11-30', '100.00', 'added'), currency: 'USD' });
    await open('schedules', /What you are reviewing/, income({ schedules: [...ROWS, extra], income: { ...TOTALS, currency: 'USD', total_after: '1650.00' } }), 'review');
    expect(screen.getByRole('table', { name: 'Added to the income' }).textContent).toContain('USD 100');
    expect(screen.getByText('Total after these')).toBeTruthy();
    expect(screen.getByText('USD 1,650')).toBeTruthy();
  });

  it('offers one evidence picker, of Finance reviews only, and sends the decision with it', async () => {
    schedule = scheduleRead(['approve', 'return', 'reject']);
    await open('schedules', /What you are reviewing/, income(), 'review');
    expect(screen.getAllByRole('combobox')).toHaveLength(1);
    fireEvent.click(screen.getByRole('combobox', { name: /Evidence/ }));
    expect(screen.queryByRole('option', { name: /Adjustment record/ })).toBeNull();
    fireEvent.click(screen.getByRole('option', { name: /Finance review note/ }));
    fireEvent.change(screen.getByLabelText('Note'), { target: { value: 'Agreed.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await body()).toMatchObject({ verdict: 'approve', evidence_id: 31, note: 'Agreed.', target_id: 9 });
  });

  it('keeps Withdraw behind its link after an approval', async () => {
    schedule = scheduleRead(['revoke'], { stage: 'complete' });
    await open('schedules', /Approved by Ada Okafor/, income({ stage: 'complete', decision: APPROVED, check: { state: 'checking', at: null } }), 'review');
    expect(screen.queryByRole('combobox')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Withdraw approval' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Withdraw this approval' }));
    choose('Evidence', /Finance review note/);
    fireEvent.change(screen.getByLabelText('Note'), { target: { value: 'Wrong month.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Withdraw approval' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await body()).toMatchObject({ verdict: 'revoke', evidence_id: 31, note: 'Wrong month.' });
  });

  it('says a return with its note, and that it is not ready before preparation is done', async () => {
    await open('schedules', /What you are reviewing/, income({ stage: 'returned', decision: { ...APPROVED, verdict: 'return', note: 'One line is doubled.' }, check: { state: 'not_reviewed', at: null } }), 'review');
    expect(screen.getByText(/Returned by Ada Okafor/)).toBeTruthy();
    expect(screen.getByText('“One line is doubled.”')).toBeTruthy();
    expect(screen.getByText('Correct it at Prepare the schedule.')).toBeTruthy();
    cleanup();
    await open('schedules', /What you are reviewing/, income({ stage: 'source_correction', income: null, check: null }), 'review');
    expect(screen.getByText('Not ready for review yet. See Prepare the schedule.')).toBeTruthy();
  });
});

describe('the income schedule at its other stations', () => {
  it.each(['investigate', 'prepare'])('is read only at %s once passed', async (at) => {
    schedule = scheduleRead(['approve']);
    await open('schedules', /The November 2026 income schedule/, income(), at);
    expect(screen.getByText('DONE')).toBeTruthy();
    expect(screen.queryByRole('combobox')).toBeNull();
    expect(screen.queryByRole('textbox')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull();
  });

  it('when held, shows the same figures with a missing amount as not known, never ₦0', async () => {
    const rows = [ROWS[0], row(REF[1], line('Training', '1066', '2026-11-29', null), ['The amount is not known.'])];
    await open('schedules', /The income schedule/, income({ stage: 'source_correction', holds: ['A line has no amount.'], schedules: rows, income: { ...TOTALS, result: 'unknown', total: null, difference: null }, check: null }), 'prepare');
    expect(screen.getAllByText('Not known yet').length).toBeGreaterThan(2);
    expect(screen.getByText('The amount is not known.')).toBeTruthy();
    expect(screen.queryByText('₦0')).toBeNull();
  });

  it('titles a returned row’s correction with its account, not its reference', async () => {
    schedule = scheduleRead([], { stage: 'returned', returned: { review_id: 4, rows: [{ key: REF[0], relationship: 'disaggregation' }] } });
    await open('schedules', /The income schedule/, income({ stage: 'returned', check: null }), 'prepare');
    expect(screen.getByRole('heading', { name: 'Consulting · Journal 1042, line 1 · ₦1,800' })).toBeTruthy();
    expect(heard()).not.toMatch(/[0-9a-f]{32}/);
  });

  const AT = '2027-01-01T20:23:00';
  it.each([
    ['not_reviewed', null, null, /Not checked yet/],
    ['checking', null, APPROVED, /Nothing is needed from you now/],
    ['not_running', null, APPROVED, /The last check is not running/],
    ['changed', AT, APPROVED, /The records behind it changed after that/],
    ['withdrawn', AT, { ...APPROVED, verdict: 'revoke' }, /The earlier check no longer counts/],
  ])('says %s at Verify without calling it verified', async (state, at, decision, words) => {
    schedule = scheduleRead(['revoke'], { stage: 'complete' });
    await open('schedules', /income schedule|checking the result/, income({ stage: 'complete', decision, check: { state, at } }), 'verify');
    expect(screen.getByText(words)).toBeTruthy();
    expect(screen.queryByText('VERIFIED')).toBeNull();
    expect(screen.queryByRole('combobox')).toBeNull();
    expect(screen.queryByRole('textbox')).toBeNull();
  });

  it('is verified once checked, and says when it was approved again afterwards', async () => {
    await open('schedules', /income schedule · verified/, income({ stage: 'complete', decision: APPROVED, check: { state: 'checked', at: AT } }), 'verify');
    expect(screen.getByText('VERIFIED')).toBeTruthy();
    expect(screen.getByText(/Approved by Ada Okafor, .* Checked by the factory/)).toBeTruthy();
    expect(screen.getByText('Posted to QuickBooks')).toBeTruthy();
    cleanup();
    await open('schedules', /income schedule · verified/, income({ stage: 'complete', decision: { ...APPROVED, at: '2027-01-02T08:40:00' }, check: { state: 'checked', at: AT } }), 'verify');
    expect(screen.getByText(/Approved again by Ada Okafor, .* The factory checked this same schedule on/)).toBeTruthy();
  });

  it('draws no decision at Export, and says nothing of a workbook or an inventory', async () => {
    schedule = scheduleRead(['revoke'], { stage: 'complete' });
    await open('schedules', /can be exported after it is verified/, income({ stage: 'complete', decision: APPROVED, check: { state: 'checking', at: null } }), 'export');
    expect(screen.queryByRole('combobox')).toBeNull();
    expect(screen.queryByText('VERIFIED')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /Where it came from/ }));
    expect(await screen.findByText('Drawn from QuickBooks for November 2026.')).toBeTruthy();
    expect(heard()).not.toMatch(/workbook|inventory/i);
  });

  it('does not call the inventory verified before the factory has checked it', async () => {
    await open('schedules', /The schedule inventory/, { stage: 'complete', decision: APPROVED, check: { state: 'checking', at: null } }, 'verify');
    expect(screen.queryByText('VERIFIED')).toBeNull();
    cleanup();
    await open('schedules', /The schedule inventory · verified/, { stage: 'complete', decision: APPROVED, check: { state: 'checked', at: AT } }, 'verify');
    expect(screen.getByText('VERIFIED')).toBeTruthy();
  });
});

describe('what the income pages say, and to whom', () => {
  it('opens a withdrawn schedule at Review, with the decision and the newer records', async () => {
    schedule = scheduleRead(['approve'], { stage: 'withdrawn' });
    const correction = { label: 'Use the newer records', source: { kind: 'income', parent_id: 61, evidence_id: 31, payload: null } };
    // what the server's tracking answers after a withdrawal: Review is the current station (tests/test_income_review_page.py)
    await open('income', /withdrew the approval/, income({ stage: 'withdrawn', decision: { ...APPROVED, verdict: 'revoke' }, correction }), 'review');
    expect(screen.getByRole('button', { name: 'Approve' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Use the newer records' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0][0].url).toMatch(/\/corrections$/);
  });

  it('says the schedule as the source when a person supplied the detail, though it is compared with QuickBooks', async () => {
    const rows = ROWS.map((r) => ({ ...r, line: { ...r.line, journal: null } }));
    await open('schedules', /What you are reviewing/, income({ schedules: rows, drawn_from_books: false }), 'review');
    expect(screen.getByText(/2 · from the schedule/)).toBeTruthy();
    expect(screen.getByText('Ready for review')).toBeTruthy();
    expect(screen.queryByText('Chidi drew it from QuickBooks')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /Where it came from/ }));
    expect(await screen.findByText('The supplied income detail for November 2026.')).toBeTruthy();
  });

  it('still says QuickBooks to a reader who sees no account name or journal', async () => {
    const rows = ROWS.map((r) => ({ ...r, line: { ...r.line, account: 'Account name is for Finance', journal: null, line: null, day: null } }));
    await open('schedules', /What you are reviewing/, income({ schedules: rows }), 'review');
    expect(screen.getByText(/2 · from QuickBooks/)).toBeTruthy();
    expect(screen.getByText('Chidi drew it from QuickBooks')).toBeTruthy();
  });

  it('names a held line, never its reference, and says each reason once', async () => {
    // the server's own hold sentences (apps/workflows/factory_schedules.HOLD_WORDS)
    const repeat = `Row ${REF[0]} may repeat something already in the accounts. Keep it as a separate item, or merge it into the accounts.`;
    const gone = `Row ${'a'.repeat(32)} has no amount yet. It is not counted as zero.`;
    const rows = [row(REF[0], line('Consulting', '1042', '2026-11-12', '1800.00'), [repeat]), ROWS[1]];
    await open('schedules', /The income schedule/, income({ stage: 'source_correction', holds: [repeat, gone], schedules: rows, check: null }), 'prepare');
    expect(screen.getAllByText(/may repeat something already in the accounts/).map((e) => e.textContent)).toEqual(['This line may repeat something already in the accounts. Keep it as a separate item, or merge it into the accounts.']);
    expect(screen.getByText('This line has no amount yet. It is not counted as zero.')).toBeTruthy();
    expect(heard()).not.toMatch(/[0-9a-f]{32}/);
  });

  it('names a whole account the same way in a month with too many lines to list', async () => {
    // over 100 sales lines: each row is one account's total, and its reference is the account and the month
    const keys = ['sales-2026-11', 'qbo-77-2026-11'];
    const held = (key: string) => `Row ${key} may repeat something already in the accounts. Keep it as a separate item, or merge it into the accounts.`;
    const rows = [row(keys[0], line('Consulting', null, null, '1800.00'), [held(keys[0])]), row(keys[1], line('Training', null, null, '200.00'))];
    await open('schedules', /The income schedule/, income({ stage: 'source_correction', holds: [held(keys[0]), `Row ${keys[1]} has no amount yet. It is not counted as zero.`], schedules: rows, check: null }), 'prepare');
    expect(screen.getAllByText(/may repeat something already in the accounts/).map((e) => e.textContent)).toEqual(['This line may repeat something already in the accounts. Keep it as a separate item, or merge it into the accounts.']);
    expect(screen.getByText(/^Training · ₦200 has no amount yet/)).toBeTruthy();
    expect(heard()).not.toMatch(/Row |2026-11/);
  });

  it('draws two ₦0 accounts that read the same to this person as two rows', async () => {
    const said = vi.spyOn(console, 'error');
    const none = { account: 'Account name is for Finance', basis: 'no_postings' };
    await open('schedules', /The income schedule/, income({ stage: 'preparation', income: null, check: null, schedules: [], no_postings: [none, none], no_postings_total: 2 }), 'prepare');
    expect(screen.getAllByText('Account name is for Finance')).toHaveLength(2);
    expect(said.mock.calls.filter((c) => String(c[0]).includes('same key'))).toEqual([]);
  });

  it('does not say accounts are missing from a full list that has them all', async () => {
    const word = (n: number, origin: string) => ({ origin, account: `a${n}`, account_name: `Account ${origin} ${n}`, report_line: 'opex', line_label: 'Operating expenses', unit: null, unit_label: 'Shared costs' });
    const all = [...Array.from({ length: 61 }, (_, i) => word(i, 'import')), ...Array.from({ length: 35 }, (_, i) => word(i, 'missing_source'))];
    fetchStub.mockImplementation(async () => json(200, { id: 61, period: '2026-11', has_more_rows: false, rows: all }));
    const short = { mapping_id: 61, source_version: 3, review_fingerprint: 'c'.repeat(64), total: 61, absent_total: 35,
      rows: Array.from({ length: 60 }, (_, i) => ({ account: `Account import ${i}`, line: 'Operating expenses', unit: 'Shared costs' })),
      absent: Array.from({ length: 30 }, (_, i) => ({ account: `Account missing_source ${i}`, why: 'x' })) };
    render(<MappingView scope={CASE} period="2026-11" mapping={short} onReviewed={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'See the 61 accounts Chidi mapped' }));
    expect(await screen.findByText('Account missing_source 34')).toBeTruthy();
    expect(screen.queryByText(/more accounts are not in this month/)).toBeNull();
  });
});

describe('the account mapping list on the Schedules page', () => {
  const reviewed = { work_revision: 5, case_revision: 40, source_head_id: 9, mapping_id: 61, source_version: 3, review_fingerprint: 'c'.repeat(64) };
  const confirm = { ...reviewed, label: 'Confirm the account maps', can: true, why: null, accounts: [], covers_maps: true, fingerprint: null, said: null };
  const mapped = (rows: Record<string, unknown>[]) => {
    const base = fetchStub.getMockImplementation()!;
    fetchStub.mockImplementation(async (request: Request) => (new URL(request.url).pathname.endsWith('/accounting-mappings/61') ? json(200, { id: 61, period: '2026-11', has_more_rows: false, rows }) : base(request)));
  };
  const at = { stage: 'preparation', income: null, check: null, schedules: [], confirm };
  const words = (account: string, line_label: string | null, unit_label: string, origin = 'import') => ({ origin, account: 'qbo-7', account_name: account, report_line: line_label && 'opex', line_label, unit: null, unit_label });

  it('lists words with the unmapped first, and the accounts this month’s books do not have', async () => {
    mapped([words('Office rent', 'Operating expenses', 'Shared costs'), words('Travel', null, 'Not set'), words('Old account', 'Revenue', 'Company level', 'missing_source')]);
    await open('schedules', /The income schedule/, income(at));
    fireEvent.click(screen.getByText('Review the account mapping'));
    const table = await screen.findByRole('table', { name: 'The mapping Chidi drafted' });
    expect(within(table).getAllByRole('row').slice(1).map((r) => r.textContent)).toEqual(['TravelNot mapped. Finance to confirm.Not set', 'Office rentOperating expensesShared costs']);
    expect(screen.getByRole('table', { name: 'Accounts not in this month’s books' }).textContent).toContain('Old accountPlaced on a report line, but not in this month’s books. It is not counted as zero.');
    expect(heard()).not.toMatch(/qbo-/);
    fireEvent.click(screen.getByRole('button', { name: confirm.label }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await body()).toEqual(reviewed);
  });

  it('asks for a reload, not showing the key, when the server sends no words', async () => {
    mapped([{ origin: 'import', account: 'qbo-7', report_line: 'opex', unit: null }]);
    await open('schedules', /The income schedule/, income(at));
    fireEvent.click(screen.getByText('Review the account mapping'));
    expect(await screen.findByText('Reload to see the account names.')).toBeTruthy();
    expect(heard()).not.toMatch(/qbo-/);
    expect((screen.getByRole('button', { name: confirm.label }) as HTMLButtonElement).disabled).toBe(true);
  });
});
