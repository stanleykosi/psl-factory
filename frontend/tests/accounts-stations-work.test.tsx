// @vitest-environment jsdom
// 14 Dec 2026 (FL3 Management accounts boards 1, 2, 4 to 8): what a person records at the accounts line's stations. Send for review carries
// the choice for every account with no report line; the stations after Line up record exactly what the person typed (an unknown amount is
// sent as null, never 0); the balance sheet shows its difference and never forces it; extra income is not offered; Publish is held until
// the read says it is ready; a rule PSL has not set shows "PSL to confirm". Each press goes to the work's accounts-stations route with the
// versions the read carried.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { accountingCommands, type Readback } from '@/features/accounts-intake/accountingAdapter';
import type { AccountingRead, MappingRead } from '@/features/accounts-intake/model';
import { accountsHeading, monthWord } from '@/features/finance/accounts-stations/AccountsHeader';
import { AccountsStations } from '@/features/finance/accounts-stations/AccountsStations';
import { stationCommands } from '@/features/finance/accounts-stations/commands';
import { minus, naira, stationOf, sumOf, type Back, type StationsRead } from '@/features/finance/accounts-stations/model';
import { StationViewContext } from '@/features/stations/viewing';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const posts = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST').map(([r]) => r);
const sent = async () => JSON.parse(await posts()[0].clone().text());

const WORK = {
  expected_revision: 4, case_revision: 9, state: 'action_needed', next_action: '', finding: '', source_id: 21, mapping_id: 3, allocation_id: null, formula_id: null, report_version_id: null, publication: null,
  tasks: [], calculated_at: null, review_stations: [], delivery_jobs: [], can_reassess: false, can_recheck_reviewers: false, can_reconcile: false, sources: [], setup_missing: [], correction: null,
  predecessor_id: null, successor_id: null, review_evidence: [],
} as unknown as AccountingRead;
const MAPPING = {
  id: 3, source_id: 21, entity: 'PSL Group', period: '2026-11', currency: 'NGN', unit: 'major_currency', status: 'accepted', findings: [], finding_details: [], has_more_rows: false, ledger_posted: false,
  rows: [
    { account: 'Bank charges', amount: '310000', source_line: 4, source_evidence_id: 1, report_line: 'Bank charges', origin: 'mapping' },
    { account: 'Staff loans', amount: '1240000', source_line: 7, source_evidence_id: 1, report_line: null, origin: 'mapping' },
  ],
} as MappingRead;
const STATIONS = (patch: Partial<StationsRead> = {}): StationsRead => ({
  worked: true,
  records: { lineup: null, adjustments: null, notes: null, balance: null, budget: null, breakdown: null, publish: null },
  can: { lineup: true, adjustments: true, notes: true, balance: true, budget: true, breakdown: true, publish: true },
  held: { lineup: [], adjustments: ['Allowed difference'], notes: ['Presentation units, rounding', 'Sign convention for debit liabilities'], balance: ['Statement layout', 'Equity treatment'], budget: ['Budget owner', 'Percentage definitions'], breakdown: ['Duplicate and extra-income rules'], publish: ['Recipients and the accounting basis'] },
  accounting_basis: 'accrual', period: '2026-11', mapped_rows: 2, report_lines: ['Bank charges', 'Other receivables'],
  unmatched: [{ account: 'Staff loans', amount: '1240000' }], notes: [{ name: 'Bank charges', accounts: 1, total: '310000', unknown: 0 }, { name: 'Income', accounts: 2, total: null, unknown: 1 }],
  adjustments: [{ id: 5, selected: true, reference: 'Accrual', kind: 'additive', note: 'Accrual schedule', lines: [{ account: 'Accrued expenses', amount: '2100000' }, { account: 'Expenses', amount: '-2100000' }], balances: true, net: '0' }],
  available_adjustments: [5], balance: null, budget: null, breakdown: null, publish_ready: false, publish_why_not: 'Every review must be approved and the report drafted first.', work_revision: 4,
  ...patch,
});

function page(station: string, stations: StationsRead | null, work: Partial<AccountingRead> = {}) {
  const readback: Back = { work: { ...WORK, ...work } as AccountingRead, caseId: 'c1', mapping: MAPPING, mappingFailed: false, extracts: [], stations };
  const ctx = { workId: 9001, caseId: 'c1', revision: 4, caseRevision: 9, state: 'action_needed' as const };
  render(
    <ToastProvider>
      <StationViewContext.Provider value={station}>
        <AccountsStations readback={readback} ctx={ctx} commands={[...accountingCommands(readback as Readback, ctx), ...stationCommands(stations, 9001)]} reload={async () => null} onAccessLost={() => undefined} />
      </StationViewContext.Provider>
    </ToastProvider>,
  );
}
const button = (name: string | RegExp) => screen.getByRole('button', { name }) as HTMLButtonElement;
const type = (label: string | RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

beforeEach(() => {
  resetScopedWriteLocks();
  setCsrfToken('t');
  fetchStub = vi.fn(async () => json(201, { work_id: 9001, state: 'processing', revision: 5 }));
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('Line up: Send for review', () => {
  it('sends the choice for every account with no report line; the default is left open, never guessed', async () => {
    page('lineup', STATIONS({ worked: false }));
    expect(screen.getByText('YOUR TURN')).toBeTruthy();
    fireEvent.click(button('Send for review'));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(new URL(posts()[0].url).pathname).toBe('/api/v1/work/9001/accounts-stations');
    expect(await sent()).toMatchObject({ action: 'send_for_review', expected_revision: 4, expected_version: 0, choices: [{ account: 'Staff loans', report_line: null }] });
  });

  it('a chosen report line is what is sent', async () => {
    page('lineup', STATIONS({ worked: false }));
    fireEvent.change(screen.getByLabelText('Report line for Staff loans'), { target: { value: 'Other receivables' } });
    fireEvent.click(button('Send for review'));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect((await sent()).choices).toEqual([{ account: 'Staff loans', report_line: 'Other receivables' }]);
  });

  it('once sent the station is read only and says who sent it', () => {
    page('lineup', STATIONS({ records: { ...STATIONS().records, lineup: { version: 1, data: { choices: [{ account: 'Staff loans', report_line: null }] }, by: 'Bisi Ade', at: '2026-12-03T12:10:00Z' } } }));
    expect(screen.queryByRole('button', { name: 'Send for review' })).toBeNull();
    expect(screen.getByText('Sent for review')).toBeTruthy();
  });

  it('a reader who may not prepare the accounts cannot send them', () => {
    page('lineup', STATIONS({ worked: false, can: { ...STATIONS().can, lineup: false } }));
    expect((button('Send for review') as HTMLButtonElement).disabled).toBe(true);
  });
});

describe('Adjustments', () => {
  it('saves the chosen adjustments and a movement whose change is unknown as null', async () => {
    page('adjustments', STATIONS());
    expect(screen.getByText('Allowed difference.', { exact: false })).toBeTruthy();
    expect(screen.getByText('Still balances')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Add a line to the movements' }));
    type('Movement 1', 'Legal fees');
    fireEvent.click(button('Save the adjustments'));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(await sent()).toMatchObject({ action: 'save_adjustments', adjustment_ids: [5], new: [], movements: [{ label: 'Legal fees', change: null, reason: '' }] });
  });

  it('removing an adjustment takes it out of the set that is saved', async () => {
    page('adjustments', STATIONS());
    fireEvent.click(screen.getByRole('button', { name: 'Remove Accrual' }));
    fireEvent.click(button('Save the adjustments'));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect((await sent()).adjustment_ids).toEqual([]);
  });

  it('an adjustment that does not add up is said so', () => {
    page('adjustments', STATIONS({ adjustments: [{ ...STATIONS().adjustments[0], balances: false, net: '640000' }] }));
    expect(screen.getByText(/Does not balance/)).toBeTruthy();
    expect(screen.getByText('1 do not balance')).toBeTruthy();
  });
});

describe('Notes', () => {
  it('shows each note from the mapping, an unknown total as not known, and records no typed figure', async () => {
    page('notes', STATIONS());
    expect(screen.getByText('₦310,000')).toBeTruthy();
    expect(screen.getByText(/1 of 2 accounts have no amount yet/)).toBeTruthy();
    expect(screen.getAllByText('Not known yet').length).toBeGreaterThan(0);
    expect(screen.getByText('Presentation units, rounding.')).toBeTruthy();
    fireEvent.click(button('Save the notes for review'));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(await sent()).toEqual({ action: 'save_notes', expected_revision: 4, expected_version: 0, remark: '' });
  });
});

describe('Balance sheet', () => {
  it('shows the difference as it is and never forces it; an unknown line leaves the totals unknown', async () => {
    page('balance', STATIONS());
    fireEvent.click(screen.getByRole('button', { name: 'Add a line to assets' }));
    type('Assets line 1', 'Cash');
    type('Assets amount 1', '1000');
    fireEvent.click(screen.getByRole('button', { name: 'Add a line to liabilities' }));
    type('Liabilities line 1', 'Payables');
    type('Liabilities amount 1', '400');
    fireEvent.click(screen.getByRole('button', { name: 'Add a line to equity' }));
    type('Equity line 1', 'Equity');
    // an equity line with no amount leaves liabilities plus equity, and so the difference, not known
    expect(screen.getAllByText('A line has no amount yet').length).toBeGreaterThan(0);
    type('Equity amount 1', '100');
    expect(screen.getAllByText('₦500').length).toBeGreaterThan(0);
    expect(screen.getByText(/Not forced, not zero/)).toBeTruthy();
    expect(screen.getByText('Statement layout.')).toBeTruthy();
    type('Equity amount 1', '');
    fireEvent.click(button('Save the draft and flag it'));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(await sent()).toMatchObject({ action: 'save_balance', assets: [{ label: 'Cash', amount: '1000' }], liabilities: [{ label: 'Payables', amount: '400' }], equity: [{ label: 'Equity', amount: null }] });
  });
});

describe('Budget', () => {
  it('is held until the file, a version name and the approval are there, then sends the file text and the approval', async () => {
    page('budget', STATIONS());
    expect(button('Import the budget').disabled).toBe(true);
    expect(screen.getAllByText('PSL to confirm').length).toBeGreaterThan(0);
    type('Budget version', 'Budget-2026-v3');
    type('Approval evidence', 'Email from the Finance Lead, 3 Nov');
    const file = new File(['entity,period\nx,2026-11\n'], 'Budget.csv', { type: 'text/csv' });
    fireEvent.change(document.querySelector('input[type="file"]') as HTMLInputElement, { target: { files: [file] } });
    await waitFor(() => expect(button('Import the budget').disabled).toBe(false));
    fireEvent.click(button('Import the budget'));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(await sent()).toMatchObject({ action: 'save_budget', reference: 'Budget-2026-v3', completeness: 'complete', approval: 'Email from the Finance Lead, 3 Nov' });
  });

  it('shows the comparison with no prior-month figure and a blank where there is no actual', () => {
    page('budget', STATIONS({ budget: { reference: 'Budget-2026-v3', version: 1, rows: [{ line: 'Income', actual: null, budget: '185000000', difference: null }], findings: [], rows_without_unit: 4 } }));
    expect(screen.getAllByText('₦185,000,000').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Not known yet').length).toBeGreaterThan(0);
    expect(screen.getByText(/How a percentage is worked out is not set/)).toBeTruthy();
  });
});

describe('Income breakdown', () => {
  it('sends a move inside income, with no way to add income', async () => {
    page('breakdown', STATIONS());
    expect(screen.queryByText(/Added to income/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Add a line to the clients' }));
    type('Client 1', 'No client yet');
    type('Income 1', '420000');
    fireEvent.click(screen.getByRole('button', { name: 'Add a line to the manual items' }));
    type('Move to client 1', 'Kano Agro');
    type('Move amount 1', '420000');
    type('Why 1', 'From the 12 Nov invoices');
    expect(screen.getByRole('radio', { name: 'Moved inside income' })).toBeTruthy();
    expect(screen.queryByRole('radio', { name: /addition/i })).toBeNull();
    fireEvent.click(button('Save the breakdown'));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(await sent()).toMatchObject({ action: 'save_breakdown', rows: [{ client: null, amount: '420000' }], moves: [{ to: 'Kano Agro', amount: '420000', kind: 'moved', why: 'From the 12 Nov invoices' }], trial_balance_income: null });
  });
});

describe('Publish', () => {
  const ready = { publish_ready: true, publish_why_not: null };
  const reviewed = { state: 'processing', report_version_id: 8, calculated_at: '2026-12-08T10:00:00Z' };

  it('is held with the reason until the read says it is ready', () => {
    page('verify', STATIONS(), reviewed);
    expect(button('Publish the accounts').disabled).toBe(true);
    expect(screen.getByText('Every review must be approved and the report drafted first.')).toBeTruthy();
    expect(screen.getByText('Recipients and the accounting basis.')).toBeTruthy();
  });

  it('records the Finance Lead’s decision with the work’s version', async () => {
    page('verify', STATIONS(ready), reviewed);
    expect(button('Publish the accounts').disabled).toBe(false);
    fireEvent.click(button('Publish the accounts'));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(await sent()).toEqual({ action: 'publish', expected_revision: 4, expected_version: 0 });
  });

  it('after publishing it says who and checks receipts, with one missing and no resend', () => {
    const stations = STATIONS({ ...ready, records: { ...STATIONS().records, publish: { version: 1, data: { published: true }, by: 'Ada Okafor', at: '2026-12-09T09:05:00Z' } } });
    page('verify', stations, { state: 'processing', report_version_id: 8, delivery_jobs: [{ id: 1, status: 'confirmed' }, { id: 2, status: 'confirmed' }, { id: 3, status: 'pending' }] });
    expect(screen.getByText('PUBLISHED · CHECKING RECEIPTS')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Publish the accounts|resend|send again/i })).toBeNull();
    expect(screen.getByText(/Ada Okafor published the accounts/)).toBeTruthy();
  });

  it('a reader who may not publish sees no button', () => {
    page('verify', STATIONS({ ...ready, can: { ...STATIONS().can, publish: false } }), reviewed);
    expect(screen.queryByRole('button', { name: 'Publish the accounts' })).toBeNull();
  });
});

describe('the station rules', () => {
  it('lands on the first station without a record, and on Publish once every station is saved', () => {
    const back = (s: StationsRead | null, work: Partial<AccountingRead> = {}): Back => ({ work: { ...WORK, ...work } as AccountingRead, caseId: 'c', mapping: null, mappingFailed: false, extracts: [], stations: s });
    expect(stationOf(back(STATIONS({ worked: false })))).toBe('lineup');
    expect(stationOf(back(STATIONS()))).toBe('adjustments');
    const rec = <T,>(data: T) => ({ version: 1, data, by: 'B', at: '2026-12-03T12:10:00Z' });
    const done = { ...STATIONS().records, adjustments: rec({ adjustment_ids: [], movements: [] }) };
    expect(stationOf(back(STATIONS({ records: done })))).toBe('notes');
    expect(stationOf(back(STATIONS({ records: { ...done, notes: rec({ notes: [], unmatched: [], remark: '' }), balance: rec({ assets: [], liabilities: [], equity: [] }), budget: rec({ budget: 1, reference: 'x' }), breakdown: rec({ rows: [], moves: [], trial_balance_income: null }) } })))).toBe('verify');
  });

  it('adds exact decimals and never counts an unknown as 0', () => {
    expect(sumOf(['0.1', '0.2'])).toBe('0.3');
    expect(sumOf(['1', null])).toBeNull();
    expect(sumOf([])).toBeNull();
    expect(minus('1000', '400')).toBe('600');
    expect(minus(null, '1')).toBeNull();
    expect(naira('-2200')).toBe('−₦2,200');
    expect(naira(null)).toBe('Not known yet');
  });
});

describe('the page header', () => {
  it('names the month and the entity from the mapping, and keeps the ordinary header until there is one', () => {
    expect(monthWord('2026-11')).toBe('November 2026');
    const head = accountsHeading({ work: WORK, caseId: 'c', mapping: MAPPING, mappingFailed: false, extracts: [] }, true, false);
    expect(head).toMatchObject({ title: 'Management accounts', subtitle: 'PSL Group · November 2026 accounts', current: 'Management accounts · November 2026', crumbs: [{ label: 'Finance' }] });
    expect(accountsHeading({ work: WORK, caseId: 'c', mapping: null, mappingFailed: false, extracts: [] }, true, false)).toBeNull();
  });
});
