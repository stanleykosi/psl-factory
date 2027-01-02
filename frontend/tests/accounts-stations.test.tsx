// @vitest-environment jsdom
// 14 Dec 2026 (FL3 Management accounts boards): the accounts line's three station pages (Line up, Review, Publish) on the accounting read's
// shapes: Chidi's working state with only the steps the read carries, the mapping with an account that has no report line shown "Not matched"
// (never 0), the Finance reviewer's take and decision (Approve, Send back with a note), and the publication read only, with receipts.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { AccountsStations } from '@/features/finance/accounts-stations/AccountsStations';
import { firstTask, lining, matchOf, partsOf, stationOf } from '@/features/finance/accounts-stations/model';
import type { Readback } from '@/features/accounts-intake/accountingAdapter';
import type { AccountingRead, MappingRead } from '@/features/accounts-intake/model';
import { accountingCommands } from '@/features/accounts-intake/accountingAdapter';
import { StationViewContext } from '@/features/stations/viewing';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const posts = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST').map(([r]) => r);

const work = (patch: Partial<AccountingRead> = {}): AccountingRead => ({
  expected_revision: 4, case_revision: 9, state: 'processing', next_action: 'Chidi is investigating.', finding: '', source_id: null, mapping_id: null, allocation_id: null, formula_id: null,
  report_version_id: null, publication: null, tasks: [], calculated_at: null, review_stations: [], delivery_jobs: [], can_reassess: false, can_recheck_reviewers: false, can_reconcile: false,
  sources: [], setup_missing: [], correction: null, predecessor_id: null, successor_id: null, review_evidence: [], ...patch,
}) as AccountingRead;
const MAPPING = {
  id: 3, source_id: 21, entity: 'PSL Group', period: '2026-11', currency: 'NGN', unit: 'major_currency', status: 'accepted', findings: [], finding_details: [], has_more_rows: false, ledger_posted: false,
  rows: [
    { account: 'Bank charges', amount: '310000', source_line: 4, source_evidence_id: 1, report_line: 'Bank charges', unit: null, origin: 'mapping', account_name: 'Account', line_label: null, unit_label: 'Not set' },
    { account: 'Staff loans', amount: null, source_line: 7, source_evidence_id: 1, report_line: null, unit: null, origin: 'mapping', account_name: 'Account', line_label: null, unit_label: 'Not set' },
  ],
} as MappingRead;
const TASK = { id: 40, revision: 2, label: 'Review the source', can_claim: false, can_decide: true, verdicts: ['approve', 'return', 'reject'] as ('approve' | 'return' | 'reject')[] };
const SUBJECT = (status: string) => ({ id: 1, status, review_id: null, evidence_id: null, reviewed_at: null });

function page(station: string, patch: Partial<AccountingRead> = {}, mapping: MappingRead | null = null) {
  const readback: Readback = { work: work(patch), caseId: 'c1', mapping, mappingFailed: false, extracts: [] };
  const ctx = { workId: 9001, caseId: 'c1', revision: 4, caseRevision: 9, state: 'processing' as const };
  render(
    <ToastProvider>
      <StationViewContext.Provider value={station}>
        <AccountsStations readback={readback} ctx={ctx} commands={accountingCommands(readback, ctx)} reload={async () => null} onAccessLost={() => undefined} />
      </StationViewContext.Provider>
    </ToastProvider>,
  );
  return readback;
}
// the receipt's own buttons: the Reference link is a button too
const actions = () => within(screen.getByLabelText('Receipt')).queryAllByRole('button').filter((b) => b.textContent !== 'Approved mapping');
const button = (name: string | RegExp) => screen.getByRole('button', { name }) as HTMLButtonElement;

beforeEach(() => {
  resetScopedWriteLocks();
  setCsrfToken('t');
  fetchStub = vi.fn(async () => json(200, {}));
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('the accounts line’s Line up station', () => {
  it('while Chidi works it shows only the steps the read carries and says what is not known yet', () => {
    page('lineup', { source_id: 21 });
    expect(screen.getByText('Chidi is lining up the accounts')).toBeTruthy();
    expect(screen.getByText('Picking the trial balance')).toBeTruthy();
    expect(screen.getAllByText('Not known yet').length).toBeGreaterThan(0);
    expect(actions()).toHaveLength(0);
  });

  it('with a mapping, an account with no report line is “Not matched” and an unknown amount is never 0', () => {
    page('lineup', { mapping_id: 3, source_id: 21, state: 'action_needed' }, MAPPING);
    expect(screen.getByText('Chidi’s mapping · read only')).toBeTruthy();
    expect(screen.getByText(/Not matched/, { selector: '.st-text' })).toBeTruthy();
    expect(screen.getByText('Not recorded', { exact: false })).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/Staff loans[^·]*0\b/);
    expect(screen.queryByRole('button', { name: /^(Approve|Send for review)$/ })).toBeNull();
  });
});

describe('the accounts line’s Review station', () => {
  const reviewing = { state: 'action_needed', mapping_id: 3, tasks: [TASK], review_stations: [{ label: 'Source', subjects: [SUBJECT('open')] }], review_evidence: [{ id: 71, version: 1, kind: 'finance_review' }] };

  it('Approve needs no note; Send back needs one; the decision goes to the task', async () => {
    page('review', reviewing, MAPPING);
    expect(screen.getByText('What you are reviewing · source, mapping, adjustments')).toBeTruthy();
    expect(button('Approve').disabled).toBe(false);
    expect(button('Send back').disabled).toBe(true);
    expect(button('Reject').disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(/Reason, needed only if you send it back/), { target: { value: 'Explain the legal fees.' } });
    expect(button('Send back').disabled).toBe(false);
    fireEvent.click(button('Send back'));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(new URL(posts()[0].url).pathname).toBe('/api/v1/tasks/40/decision');
    expect(JSON.parse(await posts()[0].clone().text())).toMatchObject({ verdict: 'return', evidence_id: 71, note: 'Explain the legal fees.' });
  });

  it('a reader who cannot decide sees the parts and no button', () => {
    page('review', { ...reviewing, tasks: [{ ...TASK, can_decide: false }] }, MAPPING);
    expect(screen.getByText('WAITING FOR THE REVIEWER')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /^(Approve|Send back)$/ })).toBeNull();
  });
});

describe('the accounts line’s Publish station', () => {
  it('reads the publication and the receipts and never claims a posting', () => {
    page('verify', {
      state: 'verified', mapping_id: 3, report_version_id: 8, calculated_at: '2026-12-08T10:00:00Z',
      publication: { id: 1, run_id: 2, version_id: 8, receipt_ids: [1, 2, 3], ledger_posted: false, published_at: '2026-12-09T09:05:00Z', verified_at: '2026-12-09T12:10:00Z' },
      delivery_jobs: [{ id: 1, status: 'confirmed' }, { id: 2, status: 'confirmed' }, { id: 3, status: 'confirmed' }],
    });
    expect(screen.getByText('PUBLISHED · RECEIPTS CHECKED')).toBeTruthy();
    expect(screen.getByText('Never. This report is not posted.')).toBeTruthy();
    expect(screen.getAllByText('Confirmed')).toHaveLength(3);
    expect(actions()).toHaveLength(0);
  });

  it('an unknown delivery says so and asks for the check, with no resend', () => {
    page('verify', { state: 'effect_uncertain', delivery_jobs: [{ id: 1, status: 'unknown' }], can_reconcile: true });
    expect(screen.getByText(/We don’t know if the accounts reached everyone/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /resend|send again/i })).toBeNull();
  });
});

describe('the accounts station rules', () => {
  it('picks the station from the read and counts matches from the rows read', () => {
    expect(stationOf({ work: work(), caseId: 'c', mapping: null, mappingFailed: false, extracts: [] })).toBe('lineup');
    expect(lining({ work: work(), caseId: 'c', mapping: null, mappingFailed: false, extracts: [] })).toBe(true);
    const m = matchOf(MAPPING.rows);
    expect([m.total, m.matched, m.unmatched.length]).toEqual([2, 1, 1]);
    const r = { work: work({ tasks: [{ ...TASK, can_decide: false }, TASK], review_stations: [{ label: 'Source', subjects: [SUBJECT('approved'), SUBJECT('open')] }] }), caseId: 'c', mapping: null, mappingFailed: false, extracts: [] } as Readback;
    expect(firstTask(r)?.id).toBe(40);
    expect(partsOf(r)).toEqual({ total: 2, approved: 1 });
  });
});
