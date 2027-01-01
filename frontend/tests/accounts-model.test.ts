// F-105: the pure parts of management accounts: the findings renderer, the bodies of the writes, the unknowns, the paging rule and
// what the adapter describes (and does not send).
import { describe, expect, it } from 'vitest';

import { ApiError } from '@/api/errors';
import { accountingCommands, accountingSections, type Readback } from '@/features/accounts-intake/accountingAdapter';
import {
  amountWord,
  correctedHeld,
  correctedInputs,
  emptyCorrected,
  emptySubmit,
  findingRows,
  findingsLine,
  isHeld,
  isoFromLocal,
  ledgerWord,
  nextAfterRow,
  failureOf,
  startBody,
  statusWord,
  submitBody,
  submitHeld,
  unitOptions,
  unitsBody,
  unitsHeld,
  unitWord,
  type AccountingRead,
  type Submission,
} from '@/features/accounts-intake/model';
import { toFormData } from '@/features/workspace/useWorkCommand';

const sub = (patch: Partial<Submission> = {}): Submission => ({ id: 1, case_revision: 7, status: 'held', findings: [], finding_details: [], batch_id: null, source_id: null, work_id: null, can_confirm_units: false, successor_id: null, ...patch });
const work = (patch: Partial<AccountingRead> = {}): AccountingRead => ({
  expected_revision: 3,
  case_revision: 7,
  state: 'processing',
  next_action: 'Wait',
  finding: 'Looking',
  source_id: null,
  mapping_id: null,
  allocation_id: null,
  formula_id: null,
  report_version_id: null,
  publication: null,
  tasks: [],
  calculated_at: null,
  review_stations: [],
  delivery_jobs: [],
  can_reassess: false,
  can_recheck_reviewers: false,
  can_reconcile: false,
  sources: [],
  setup_missing: [],
  correction: null,
  predecessor_id: null,
  successor_id: null,
  review_evidence: [],
  ...patch,
});
const readback = (patch: Partial<AccountingRead> = {}): Readback => ({ work: work(patch), caseId: 'c1', mapping: null, mappingFailed: false, extracts: [] });

describe('findings', () => {
  it('draws one row per finding_details item with its code, message and where', () => {
    const rows = findingRows(sub({ finding_details: [{ code: 'period_mismatch', message: 'Row period differs', field: null, line: 88 }, { code: 'currency_mismatch', message: 'Currency USD', field: 'currency', line: 212 }, { code: 'x', message: 'Plain', field: 'entity', line: null }, { code: 'y', message: 'Nowhere', field: null, line: null }] }));
    expect(rows.map((r) => [r.code, r.message, r.where])).toEqual([
      ['period_mismatch', 'Row period differs', 'Line 88'],
      ['currency_mismatch', 'Currency USD', 'Line 212'],
      ['x', 'Plain', 'Field entity'],
      ['y', 'Nowhere', null],
    ]);
  });
  it('shows each findings string as text when finding_details is empty, and drops nothing', () => {
    const rows = findingRows(sub({ findings: ['Control total did not match', 'Another'], finding_details: [] }));
    expect(rows.map((r) => [r.code, r.message, r.where])).toEqual([[null, 'Control total did not match', null], [null, 'Another', null]]);
  });
  it('keeps a code it does not know, with its raw message', () => {
    expect(findingRows(sub({ finding_details: [{ code: 'never_seen_before', message: 'Odd thing', field: null, line: null }] }))[0]).toMatchObject({ code: 'never_seen_before', message: 'Odd thing' });
  });
  it('counts only the list length and says nothing has started', () => {
    expect(findingsLine(2)).toBe('2 findings. Nothing has started.');
    expect(findingsLine(1)).toBe('1 finding. Nothing has started.');
  });
  it('is held when it has findings and no source; never from the status text', () => {
    expect(isHeld(sub({ findings: ['x'], status: 'accepted' }))).toBe(true);
    expect(isHeld(sub({ findings: ['x'], source_id: 5 }))).toBe(false);
    expect(isHeld(sub({ status: 'held' }))).toBe(false);
  });
  it('shows the status as sent with a capital', () => {
    expect(statusWord('held')).toBe('Held');
    expect(statusWord('needs review')).toBe('Needs review');
    expect(statusWord('')).toBe('Unknown');
  });
});

describe('submit', () => {
  const good = { ...emptySubmit(), reference: 'TB Oct', entity: 'PSL Ltd', period: '2026-10', currency: 'NGN', basis: 'IFRS', extractedAt: '2026-11-17T14:30', completeness: 'partial' as const, evidenceId: '301', sourceEvidenceId: '302' };
  const extracts = [{ id: 301, version: 1, kind: 'trial_balance' }];
  it('sends control_total null for a blank, never "0", and one key', () => {
    const body = submitBody({ ...good, controlTotal: '   ' }, 7, 'key-1');
    expect(body?.context.control_total).toBeNull();
    expect(JSON.stringify(body)).toContain('"control_total":null');
    expect(body).toMatchObject({ case_revision: 7, idempotency_key: 'key-1', evidence_id: 301, context: { source_evidence_id: 302, completeness: 'partial', extracted_at: '2026-11-17T13:30:00.000Z' } });
    expect(body).not.toHaveProperty('correction');
    expect(submitBody({ ...good, controlTotal: '1250.50' }, 7, 'k')?.context.control_total).toBe('1250.50');
  });
  it('is held until every part is given, and says an upload with no evidence is not evidence yet', () => {
    expect(submitHeld(good, false, extracts)).toBeNull();
    expect(submitHeld({ ...good, evidenceId: '' }, true, extracts)).toBe('This file is not yet recorded as evidence.');
    expect(submitHeld({ ...good, completeness: '' }, false, extracts)).toMatch(/complete/);
    expect(submitHeld({ ...good, period: '2026-1' }, false, extracts)).toMatch(/YYYY-MM/);
    expect(submitHeld({ ...good, currency: 'ngn' }, false, extracts)).toMatch(/capital/);
    expect(submitHeld({ ...good, evidenceId: '999' }, false, extracts)).toBe('This file is not yet recorded as evidence.');
  });
  it('reads the extracted time in Lagos time', () => {
    expect(isoFromLocal('2026-11-17T14:30')).toBe('2026-11-17T13:30:00.000Z');
    expect(isoFromLocal('')).toBeNull();
  });
});

describe('units and the line start', () => {
  it('has no default and needs a unit, a note and an evidence', () => {
    expect(unitsHeld({ unit: '', note: 'n', evidenceId: '1' })).toBeTruthy();
    expect(unitsHeld({ unit: 'thousands_currency', note: ' ', evidenceId: '1' })).toBeTruthy();
    expect(unitsHeld({ unit: 'thousands_currency', note: 'n', evidenceId: '' })).toBeTruthy();
    expect(unitsHeld({ unit: 'thousands_currency', note: 'n', evidenceId: '1' })).toBeNull();
  });
  it('sends the live unit values', () => {
    expect(unitsBody({ unit: 'millions_currency', note: ' Checked ', evidenceId: '301' }, 7)).toEqual({ action: 'confirm_units', case_revision: 7, unit: 'millions_currency', evidence_id: 301, note: 'Checked' });
  });
  it('says Naira only for NGN', () => {
    expect(unitOptions('NGN').map((o) => o.label)).toEqual(['Naira', 'Thousands', 'Millions']);
    expect(unitOptions('USD')[0].label).toBe('Whole units');
    expect(unitOptions(null)[0].label).toBe('Whole units');
    expect(unitOptions('NGN').map((o) => o.value)).toEqual(['major_currency', 'thousands_currency', 'millions_currency']);
  });
  it('starts the line with an empty adjustment list and the one key', () => {
    expect(startBody('c1', 7, 'k', ' Ref ', 501)).toEqual({ line: 'finance-accounts/v1', case_id: 'c1', case_revision: 7, idempotency_key: 'k', reference: 'Ref', intake: { source_id: 501, adjustment_ids: [] } });
  });
});

describe('failures', () => {
  it('never shows the server reason of a 403', () => {
    const f = failureOf(new ApiError(403, 'forbidden', 'forbidden', 'Only the Finance Lead can do this.'));
    expect(f.text).toBe('You can’t do this.');
    expect(JSON.stringify(f)).not.toContain('Finance Lead');
  });
  it('maps 409, csrf, 422 fields, 401, 404 and a lost answer', () => {
    expect(failureOf(new ApiError(409, 'stale', 'x', 'm')).text).toBe('This changed while you were working. Check and submit again.');
    expect(failureOf(new ApiError(403, 'csrf', 'csrf_failed', 'm')).text).toBe('Press submit again.');
    expect(failureOf(new ApiError(422, 'invalid', 'x', 'Not accepted', [{ name: 'period', message: 'Period must be YYYY-MM' }]))).toMatchObject({ kind: 'invalid', fields: { period: 'Period must be YYYY-MM' } });
    expect(failureOf(new ApiError(401, 'unauthenticated', 'x', 'm')).kind).toBe('signed_out');
    expect(failureOf(new ApiError(404, 'not_found', 'x', 'm')).text).toBe('This record is unavailable.');
    expect(failureOf(new ApiError(0, 'network', 'network_error', 'm')).kind).toBe('uncertain');
    expect(failureOf(new ApiError(503, 'server', 'unavailable', 'm')).kind).toBe('uncertain');
  });
});

describe('mapping words', () => {
  const row = (source_line: number | string | null) => ({ account: 'a', amount: null, source_line, source_evidence_id: 1, report_line: null, unit: null, origin: 'source', account_name: 'a', line_label: null, unit_label: 'Not set' });
  it('pages only from a numeric last source_line', () => {
    expect(nextAfterRow([row(1), row(14)])).toBe(14);
    expect(nextAfterRow([row(1), row(null)])).toBeNull();
    expect(nextAfterRow([row(1), row('14')])).toBeNull();
    expect(nextAfterRow([])).toBeNull();
  });
  it('reads a null amount Not recorded, never 0, and a null unit Unknown', () => {
    expect(amountWord(null)).toBe('Not recorded');
    expect(amountWord('12.00')).toBe('12.00');
    expect(unitWord(null)).toBe('Unknown');
    expect(unitWord('major_currency')).toBe('Whole units');
    expect(unitWord('strange')).toBe('strange');
  });
  it('says not posted only when told false', () => {
    expect(ledgerWord(false)).toBe('Not posted to the ledger');
    expect(ledgerWord(true)).toBe('Ledger status unknown');
    expect(ledgerWord(undefined)).toBe('Ledger status unknown');
  });
});

describe('the accounting boards', () => {
  const heads = (r: Readback, state: string) => accountingSections(r, { state: state as never }).map((s) => s.title);
  it('draws the board the work state names', () => {
    expect(heads(readback(), 'processing')).toEqual(['Chidi is investigating the accounts.']);
    expect(heads(readback(), 'owner_needed')).toEqual(['No one can review.']);
    expect(heads(readback({ setup_missing: ['A'] }), 'setup_needed')).toEqual(['Calculation is held.', 'Missing settings']);
  });
  it('lists each missing setting as Not set, and invents none when the list is empty', () => {
    const [, missing] = accountingSections(readback({ setup_missing: ['Statement contract', 'BU metrics for allocation'] }), { state: 'setup_needed' });
    expect(missing.items.map((i) => [i.label, i.value])).toEqual([['Statement contract', 'Not set'], ['BU metrics for allocation', 'Not set']]);
    expect(accountingSections(readback({ setup_missing: [] }), { state: 'setup_needed' })).toHaveLength(1);
  });
  it('draws a returned run from correction, whatever the state word, with the reason in quotes and no name or date', () => {
    const c = { work: 1, head: 77, decision: 88, source: 5, batch: 2, status_reason: 'Rent twice', entity: 'PSL Ltd', period: '2026-10', currency: 'NGN', accounting_basis: 'IFRS' };
    const out = accountingSections(readback({ correction: c }), { state: 'processing' });
    expect(out[0].title).toBe('Returned for rework.');
    expect(out[0].items.map((i) => i.text)).toContain('“Rent twice”');
    expect(out[1].items.map((i) => i.value)).toEqual(['PSL Ltd', '2026-10', 'NGN', 'IFRS']);
    expect(JSON.stringify(out)).not.toMatch(/This run: stopped/);
    expect(JSON.stringify(accountingSections(readback({ correction: c }), { state: 'cancelled' }))).toMatch(/This run: stopped/);
  });
  it('shows finding and next_action only for an unknown state, and a null calculated_at is no date', () => {
    const out = accountingSections(readback({ finding: 'F', next_action: 'N' }), { state: 'something_new' as never });
    expect(out).toHaveLength(1);
    expect(out[0].items.map((i) => i.text)).toEqual(['F', 'Next: N']);
    expect(JSON.stringify(accountingSections(readback({ calculated_at: null }), { state: 'processing' }))).not.toMatch(/Calculated/);
  });
  it('hands a read with no review subject, task or job to these boards (F-106 draws the rest)', () => {
    const r = readback({ review_stations: [{ label: 'Station', subjects: [] }], review_evidence: [{ id: 1, version: 1, kind: 'x' }] });
    expect(JSON.stringify(accountingSections(r, { state: 'processing' }))).not.toMatch(/Station|Publish/);
  });
});

describe('the accounting commands', () => {
  const ctx = { workId: 7405 };
  it('offers recheck and reassess only where the read says so, and reassess only with a source', () => {
    const none = accountingCommands(readback(), ctx).map((c) => c.id);
    expect(none).toEqual(['accounting.upload']);
    const some = accountingCommands(readback({ can_recheck_reviewers: true, can_reassess: true, source_id: 501 }), ctx).map((c) => c.id);
    expect(some).toEqual(['accounting.recheck_reviewers', 'accounting.reassess', 'accounting.upload']);
    // without a source the command is described but held, with the reason (F-106)
    const held = accountingCommands(readback({ can_reassess: true, source_id: null }), ctx).find((c) => c.id === 'accounting.reassess');
    expect(held?.disabledReason).toBe('No source to reassess');
  });
  it('carries the revisions, an empty adjustment list and the reason; describes and sends nothing', () => {
    const [recheck, reassess] = accountingCommands(readback({ can_recheck_reviewers: true, can_reassess: true, source_id: 501 }), ctx);
    expect(recheck.body({})).toEqual({ action: 'recheck_reviewers', expected_revision: 3 });
    expect(reassess.body({ reason: 'New info' })).toEqual({ reason: 'New info', source_id: 501, adjustment_ids: [], action: 'reassess', expected_revision: 3, case_revision: 7 });
    expect(recheck.url).toBe('/api/v1/work/7405/accounting');
  });
  it('keeps a null token null and disables the command', () => {
    const r = readback({ can_recheck_reviewers: true, can_reassess: true, source_id: 5 });
    r.work = { ...r.work, expected_revision: null as never, case_revision: null as never };
    const cmds = accountingCommands(r, ctx);
    expect(cmds[0].body({})).toEqual({ action: 'recheck_reviewers', expected_revision: null });
    expect(cmds.every((c) => c.disabledReason)).toBe(true);
  });
  it('describes the corrected extract as multipart with head and decision from correction, no action, and a disabled reason without one', () => {
    const c = { work: 1, head: 77, decision: 88, source: 5, batch: 2, status_reason: 'r', entity: 'e', period: 'p', currency: 'c', accounting_basis: 'b' };
    const upload = accountingCommands(readback({ correction: c }), ctx).find((x) => x.id === 'accounting.upload');
    expect(upload?.contentType).toBe('multipart/form-data');
    expect(upload?.disabledReason).toBeUndefined();
    const file = new File(['x'], 'tb.csv');
    const body = upload!.body(correctedInputs({ ...emptyCorrected(), reference: 'R', extractedAt: '2026-11-17T14:30', completeness: 'complete', sourceEvidenceId: '302', file }, 'key-9'));
    expect(body).toMatchObject({ head_id: 77, decision_id: 88, case_revision: 7, idempotency_key: 'key-9', source_evidence_id: 302 });
    expect(body).not.toHaveProperty('action');
    const form = toFormData(body);
    expect(form.get('head_id')).toBe('77');
    expect(form.get('decision_id')).toBe('88');
    expect(form.get('idempotency_key')).toBe('key-9');
    expect(form.get('file')).toBeInstanceOf(Blob);
    expect(form.has('control_total')).toBe(false);
    expect(accountingCommands(readback(), ctx).find((x) => x.id === 'accounting.upload')?.disabledReason).toBeTruthy();
  });
  it('holds the corrected form until it is complete', () => {
    expect(correctedHeld(emptyCorrected())).toBeTruthy();
  });
});
