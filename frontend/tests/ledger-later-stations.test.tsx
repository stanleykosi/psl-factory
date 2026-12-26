// @vitest-environment jsdom
// 14 Dec 2026 (FL2 Trial balance, Business units and Review unit totals boards): the ledger line's three later station pages on the read's
// own shape: the add form, Chidi's read with a difference and what to do about it, accepting, the unit proposals with live totals, and the
// BU reviewer's page. Whatever PSL has not set says "PSL to confirm"; an unknown figure is "Not recorded", never 0.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { LaterStations } from '@/features/finance/ledger-stations/LaterStations';
import { changedSuppliers, differenceWords, laterCommands, laterStation, liveUnits, toKobo, type Read } from '@/features/finance/ledger-stations/laterModel';
import { naira } from '@/features/finance/naira';
import { ledgerHeading, monthWords } from '@/features/finance/ledger-stations/LedgerHeader';
import type { Readback } from '@/features/ledger-source/labels';
import { StationViewContext } from '@/features/stations/viewing';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const sent = async () => Promise.all(fetchStub.mock.calls.filter(([r]) => r.method === 'POST').map(async ([r]) => JSON.parse(await r.clone().text()) as Record<string, unknown>));

const side = (file: string | null, chidi: string, difference: string | null) => ({ file, chidi, difference });
const trial = (patch: Partial<NonNullable<Read['trial']>> = {}): NonNullable<Read['trial']> => ({
  file: { name: 'TB-Nov.csv', format: 'csv', rows: 415, fingerprint: 'abcdef0123456789', by: 'Bisi Ade', at: '2026-12-03T08:40:00Z' },
  source: 'upload', company: 'psl-group', period: '2026-11', basis: null, accepted_rows: 412,
  left_out: [{ row: 1, why: 'Heading · no account number' }, { row: 415, why: 'Total line · no account number' }],
  totals: { debit: side('1284600000.00', '1284600000.00', '0.00'), credit: side('1284600000.00', '1284600000.00', '0.00') },
  suspects: [], decision: null, accepted: null, held: null, ...patch,
});
const units = (patch: Partial<NonNullable<Read['units']>> = {}): NonNullable<Read['units']> => ({
  file: { name: 'tx.csv', format: 'csv', by: 'Bisi Ade', at: '2026-12-03T09:00:00Z' }, source: 'upload', company_level: null, unit_list: ['Studio', 'Product'], shares: null, transactions: 7,
  counts: { direct: 2, shared: 1, none: 3, two: 1 },
  groups: [{ supplier: 'Kola Print Works', rows: [3], amount: '100.00', suggested: 'Studio', others: 1 }, { supplier: 'Marlow Couriers', rows: [5], amount: '50.00', suggested: 'Product', others: 3 }],
  no_unit: [{ row: 6, supplier: 'Eko Supplies', amount: '80.00', why: 'Two units named' }, { row: 7, supplier: 'Ghost Ltd', amount: '20.00', why: 'No unit and nothing to suggest one from' }],
  placed_rows: [], placed: { Product: '294.00', Studio: '410.00' }, shared: '500.00', in_units: '704.00', gap: '100.00', ledger: '1304.00',
  sent: null, returned: null, review: null, review_held: null, ...patch,
});
const read = (patch: Partial<Read> = {}): Read => ({
  work_id: 9, expected_revision: 4, case_revision: 7, viewer: { name: 'Bisi Ade', can_prepare: true, can_review_units: false, finance_lead: false }, ready: true, trial: null, units: null, ...patch,
});

beforeEach(() => {
  resetScopedWriteLocks();
  setCsrfToken('t');
  fetchStub = vi.fn(async () => json(201, { record_id: 5, status: 'verified', revision: 5, lease_until: null }));
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function page(r: Read, station: string) {
  const ctx = { workId: 9, caseId: '00000000-0000-4000-8000-000000000009', revision: r.expected_revision, caseRevision: r.case_revision, state: 'action_needed' as const };
  render(
    <ToastProvider>
      <StationViewContext.Provider value={station}>
        <LaterStations readback={r} ctx={ctx} commands={laterCommands(r, ctx)} reload={async () => null} onAccessLost={() => undefined} />
      </StationViewContext.Provider>
    </ToastProvider>,
  );
}
const button = (name: string | RegExp) => screen.getByRole('button', { name }) as HTMLButtonElement;
const csv = (name: string, text: string | Uint8Array<ArrayBuffer>) => {
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  fireEvent.change(input, { target: { files: [new File([text], name, { type: name.endsWith('.xlsx') ? 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' : 'text/csv' })] } });
};

/** Opens the Period calendar and picks one month of the year it opens on (the sample says 2026-11). */
function chooseMonth(month: string) {
  fireEvent.click(screen.getByRole('button', { name: /Period/ }));
  const cell = document.querySelector<HTMLElement>(`[data-month$="${month.slice(4)}"]`)!;
  fireEvent.click(cell);
  return cell.getAttribute('data-month');
}

describe('Trial balance', () => {
  it('opens only once the reference check is reviewed', () => {
    page(read({ ready: false }), 'trial');
    expect(screen.getAllByText('This opens once the reference check has been reviewed.').length).toBeGreaterThan(0);
  });

  it('the add form holds the button until the file, company and month are given, then sends the original text', async () => {
    page(read(), 'trial');
    expect(button('Add the trial balance').disabled).toBe(true);
    expect(screen.getByText('Choose the trial balance file.')).toBeTruthy();
    csv('tb.csv', 'Account,Debit,Credit\n1000,5,\n');
    await waitFor(() => expect(screen.getByText('Say which company this is.')).toBeTruthy());
    fireEvent.change(screen.getByLabelText('Company'), { target: { value: 'psl-group' } });
    chooseMonth('2026-11');
    await waitFor(() => expect(button('Add the trial balance').disabled).toBe(false));
    fireEvent.click(button('Add the trial balance'));
    await waitFor(() => expect(fetchStub).toHaveBeenCalled());
    expect((await sent())[0]).toMatchObject({ action: 'add_trial_balance', filename: 'tb.csv', csv: 'Account,Debit,Credit\n1000,5,\n', company: 'psl-group', period: expect.stringMatching(/^\d{4}-11$/), case_revision: 7 });
  });

  it('an Excel export is sent as its own bytes (base64), never as text, and the file card says Excel', async () => {
    page(read(), 'trial');
    csv('TB-Nov-2026-QuickBooks.xlsx', new Uint8Array([80, 75, 3, 4, 255]));
    await waitFor(() => expect(screen.getByText('Say which company this is.')).toBeTruthy());
    fireEvent.change(screen.getByLabelText('Company'), { target: { value: 'psl-group' } });
    chooseMonth('2026-11');
    await waitFor(() => expect(button('Add the trial balance').disabled).toBe(false));
    fireEvent.click(button('Add the trial balance'));
    await waitFor(() => expect(fetchStub).toHaveBeenCalled());
    const body = (await sent())[0];
    expect(body).toMatchObject({ action: 'add_trial_balance', filename: 'TB-Nov-2026-QuickBooks.xlsx', xlsx: btoa('PK\u0003\u0004\u00ff') });
    expect(body).not.toHaveProperty('csv');
  });

  it('the file card names the format and the QuickBooks export row is back', () => {
    page(read({ trial: trial({ file: { ...trial().file, name: 'TB-Nov-2026-QuickBooks.xlsx', format: 'xlsx' } }) }), 'trial');
    expect(screen.getAllByText(/TB-Nov-2026-QuickBooks\.xlsx · Excel · 415 rows/).length).toBeGreaterThan(0);
    expect(screen.getByText('Exported from QuickBooks', { selector: 'strong' })).toBeTruthy();
  });

  it('Chidi’s read says what was left out, shows the basis as PSL to confirm, and Accept sends one command', async () => {
    page(read({ trial: trial() }), 'trial');
    expect(screen.getByText('Heading · no account number')).toBeTruthy();
    expect(screen.getByText('Total line · no account number')).toBeTruthy();
    expect(screen.getAllByText('PSL to confirm').length).toBeGreaterThan(0);
    expect(screen.getByText(/Accounts accepted/, { selector: 'strong' })).toBeTruthy();
    fireEvent.click(button('Accept this extract'));
    await waitFor(() => expect(fetchStub).toHaveBeenCalled());
    expect((await sent())[0]).toMatchObject({ action: 'accept' });
  });

  it('a difference is shown with where it came from, never forced: Accept stays off and the person chooses what to do', async () => {
    const t = trial({
      totals: { debit: side('1284600000.00', '1284504000.00', '96000.00'), credit: side('1284600000.00', '1284600000.00', '0.00') },
      suspects: [{ rows: [118, 119], account: '6210', name: 'Bank charges', debit: '96000.00', credit: null }],
      held: 'The totals don’t agree. PSL to confirm who may accept a difference; no limit is set.',
    });
    page(read({ trial: t }), 'trial');
    expect(screen.getByText(/Rows 118 and 119/, { selector: 'strong' })).toBeTruthy();
    expect(button('Accept this extract').disabled).toBe(true);
    expect(screen.getByText(/PSL to confirm who may accept a difference/)).toBeTruthy();
    fireEvent.click(button('Leave out row 119'));
    await waitFor(() => expect(fetchStub).toHaveBeenCalled());
    expect((await sent())[0]).toMatchObject({ action: 'decide', kind: 'leave_out', row: 119 });
  });

  it('a file with no total line shows nothing to compare, not zero', () => {
    const t = trial({ totals: { debit: side(null, '0', null), credit: side(null, '0', null) }, held: 'The file has no total line to check Chidi’s sum against.' });
    page(read({ trial: t }), 'trial');
    expect(screen.getAllByText(/Not recorded/).length).toBeGreaterThan(0);
    expect(button('Accept this extract').disabled).toBe(true);
  });

  // 20 Dec 2026: the station opens with the trial balance Chidi read from QuickBooks; nobody exports a file.
  const fromQuickBooks = (patch: Partial<NonNullable<Read['trial']>> = {}) => trial({
    source: 'quickbooks', basis: 'Accrual', company: 'PSL · Organisation', accepted_rows: 141, left_out: [],
    file: { name: 'QuickBooks trial balance · November 2026', format: 'quickbooks', rows: 141, fingerprint: '9f2c4e0a1b3d5e7f', by: 'Chidi', at: '2026-12-17T17:00:00Z' },
    ...patch,
  });

  it('Chidi’s QuickBooks read opens the station: accrual basis read, no upload asked for, and Accept records it', async () => {
    page(read({ trial: fromQuickBooks() }), 'trial');
    expect(screen.getByText(/Chidi read this month’s trial balance from QuickBooks/)).toBeTruthy();
    expect(screen.getAllByText(/QuickBooks trial balance · November 2026 · 141 accounts/).length).toBeGreaterThan(0);
    expect(screen.getByText('Accrual')).toBeTruthy();
    expect(screen.queryByText('Accounting basis. Not in the file. Not guessed.')).toBeNull();
    expect(screen.getAllByText(/In QuickBooks/).length).toBe(2);
    expect(screen.queryByText('Total line · no account number')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Ask for a new export' })).toBeNull();
    fireEvent.click(button('Accept this extract'));
    await waitFor(() => expect(fetchStub).toHaveBeenCalled());
    expect((await sent())[0]).toMatchObject({ action: 'accept' });
  });

  it('upload stays as the fallback, and the person can go back to Chidi’s read', () => {
    page(read({ trial: fromQuickBooks() }), 'trial');
    fireEvent.click(screen.getByRole('button', { name: 'Upload an export instead' }));
    expect(screen.getByRole('button', { name: 'Back to Chidi’s read' })).toBeTruthy();
    expect(button('Add the trial balance').disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Back to Chidi’s read' }));
    expect(screen.getByText(/Chidi read this month’s trial balance from QuickBooks/)).toBeTruthy();
  });

  it('a QuickBooks read that does not balance holds Accept and points to a new read or an upload', () => {
    const held = 'Debits and credits differ by 50.00. A trial balance must balance. PSL to confirm who may accept a difference; no limit is set.';
    page(read({ trial: fromQuickBooks({ totals: { debit: side('1050.00', '1050.00', '0.00'), credit: side('1000.00', '1000.00', '0.00') }, held }) }), 'trial');
    expect(button('Accept this extract').disabled).toBe(true);
    expect(screen.getByText(/Read the month again from the monthly reports page, or upload an export instead/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Keep both rows' })).toBeNull();
  });

  it('an accepted extract is read only', () => {
    page(read({ trial: trial({ accepted: { by: 'Bisi Ade', at: '2026-12-03T09:00:00Z' } }) }), 'trial');
    expect(screen.getByText('ACCEPTED')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Accept this extract' })).toBeNull();
  });
});

describe('Business units', () => {
  const accepted = trial({ accepted: { by: 'Bisi Ade', at: '2026-12-03T09:00:00Z' } });

  it('opens once the trial balance is accepted, then takes the month’s transactions', async () => {
    page(read({ trial: trial() }), 'units');
    expect(screen.getAllByText('This opens once the trial balance has been accepted.').length).toBeGreaterThan(0);
    cleanup();
    page(read({ trial: accepted }), 'units');
    csv('tx.csv', 'Supplier,Amount\nA,1\n');
    await waitFor(() => expect(button('Add the transactions').disabled).toBe(false));
    fireEvent.click(button('Add the transactions'));
    await waitFor(() => expect(fetchStub).toHaveBeenCalled());
    expect((await sent())[0]).toMatchObject({ action: 'add_transactions', filename: 'tx.csv' });
  });

  it('changing a suggestion moves the totals, tags it, and what is sent is only what was changed', async () => {
    page(read({ trial: accepted, units: units() }), 'units');
    expect(screen.getByText('Not yet: ₦100 has no unit')).toBeTruthy();
    fireEvent.click(within(screen.getByRole('radiogroup', { name: 'Marlow Couriers unit' })).getByRole('radio', { name: 'Studio' }));
    expect(screen.getByText(/Changed · was Product/)).toBeTruthy();
    fireEvent.click(within(screen.getByRole('radiogroup', { name: 'Ghost Ltd row 7 unit' })).getByRole('radio', { name: 'Product' }));
    fireEvent.click(button('Send the proposals for review'));
    await waitFor(() => expect(fetchStub).toHaveBeenCalled());
    const body = (await sent())[0] as { choices: Record<string, string>; row_units: Record<string, string> };
    expect(body).toMatchObject({ action: 'send_units', choices: { 'Marlow Couriers': 'Studio' }, row_units: { '7': 'Product' } });
  });

  it('without a unit list the send is held as PSL to confirm; the gap and the shares are shown, not hidden', () => {
    page(read({ trial: accepted, units: units({ unit_list: null }) }), 'units');
    expect(button('Send the proposals for review').disabled).toBe(true);
    expect(screen.getAllByText(/PSL to confirm the business units/).length).toBeGreaterThan(0);
    expect(screen.getByText('Left without a unit')).toBeTruthy();
  });

  it('once sent it is read only and says who sent it', () => {
    page(read({ trial: accepted, units: units({ sent: { by: 'Bisi Ade', at: '2026-12-03T14:20:00Z', changes: [], choices: {}, row_units: {} } }) }), 'units');
    expect(screen.getByText('SENT FOR REVIEW')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Send the proposals for review' })).toBeNull();
  });

  // 20 Dec 2026: the account maps place the month's costs; nobody uploads a transactions file.
  const fromMaps = (patch: Partial<NonNullable<Read['units']>> = {}) => units({
    file: { name: 'Account maps · 2026-11', format: 'account_maps', by: 'Chidi', at: '2026-12-20T22:08:00Z' }, source: 'account_maps', company_level: 2,
    unit_list: ['SaaS', 'BaaS'], transactions: 4, counts: { direct: 1, shared: 1, none: 2, two: 0 }, groups: [],
    no_unit: [{ row: 3, supplier: 'Travel', amount: '300.00', why: 'Not in the account maps yet' }, { row: 5, supplier: 'Contract staff on delivery', amount: '10.00', why: 'Not in the account maps yet' }],
    placed_rows: [{ supplier: 'Hosting', unit: 'SaaS', amount: '200.00' }, { supplier: 'Office rent', unit: 'Shared', amount: '80.00' }],
    placed: { SaaS: '200.00' }, shared: '80.00', in_units: '200.00', gap: '310.00', ledger: '590.00', ...patch,
  });

  it('the account maps place the month’s costs: no upload, unmapped accounts are left for Finance, and Send records the choice', async () => {
    page(read({ trial: accepted, units: fromMaps() }), 'units');
    expect(screen.getByText(/Chidi placed this month’s 4 accounts of costs where the account maps put them/)).toBeTruthy();
    expect(screen.getByText(/2 accounts the maps keep at the company level are reported below unit profit/)).toBeTruthy();
    expect(screen.queryByText('Transactions file')).toBeNull();
    expect(screen.getAllByText(/Not in the account maps yet/).length).toBeGreaterThan(0);
    expect(screen.getByText('2 accounts · ₦310')).toBeTruthy();
    fireEvent.click(within(screen.getByRole('radiogroup', { name: 'Contract staff on delivery row 5 unit' })).getByRole('radio', { name: 'SaaS' }));
    fireEvent.click(button('Send the proposals for review'));
    await waitFor(() => expect(fetchStub).toHaveBeenCalled());
    expect((await sent())[0]).toMatchObject({ action: 'send_units', choices: {}, row_units: { '5': 'SaaS' } });
  });

  it('lists the accounts the maps placed, by unit then Shared (21 Dec 2026)', () => {
    page(read({ trial: accepted, units: fromMaps() }), 'units');
    expect(screen.getByText('Where each account went')).toBeTruthy();
    expect(screen.getByText('SaaS · ₦200')).toBeTruthy();
    expect(screen.getByText('Shared · ₦80')).toBeTruthy();
    expect(screen.getByText('Hosting')).toBeTruthy();
    expect(screen.getByText('Office rent')).toBeTruthy();
  });

  it('a return shows the reviewer’s reason', () => {
    page(read({ trial: accepted, units: units({ returned: { by: 'Adaeze Nwosu', at: '2026-12-03T15:00:00Z', note: 'Ghost Ltd needs a unit.' } }) }), 'units');
    expect(screen.getByText(/Ghost Ltd needs a unit\./)).toBeTruthy();
  });
});

describe('Review unit totals', () => {
  const accepted = trial({ accepted: { by: 'Bisi Ade', at: '2026-12-03T09:00:00Z' } });
  const proposal = (patch: Partial<NonNullable<Read['units']>> = {}) =>
    units({ no_unit: [], gap: '0.00', in_units: '1304.00', sent: { by: 'Bisi Ade', at: '2026-12-03T14:20:00Z', changes: [{ supplier: 'Marlow Couriers', was: 'Studio', now: 'Product' }], choices: {}, row_units: {} }, ...patch });
  const reviewer = { name: 'Adaeze Nwosu', can_prepare: false, can_review_units: true, finance_lead: false };

  it('shows what changed, and Approve records one command; Send back needs a reason', async () => {
    page(read({ viewer: reviewer, trial: accepted, units: proposal() }), 'unitreview');
    expect(screen.getByText(/Chidi wrote Studio · changed to Product/)).toBeTruthy();
    expect(button('Send back').disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(/Reason, needed only if you send it back/), { target: { value: 'Check Marlow.' } });
    expect(button('Send back').disabled).toBe(false);
    fireEvent.click(button('Approve'));
    await waitFor(() => expect(fetchStub).toHaveBeenCalled());
    expect((await sent())[0]).toMatchObject({ action: 'review_units', verdict: 'approve' });
  });

  it('Approve is held while a transaction has no unit: whether that may be approved is PSL to confirm', () => {
    page(read({ viewer: reviewer, trial: accepted, units: proposal({ gap: '20.00', review_held: 'PSL to confirm whether totals can be approved with transactions still without a unit. Not set.' }) }), 'unitreview');
    expect(button('Approve').disabled).toBe(true);
    expect(screen.getAllByText(/PSL to confirm whether totals can be approved/).length).toBeGreaterThan(0);
  });

  it('the person who sent the proposals sees Approve off and why', () => {
    page(read({ viewer: { name: 'Bisi Ade', can_prepare: true, can_review_units: true, finance_lead: false }, trial: accepted, units: proposal() }), 'unitreview');
    expect(button('Approve').disabled).toBe(true);
    expect(screen.getAllByText(/You sent these proposals/).length).toBeGreaterThan(0);
  });

  it('the Finance Lead who sent the proposals may approve them herself, with a plain note', async () => {
    page(read({ viewer: { name: 'Bisi Ade', can_prepare: true, can_review_units: true, finance_lead: true }, trial: accepted, units: proposal() }), 'unitreview');
    expect(button('Approve').disabled).toBe(false);
    expect(screen.getByText('You sent these proposals. As Finance Lead you can also approve them.')).toBeTruthy();
    expect(screen.queryByText('NOT YOURS TO REVIEW')).toBeNull();
    expect(screen.getByText('You, or another Finance person')).toBeTruthy();
    fireEvent.click(button('Approve'));
    await waitFor(() => expect(fetchStub).toHaveBeenCalled());
    expect((await sent())[0]).toMatchObject({ action: 'review_units', verdict: 'approve' });
  });

  it('opens only once the proposals are sent', () => {
    page(read({ trial: accepted, units: units() }), 'unitreview');
    expect(screen.getAllByText('This opens once the unit proposals have been sent for review.').length).toBeGreaterThan(0);
  });
});

describe('the ledger later-station rules', () => {
  it('amounts are exact and an unknown value is never 0', () => {
    expect(toKobo('1284600000.00')).toBe(128460000000n);
    expect(toKobo(null)).toBeNull();
    expect(toKobo('abc')).toBeNull();
    expect(naira('96000.00')).toBe('₦96,000');
    expect(naira('1.50')).toBe('₦1.50');
    expect(naira(null)).toBe('Not available');
    expect(differenceWords('0.00')).toBe('None');
    expect(differenceWords(null)).toBe('Not recorded');
    expect(differenceWords('-96.00')).toBe('−₦96');
  });

  it('propagates unknown amounts through placements, supplier moves and the unallocated gap', () => {
    const empty = { suppliers: {}, rows: {} };
    expect(liveUnits(units({ gap: null, in_units: null, no_unit: [] }), empty)).toMatchObject({ gap: null, inUnits: null, complete: false });
    expect(liveUnits(units({ gap: '0', no_unit: [] }), empty)).toMatchObject({ gap: 0n, complete: true });
    const u = units();
    u.placed.Product = '';
    expect(liveUnits(u, empty).inUnits).toBeNull();
    const moved = units();
    moved.groups[0].amount = 'N/A';
    expect(liveUnits(moved, { suppliers: { 'Kola Print Works': 'Product' }, rows: {} }).placed).toEqual({ Studio: null, Product: null });
    const outstanding = units();
    outstanding.no_unit[0].amount = 'bad';
    expect(liveUnits(outstanding, { suppliers: {}, rows: { '6': 'Product' } })).toMatchObject({ gap: null, inUnits: null });
  });

  it('live totals follow the person’s choices and keep the gap as it is', () => {
    const u = units();
    const base = liveUnits(u, { suppliers: {}, rows: {} });
    expect(base.inUnits).toBe(70400n);
    expect(base.gap).toBe(10000n);
    const moved = liveUnits(u, { suppliers: { 'Marlow Couriers': 'Studio' }, rows: { '7': 'Product' } });
    expect(moved.placed).toEqual({ Product: 29400n - 5000n + 2000n, Studio: 41000n + 5000n });
    expect(moved.gap).toBe(8000n);
    expect(moved.complete).toBe(false);
    expect(changedSuppliers(u, { suppliers: { 'Marlow Couriers': 'Studio', 'Kola Print Works': 'Studio' }, rows: {} })).toEqual([{ supplier: 'Marlow Couriers', was: 'Product', now: 'Studio' }]);
  });

  it('the station on screen is the picked one, else the first not yet done', () => {
    expect(laterStation('units', read())).toBe('units');
    expect(laterStation(null, read())).toBe('trial');
    expect(laterStation(null, read({ trial: trial({ accepted: { by: 'x', at: '2026-12-03T09:00:00Z' } }) }))).toBe('units');
    expect(laterStation(null, read({ units: units({ sent: { by: 'x', at: '2026-12-03T09:00:00Z', changes: [], choices: {}, row_units: {} } }) }))).toBe('unitreview');
  });
});

describe('the ledger page header', () => {
  it('reads FINANCE / LEDGER · month, the company and what the work covers, and leaves out what no record holds', () => {
    expect(monthWords('2026-11')).toBe('November 2026');
    expect(monthWords(null)).toBeNull();
    const r = { source: { entity: 'PSL Group', accounting_period: '2026-11' } } as Readback;
    const head = ledgerHeading(r, true, false);
    expect(head).toMatchObject({ title: 'Ledger', subtitle: 'PSL Group · November 2026 · Ledger checks and trial balance', current: 'Ledger · November 2026' });
    expect(head.crumbs[0].label).toBe('Finance');
    expect(ledgerHeading(undefined, null, false)).toMatchObject({ subtitle: 'Ledger checks and trial balance', current: 'Ledger', badge: null });
    // the Finance Lead is named only when the read names the assigned person
    expect(ledgerHeading({ ...r, finance_lead: 'Ada Okafor' } as Readback, true, false).subtitle).toBe('PSL Group · November 2026 · Ledger checks and trial balance · Finance Lead Ada Okafor');
    expect(ledgerHeading({ ...r, finance_lead: null } as Readback, true, false).subtitle).not.toContain('Finance Lead');
  });
});
