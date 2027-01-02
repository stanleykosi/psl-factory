// @vitest-environment jsdom
// 14 Dec 2026 (FL2 Ledger boards): the ledger line's two station pages (Check a transaction, Review the check) on the real read shapes of the
// live-shaped mock (mock/ledger-source-live.mjs, scenarios 8101 to 8106): Chidi's working state, the check with its proof and confirm press
// (two requests: the evidence, then the observation), the review with Approve and Send back (a reason only to send back), the page of the person
// who confirmed it (Approve off, and why) and the read-only station after the work is done.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { ledgerCommands, type Readback } from '@/features/ledger-source/labels';
import { LedgerStations } from '@/features/finance/ledger-stations/LedgerStations';
import { ledgerHeading } from '@/features/finance/ledger-stations/LedgerHeader';
import { confirmHeld, decideHeld, stationOf, working } from '@/features/finance/ledger-stations/model';
import { StationViewContext } from '@/features/stations/viewing';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { ledgerLive, resetLedgerLive } from '../mock/ledger-source-live.mjs';

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const readOf = (id: number) => (ledgerLive({ method: 'get', url: new URL(`http://m.local/api/v1/work/${id}/incumbent-reference`), persona: 'finance_lead' }) as [number, Readback])[1];
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const posts = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST').map(([r]) => ({ path: new URL(r.url).pathname, request: r }));
const bodies = async () => Promise.all(posts().filter((p) => p.request.headers.get('content-type')?.startsWith('application/json')).map(async (p) => ({ path: p.path, body: JSON.parse(await p.request.clone().text()) as Record<string, unknown> })));

beforeEach(() => {
  resetScopedWriteLocks();
  resetLedgerLive();
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    if (request.method === 'POST' && /incumbent-evidence$/.test(new URL(request.url).pathname)) return json(201, { id: 77 });
    return json(201, { id: 5 });
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function page(id: number, station: string, patch: Partial<Readback> = {}) {
  const readback = { ...readOf(id), ...patch } as Readback;
  const ctx = { workId: id, caseId: `00000000-0000-4000-8000-00000000${id}`, revision: readback.expected_revision, caseRevision: readback.case_revision, state: 'action_needed' as const };
  render(
    <ToastProvider>
      <StationViewContext.Provider value={station}>
        <LedgerStations readback={readback} ctx={ctx} commands={ledgerCommands(readback, ctx)} reload={async () => null} onAccessLost={() => undefined} />
      </StationViewContext.Provider>
    </ToastProvider>,
  );
  return readback;
}
const button = (name: string | RegExp) => screen.getByRole('button', { name }) as HTMLButtonElement;
const REVIEW_ROWS: Readback['review_evidence'] = [
  { id: 189, version: 25, kind: 'policy_decision', reference: 'PSL-FIN-REVIEW-2026-12-19', at: '2026-12-19T12:00:00Z' },
  { id: 160, version: 24, kind: 'policy_decision', reference: null, at: '2026-12-18T09:00:00Z' },
];

describe('the ledger line’s Check a transaction station', () => {
  it('fills who supplied the record, the amount and what changed from the read, and says Not recorded where nothing gives them', () => {
    page(8102, 'observe');
    expect(screen.getAllByText(/Temisan Agbeyegbe · /).length).toBeGreaterThan(0);
    expect(screen.getAllByText('Not recorded').length).toBeGreaterThan(0);          // no QuickBooks read of the record: the amount is not 0
    expect(screen.getByText('Nothing: this is the first capture')).toBeTruthy();
    cleanup();
    page(8102, 'observe', { amount: { value: '2350000.00', currency: 'NGN', at: '2026-12-02T11:00:00Z' }, changed: [{ field: 'Transaction date', was: '2026-10-01', now: '2026-10-02' }] });
    expect(screen.getByText('₦2,350,000 · from QuickBooks')).toBeTruthy();
    expect(screen.getByText('Transaction date: was 2026-10-01, now 2026-10-02')).toBeTruthy();
  });


  it('draws the reference, the four answers and a confirm button that is off until the answer and the proof are given', async () => {
    page(8102, 'observe');
    expect(screen.getByText('Chidi’s check · change anything')).toBeTruthy();
    expect(screen.getByText('What you saw in QuickBooks')).toBeTruthy();
    expect(screen.getAllByRole('radio').map((n) => n.textContent)).toEqual(['Found', 'Not found', 'Unknown', 'More than one']);
    expect(screen.getByText(/Who may post in QuickBooks/)).toBeTruthy();
    const confirm = button('Confirm what I saw');
    expect(confirm.disabled).toBe(true);
    expect(screen.getByText('Say what you saw in QuickBooks.')).toBeTruthy();
    fireEvent.click(screen.getByRole('radio', { name: 'Found' }));
    expect(screen.getByText('Attach a PNG or PDF of what you saw.')).toBeTruthy();
    expect(button('Confirm what I saw').disabled).toBe(true);
    expect(posts()).toHaveLength(0);
  });

  it('confirming records the evidence first, then the observation with the proof', async () => {
    const r = page(8102, 'observe');
    fireEvent.click(screen.getByRole('radio', { name: 'Found' }));
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File(['%PDF'], 'proof.pdf', { type: 'application/pdf' })] } });
    await waitFor(() => expect(button('Confirm what I saw').disabled).toBe(false));
    fireEvent.click(button('Confirm what I saw'));
    await waitFor(() => expect(posts()).toHaveLength(2));
    const [evidence] = await bodies();
    expect(evidence.path).toMatch(/incumbent-evidence$/);
    expect(evidence.body).toMatchObject({ kind: 'quickbooks_verification', case_revision: r.case_revision, value: { state: 'found', source_reference: r.source.source_reference } });
    expect(posts()[1].path).toBe('/api/v1/work/8102/incumbent-reference/observations');
  });

  it('when QuickBooks was read there is no upload and no proof is asked for; when it was not, the upload shows with the reason', async () => {
    page(8102, 'observe', { proof_required: false, amount: { value: '2350000.00', currency: 'NGN', at: '2026-12-02T11:00:00Z' } });
    expect(document.querySelector('input[type="file"]')).toBeNull();
    expect(screen.queryByText('Attach a PNG or PDF of what you saw.')).toBeNull();
    fireEvent.click(screen.getByRole('radio', { name: 'Found' }));
    await waitFor(() => expect(button('Confirm what I saw').disabled).toBe(false));
    fireEvent.click(button('Confirm what I saw'));
    await waitFor(() => expect(posts()).toHaveLength(2));
    cleanup();
    page(8102, 'observe', { proof_required: true });
    expect(document.querySelector('input[type="file"]')).not.toBeNull();
    expect(screen.getByText('QuickBooks couldn’t be read, so attach a screenshot or PDF of the record.')).toBeTruthy();
  });

  it('the reviewer sees what backed the check: the QuickBooks read or the proof file', () => {
    page(8103, 'review', { observation_basis: { kind: 'quickbooks_read', read_at: '2026-12-02T11:00:00Z', amount: '2350000.00', currency: 'NGN' } });
    expect(screen.getByText(/^QuickBooks read · .*₦2,350,000 · from QuickBooks$/)).toBeTruthy();
    cleanup();
    page(8103, 'review', { observation_basis: { kind: 'proof_file', read_at: null, amount: null, currency: null }, has_attachment: true });
    expect(screen.getByText('A proof file the person attached')).toBeTruthy();
  });

  it('while Chidi reads a month again it shows the month and what changed, and none of a single transaction', () => {
    const reading = { finding: '', month_reading: MONTH, lineage_id: null, predecessor_id: 11, check_id: null, observation: null, can_observe: false, books_changes: CHANGES, viewer_finance_lead: true };
    const r = page(8102, 'observe', reading);
    expect(screen.getByText(`Chidi is reading the ${MONTH.month} books again`)).toBeTruthy();
    expect(screen.getByText('CHIDI IS WORKING')).toBeTruthy();
    expect(screen.getByRole('region', { name: /What changed since the month approved on/ })).toBeTruthy();
    expect(screen.queryByRole('radio')).toBeNull();
    for (const text of [/Amount/, /What you saw in QuickBooks/, /Found in QuickBooks/, /Chidi can’t see QuickBooks/, /first capture/, /reading the reference/, /Your turn/i]) expect(screen.queryByText(text)).toBeNull();
    expect(screen.queryByRole('button', { name: /Confirm/ })).toBeNull();
    expect(ledgerHeading(r, false, false).badge).toBeTruthy();
    cleanup();
    page(8102, 'review', { ...reading, predecessor_id: null, books_changes: null });
    expect(screen.getByText(`Chidi is reading the ${MONTH.month} books`)).toBeTruthy();
    expect(screen.queryByRole('region', { name: /What changed/ })).toBeNull();
    cleanup();
    page(8102, 'observe', { ...reading, finding: 'Chidi has stopped before reading this.' });
    expect(screen.getByText('Chidi has stopped before reading this.')).toBeTruthy();
    expect(screen.queryByText('CHIDI IS WORKING')).toBeNull();
  });

  it('a month stopped before Chidi read it says it was stopped, at the station and in the heading', () => {
    const reading = { finding: '', month_reading: MONTH, lineage_id: null, predecessor_id: null, check_id: null, observation: null, can_observe: false, viewer_finance_lead: true };
    const r = { ...readOf(8102), ...reading } as Readback;
    const ctx = { workId: 8102, caseId: '00000000-0000-4000-8000-000000008102', revision: r.expected_revision, caseRevision: r.case_revision, state: 'cancelled' as const };
    render(
      <ToastProvider>
        <StationViewContext.Provider value="observe">
          <LedgerStations readback={r} ctx={ctx} commands={ledgerCommands(r, ctx)} reload={async () => null} onAccessLost={() => undefined} />
        </StationViewContext.Provider>
        {ledgerHeading(r, false, false, true).badge}
      </ToastProvider>,
    );
    expect(screen.getByText(`This work was stopped before Chidi read the ${MONTH.month} books`)).toBeTruthy();
    expect(screen.getAllByText('STOPPED').length).toBe(2);
    expect(screen.queryByText('CHIDI IS WORKING')).toBeNull();
    expect(screen.queryByText(/Chidi is reading/)).toBeNull();
    expect(screen.queryByText(/comes here to be checked/)).toBeNull();
  });

  it('while Chidi has not captured the reference it is the working state, with no button', () => {
    page(8101, 'observe', { lineage_id: null });
    expect(screen.getByText('Chidi is reading the reference')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Confirm what I saw' })).toBeNull();
  });

  it('after the check is confirmed the station is read only and says what was seen', () => {
    page(8103, 'observe');
    expect(screen.queryByRole('button', { name: 'Confirm what I saw' })).toBeNull();
    expect((screen.getByRole('radio', { name: 'Found' }) as HTMLButtonElement).getAttribute('aria-checked')).toBe('true');
  });
});

const MONTH = { company: 'PSL · Organisation', period: '2026-11', month: 'November 2026', checked_at: '2026-12-17T17:00:00Z', accounts: 141, entries: 53, through: '2026-11-30', complete: true };

describe('the ledger line’s Check a transaction station when Chidi read the month from QuickBooks', () => {
  it('shows what Chidi read and one button to confirm it, with no lookup form, amount or proof', async () => {
    page(8102, 'observe', { month_reading: MONTH, proof_required: false });
    expect(screen.getByText(/Chidi read November 2026 from QuickBooks on .*141 accounts, 53 entries, through 30 Nov 2026\./)).toBeTruthy();
    expect(screen.getAllByText('PSL · Organisation').length).toBeGreaterThan(0);
    expect(screen.queryByText(/Chidi can’t see QuickBooks/)).toBeNull();
    expect(screen.queryByText('What you saw in QuickBooks')).toBeNull();
    expect(screen.queryByText('Amount')).toBeNull();
    expect(screen.queryByText('Proof')).toBeNull();
    expect(screen.queryAllByRole('radio')).toHaveLength(0);
    expect(document.querySelector('input[type="file"]')).toBeNull();
    expect(screen.getByText(/Who may post in QuickBooks/)).toBeTruthy();
    expect(screen.getByText('Must be someone else')).toBeTruthy();
    expect(screen.getByText('Draft')).toBeTruthy();
    expect(screen.queryByText('Confirmed')).toBeNull();
    fireEvent.click(button('Confirm November’s books'));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0].path).toBe('/api/v1/work/8102/incumbent-reference');
    expect((await bodies())[0].body).toMatchObject({ action: 'confirm_month' });
  });

  it('says so when the month is not complete and keeps the books from being confirmed', () => {
    page(8102, 'observe', { month_reading: { ...MONTH, complete: false }, proof_required: false, source: { ...readOf(8102).source, outcome: 'uncertain' } });
    expect(screen.getAllByText('Not complete').length).toBeGreaterThan(0);
    expect(screen.getByText('Uncertain')).toBeTruthy();
    expect(button('Confirm November’s books').disabled).toBe(true);
    expect(screen.getByText(/isn’t complete, so it can’t be confirmed/)).toBeTruthy();
  });

  it('names the organisation in the page subtitle, never the QuickBooks company id', () => {
    const r = { ...readOf(8102), month_reading: MONTH } as Readback;
    expect(ledgerHeading({ ...r, source: { ...r.source, entity: 'quickbooks-9130349860911786', accounting_period: '2026-11' } }, true, false).subtitle).toBe('PSL · Organisation · November 2026 · Ledger checks and trial balance');
  });

  it('does not call a waiting check confirmed', () => {
    page(8102, 'observe', { month_reading: MONTH, can_observe: false });
    expect(screen.queryByText('Confirmed')).toBeNull();
    expect(screen.getByText('WAITING')).toBeTruthy();
  });

  it('tells the Finance Lead she may review the check herself; everyone else that someone else reviews', () => {
    page(8102, 'observe', { viewer_finance_lead: true });
    expect(screen.getByText('You, or another Finance person')).toBeTruthy();
    expect(screen.queryByText('Must be someone else')).toBeNull();
    cleanup();
    page(8102, 'observe');
    expect(screen.getByText('Must be someone else')).toBeTruthy();
    expect(screen.queryByText('You, or another Finance person')).toBeNull();
  });

  it('shows the confirm button off, with who may confirm, when the viewer cannot confirm; the panel does not say a check was confirmed', () => {
    page(8102, 'observe', { month_reading: MONTH, can_observe: false, check_id: null, observation: null });
    expect(button('Confirm November’s books').disabled).toBe(true);
    expect(screen.getByText('Only the Finance Lead can confirm the books.')).toBeTruthy();
    expect(screen.queryByText(/This check was confirmed/)).toBeNull();
    expect(screen.getByText('Nothing is posted or changed in QuickBooks.')).toBeTruthy();
  });
});

const AGAIN: NonNullable<Readback['check_again']> = {
  month: 'November 2026', approved: true, approved_by: 'Ada Sample', approved_at: '2026-12-17T10:00:00Z', read_at: '2026-12-17T09:00:00Z',
  new_read_at: '2026-12-20T09:00:00Z', count: 6, changed: true, can_start: true, why: null, monthly_url: null,
  heading: 'QuickBooks’ figures for November 2026 changed', words: 'QuickBooks’ figures for November 2026 changed after this was approved.',
};
const account = (n: number): NonNullable<NonNullable<Readback['books_changes']>['accounts']>[number] => ({
  name: `Sample account ${n}`, number: `${n}`, kind: 'Expense', changes: [{ what: 'This month', was: '100.00', now: null, difference: null }], notes: [],
});
const CHANGES: NonNullable<Readback['books_changes']> = {
  approved_read_at: AGAIN.read_at, new_read_at: '2026-12-20T09:00:00Z', approved_by: 'Ada Sample', approved_at: '2026-12-17T10:00:00Z', count: 6,
  accounts: [1, 2, 3, 4, 5, 6].map(account),
  profit: [{ what: 'month', was: '500.00', now: '400.00', difference: '-100.00' }, { what: 'year', was: '900.00', now: null, difference: null }],
};
const changedMonth = { month_reading: MONTH, check_again: AGAIN, books_changes: CHANGES, viewer_finance_lead: true };

describe('a month whose books changed in QuickBooks', () => {
  it('shows both dates, the approver, five changes then all, and one button in place of the old confirm', async () => {
    page(8102, 'observe', changedMonth);
    expect(screen.getByText(/Ada Sample approved this month on 17 Dec 2026.*again on 20 Dec 2026 and 6 accounts are different/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Confirm November’s books' })).toBeNull();
    expect(screen.getByText('Profit for November 2026: was ₦500, now ₦400, ₦100 lower.')).toBeTruthy();
    expect(screen.getByText('Profit for the year to date: was ₦900, now not known.')).toBeTruthy();
    expect(screen.getAllByText('Not known').length).toBeGreaterThan(0);
    expect(screen.queryByText('₦0')).toBeNull();
    expect(screen.queryByText('Sample account 6')).toBeNull();
    fireEvent.click(button('Show all 6 accounts'));
    expect(screen.getByText('Sample account 6')).toBeTruthy();
    fireEvent.click(button('Check the new figures'));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0].path).toMatch(/\/month\/2026-11\/hub\/ledger\/start$/);
    expect(await screen.findByText('Checking the new figures. Chidi is reading them.')).toBeTruthy();
  });

  it('keeps the button off with the reason, and gives someone else the count only', () => {
    const why = 'The Finance Lead checks the new figures.';
    const count = { ...CHANGES, accounts: undefined, profit: undefined };
    page(8102, 'observe', { ...changedMonth, viewer_finance_lead: false, check_again: { ...AGAIN, can_start: false, why }, books_changes: count });
    expect(button('Check the new figures').disabled).toBe(true);
    expect(screen.getByText(why)).toBeTruthy();
    expect(screen.getByText(/The Finance Lead can see which accounts changed/)).toBeTruthy();
    expect(screen.queryByRole('table')).toBeNull();
    expect(screen.queryByText(/Profit for/)).toBeNull();
  });

  it('says why a sent-back or old reading waits, and where to read the books again', () => {
    const again = { ...AGAIN, approved: false, approved_by: null, approved_at: null, count: null, changed: false, can_start: false, new_read_at: null,
      heading: 'November 2026 needs a new reading', words: 'This check was sent back, and there is no newer reading yet.',
      why: 'Read the books again from the monthly reports page.', monthly_url: '/finance/reports?case=1&period=2026-11' };
    const latest_decision = { id: 1, verdict: 'reject' as const, reason: 'Wrong month', reviewer: 'Ada Sample', at: '2026-12-18T10:00:00Z' };
    page(8102, 'observe', { month_reading: MONTH, check_again: again, books_changes: null, latest_decision });
    expect(screen.getByText(/sent back, and there is no newer reading yet\. Ada Sample sent it back: “Wrong month”/)).toBeTruthy();
    expect(button('Check the newest reading').disabled).toBe(true);
    expect(screen.getByText(again.why)).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Open monthly reports' })).toBeTruthy();
    expect(screen.queryByText(/newer reading of November 2026 is ready/)).toBeNull();
    expect(screen.queryByRole('button', { name: /^Confirm/ })).toBeNull();
  });

  it('names the month the list is compared with when the newer reading holds the same figures', () => {
    page(8102, 'observe', { ...changedMonth, check_again: { ...AGAIN, changed: false, heading: 'A newer reading of November 2026 is ready',
      words: 'This check was sent back, and Chidi has a newer reading of the same figures.' } });
    expect(screen.getByRole('region', { name: 'What changed since the month approved on 17 Dec 2026' })).toBeTruthy();
    expect(screen.getByText('From the month approved on 17 Dec 2026')).toBeTruthy();
    expect(screen.queryByText('What changed in QuickBooks')).toBeNull();
  });

  it('station 2 never asks for a second person, and offers no decision', () => {
    page(8103, 'review', changedMonth);
    expect(screen.getByText(/Approved by Ada Sample on 17 Dec 2026\. QuickBooks’ figures changed since/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Approve|Send back|Re-check/ })).toBeNull();
    expect(screen.queryByText(/second Finance person/)).toBeNull();
  });

  it('shows the list on the new check and above the decision', () => {
    page(8102, 'observe', { month_reading: MONTH, books_changes: CHANGES });
    expect(screen.getByRole('heading', { name: 'What changed since the month approved on 17 Dec 2026' })).toBeTruthy();
    cleanup();
    page(8103, 'review', { month_reading: MONTH, books_changes: CHANGES });
    expect(screen.getByRole('heading', { name: 'What changed since the month approved on 17 Dec 2026' })).toBeTruthy();
  });

  it('offers no re-check on an approved month reading', () => {
    page(8106, 'review', { month_reading: MONTH });
    expect(screen.queryByRole('button', { name: 'Re-check' })).toBeNull();
  });
});

describe('the ledger line’s Review the check station', () => {
  it('Approve needs no reason; Send back needs one', async () => {
    const r = page(8103, 'review', { review_evidence: [{ id: 71, version: 1, kind: 'quickbooks_verification', reference: null, at: '2026-11-14T09:00:00Z' }] });
    expect(screen.getByText('What you are reviewing · read only')).toBeTruthy();
    expect(screen.getByText('You didn’t confirm it')).toBeTruthy();
    expect(button('Approve').disabled).toBe(false);
    expect(button('Send back').disabled).toBe(true);
    expect(screen.getByText('Write a reason to send it back.')).toBeTruthy();
    fireEvent.click(button('Approve'));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect((await bodies())[0].body).toMatchObject({ action: 'review', verdict: 'approve', check_id: r.check_id, evidence_id: 71, reason: '' });
  });

  it('with more than one piece of evidence nothing is chosen for the person', async () => {
    page(8103, 'review');
    expect(button('Approve').disabled).toBe(true);
    expect(screen.getByText('Choose the evidence you reviewed against.')).toBeTruthy();
    fireEvent.click(screen.getByRole('radio', { name: /QuickBooks verification/ }));
    expect(button('Approve').disabled).toBe(false);
    fireEvent.change(screen.getByLabelText(/Reason, needed only if you send it back/), { target: { value: 'The amounts differ.' } });
    expect(button('Send back').disabled).toBe(false);
    fireEvent.click(button('Send back'));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect((await bodies())[0].body).toMatchObject({ verdict: 'reject', evidence_id: 71, reason: 'The amounts differ.' });
  });

  it('the person who confirmed it sees the same page with Approve off and why', () => {
    page(8104, 'review');
    expect(screen.getByText(/You confirmed it\. You can’t review your own confirmation\./)).toBeTruthy();
    expect(button('Approve').disabled).toBe(true);
    expect(screen.queryByRole('button', { name: 'Send back' })).toBeNull();
    expect(posts()).toHaveLength(0);
  });

  it('a viewer who cannot review sees Approve off, with who reviews', () => {
    page(8104, 'review', { review_hold_code: null, review_options: [] });
    expect(button('Approve').disabled).toBe(true);
    expect(screen.getByText('A second Finance person reviews; it can’t be the person who confirmed.')).toBeTruthy();
    expect(posts()).toHaveLength(0);
  });

  it('the Finance Lead who confirmed it can approve it herself, with a plain note', async () => {
    const r = page(8103, 'review', { self_review: true, viewer_finance_lead: true, review_evidence: [{ id: 71, version: 1, kind: 'quickbooks_verification', reference: null, at: '2026-11-14T09:00:00Z' }] });
    expect(button('Approve').disabled).toBe(false);
    expect(screen.getByText('YOUR TURN')).toBeTruthy();
    expect(screen.queryByText('NOT YOURS TO REVIEW')).toBeNull();
    expect(screen.getByText('You confirmed it. As Finance Lead you can also approve it.')).toBeTruthy();
    expect(screen.getAllByText(/You confirmed this\. As Finance Lead you can also approve it\./).length).toBeGreaterThan(0);
    expect(screen.queryByText(/can’t review your own confirmation/)).toBeNull();
    fireEvent.click(button('Approve'));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect((await bodies())[0].body).toMatchObject({ action: 'review', verdict: 'approve', check_id: r.check_id, evidence_id: 71 });
  });

  it('someone who is not the Finance Lead and confirmed it keeps Approve off', () => {
    page(8104, 'review', { viewer_finance_lead: false, self_review: false });
    expect(button('Approve').disabled).toBe(true);
    expect(screen.queryByText(/As Finance Lead you can also approve it/)).toBeNull();
  });

  it('a reviewed and verified reference is read only', () => {
    page(8106, 'review');
    expect(screen.getByText('APPROVED')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull();
  });

  // 20 Dec 2026 (P28): on production the read still listed Approve and Send back after the Finance Lead approved, so the page kept asking.
  it('an approved and verified check is finished even if the read still lists decisions', () => {
    const r = readOf(8106);
    page(8106, 'review', { review_options: ['approve', 'reject'], self_review: true, viewer_finance_lead: true, review_evidence: REVIEW_ROWS, suggested_evidence_id: 189 });
    expect(r.verified).not.toBeNull();
    expect(screen.getByText('APPROVED')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Send back' })).toBeNull();
    expect(screen.queryByText('Choose the evidence you reviewed against.')).toBeNull();
    expect(screen.queryAllByRole('radio')).toHaveLength(0);
    expect(screen.queryByText('You didn’t confirm it')).toBeNull();
    expect(screen.getAllByText('This check is finished. The trial balance is next. Nothing is posted.').length).toBeGreaterThan(0);
  });

  // 20 Dec 2026 (P26): 25 rows of "Policy decision · version N" gave no way to tell which decision applies.
  it('picks the owner decision behind the reviewer rule, by its reference and date, and keeps the others one press away', async () => {
    const r = page(8103, 'review', { self_review: true, viewer_finance_lead: true, review_evidence: REVIEW_ROWS, suggested_evidence_id: 189 });
    const picked = screen.getByRole('radio', { name: 'PSL-FIN-REVIEW-2026-12-19 · 19 Dec 2026' }) as HTMLInputElement;
    expect(picked.checked).toBe(true);
    expect(screen.queryByRole('radio', { name: /version 24/ })).toBeNull();
    expect(button('Approve').disabled).toBe(false);
    fireEvent.click(button('Choose another'));
    expect(screen.getByRole('radio', { name: 'Owner decision · version 24' })).toBeTruthy();
    fireEvent.click(button('Approve'));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect((await bodies())[0].body).toMatchObject({ action: 'review', verdict: 'approve', check_id: r.check_id, evidence_id: 189 });
  });

  it('with no rule decision in the list, nothing is picked and each decision still reads by its reference where it has one', () => {
    page(8103, 'review', { review_evidence: REVIEW_ROWS, suggested_evidence_id: null });
    expect(screen.getByText('Choose the evidence you reviewed against.')).toBeTruthy();
    expect(screen.getByRole('radio', { name: 'PSL-FIN-REVIEW-2026-12-19 · 19 Dec 2026' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Choose another' })).toBeNull();
  });
});

describe('the ledger station rules', () => {
  it('knows the station from the stage, the working state and why a press is held', () => {
    expect(stationOf(readOf(8102))).toBe('observe');
    expect(stationOf(readOf(8103))).toBe('review');
    expect(working({ ...readOf(8101), lineage_id: null })).toBe(true);
    expect(confirmHeld(readOf(8102), '', null)).toBe('Say what you saw in QuickBooks.');
    expect(confirmHeld(readOf(8102), 'found', null)).toBe('Attach a PNG or PDF of what you saw.');
    expect(confirmHeld(readOf(8102), 'found', new File(['x'], 'a.png'))).toBeNull();
    const r = readOf(8103);
    expect(decideHeld(r, 'approve', String(r.review_evidence[0].id), '')).toBeNull();
    expect(decideHeld(r, 'reject', String(r.review_evidence[0].id), '  ')).toBe('Write a reason to send it back.');
    expect(decideHeld(r, 'approve', '', '')).toBe('Choose the evidence you reviewed against.');
  });
});
