// F-108: the pure rules of the payroll import pages: what is sent, what is refused before sending, and what is drawn from a served value.
import { describe, expect, it } from 'vitest';

import { ApiError } from '@/api/errors';
import type { PayrollInput, PayrollOperations, PayrollReport, PayrollRow } from '@/api/types';
import { PROOF_MAX_BYTES } from '@/components';
import { continueLabel, createBody, createHeld, emptyCreate, emptyUpload, expectedSheet, failureOf, heldRowView, inputViews, matchCounts, nameControls, newestAccepted, parseId, refuseUpload, reportView, runRowView, startBody, uploadBody } from '@/features/finance/payroll/model';

const row = (patch: Partial<PayrollRow>): PayrollRow => ({ position: 1, employee: 'Ada Example', component: 'Basic', amount: '100.00', bu: 'Delivery', codes: [], findings: [], ready: true, row_ref: 'r1', data_row: 2, quarantined: false, has_source_amount: true, source_amount: '100.00', source_currency: 'NGN', sources: [], ...patch });
const input = (patch: Partial<PayrollInput>): PayrollInput => ({ id: 1, provider: 'A', version: 1, accepted: true, status: 'complete', codes: [], created_at: '2026-11-28T09:00:00Z', replaces_input_id: null, findings: [], ...patch });
const report = (patch: Partial<PayrollReport>): PayrollReport => ({ id: 5, version: 1, period: '2026-10', entity: 'PSL', currency: 'NGN', by_business_unit: { Delivery: '31200000.00' }, eligible_total: '31200000.00', receipt_id: null, can_acknowledge: false, revision: 1, ...patch });

describe('route ids (the whole family of segments a path may carry)', () => {
  it.each(['0', '-1', '1.5', ' 1', '1 ', '1e3', '01', '1/../2', '%31', '٣', '', 'abc', '99999999999', '1;2', '1?x'])('refuses %j', (segment) => expect(parseId(segment)).toBeNull());
  it('accepts a plain positive whole number', () => expect(parseId('9201')).toBe(9201));
});

describe('the file check before any request', () => {
  const csv = { formats: ['csv', 'xlsx'] as ('csv' | 'xlsx')[] };
  it('refuses a file over the proof limit', () => expect(refuseUpload({ name: 'a.csv', size: PROOF_MAX_BYTES + 1 }, csv)).toMatch(/too large/));
  it.each(['a.json', 'a.exe', 'a.csv.exe', 'a', 'a.', '.csv.', 'a.csv ', 'a.csvx'])('refuses %j for a provider that lists csv and xlsx', (name) => expect(refuseUpload({ name, size: 10 }, csv)).toMatch(/isn’t accepted/));
  it.each(['a.csv', 'A.CSV', 'b.XLSX'])('accepts %j', (name) => expect(refuseUpload({ name, size: 10 }, csv)).toBeNull());
  it('refuses when the provider is not one the API listed', () => expect(refuseUpload({ name: 'a.csv', size: 1 }, undefined)).toMatch(/isn’t accepted/));
});

describe('the upload body', () => {
  const file = new File(['x'], 'a.csv', { type: 'text/csv' });
  it('sends the four required parts and nothing optional that is empty', () => {
    const body = uploadBody({ ...emptyUpload('A'), file }, 3, 'key-1') as FormData;
    expect([...body.keys()].sort()).toEqual(['file', 'operation_key', 'provider', 'revision']);
    expect(body.get('revision')).toBe('3');
  });
  it('adds replaces_input_id only when chosen, and keeps an empty control total out (unknown)', () => {
    const plain = uploadBody({ ...emptyUpload('A'), file, controlTotal: '  ' }, 1, 'k') as FormData;
    expect(plain.has('replaces_input_id')).toBe(false);
    expect(plain.has('control_total')).toBe(false);
    const withReplace = uploadBody({ ...emptyUpload('A'), file, replacesId: '7', completeness: 'partial', controlTotal: '10.50', extractedAt: '2026-11-17T14:30' }, 1, 'k') as FormData;
    expect(withReplace.get('replaces_input_id')).toBe('7');
    expect(withReplace.get('completeness')).toBe('partial');
    expect(withReplace.get('control_total')).toBe('10.50');
    expect(withReplace.get('extracted_at')).toBe('2026-11-17T13:30:00.000Z');
  });
  it('is null without a file or a provider', () => {
    expect(uploadBody({ ...emptyUpload('A'), file: null }, 1, 'k')).toBeNull();
    expect(uploadBody({ ...emptyUpload(''), file }, 1, 'k')).toBeNull();
  });
});

describe('the request body', () => {
  const filled = { ...emptyCreate(), reference: ' PAY-1 ', entity: 'PSL', period: '2026-10', currency: 'ngn', providerA: 'A', providerB: 'B', evidenceId: '12' };
  it('has exactly the contract keys and two providers', () => {
    const body = createBody(filled, 4)!;
    expect(Object.keys(body).sort()).toEqual(['evidence_id', 'metadata', 'reference', 'revision']);
    expect(body).toMatchObject({ revision: 4, reference: 'PAY-1', evidence_id: 12, metadata: { currency: 'NGN', providers: ['A', 'B'], purpose: 'bu_staff_cost' } });
  });
  it.each([{ providerB: 'A' }, { providerB: '' }, { evidenceId: '' }, { evidenceId: '0' }, { evidenceId: '1.5' }, { reference: ' ' }])('is held for %j', (patch) => {
    expect(createHeld({ ...filled, ...patch })).not.toBeNull();
    expect(createBody({ ...filled, ...patch }, 1)).toBeNull();
  });
});

describe('starting the run', () => {
  it('names the contract keys and no revision inside inputs', () => {
    const body = startBody('c', 41, 'k', 'PAY-1', 1, [11, 12], null);
    expect(body).toEqual({ line: 'finance-payroll/v1', case_id: 'c', case_revision: 41, idempotency_key: 'k', reference: 'PAY-1', intake: { request_id: 1, inputs: { input_ids: [11, 12], hr_snapshot_id: null } } });
    expect(Object.keys(body.intake.inputs).sort()).toEqual(['hr_snapshot_id', 'input_ids']);
  });
  it('says the row count only when a ready count was served for every input', () => {
    expect(continueLabel([139, 140])).toBe('Continue to matching · 279 rows');
    expect(continueLabel([139, null])).toBe('Continue to matching');
    expect(continueLabel([])).toBe('Continue to matching');
  });
  it('picks the newest accepted input of each provider and null where there is none', () => {
    const list = [{ id: 1, provider: 'A', version: 1 }, { id: 3, provider: 'A', version: 2 }, { id: 2, provider: 'B', version: 1 }];
    expect(newestAccepted(list, ['A', 'B', 'C'])).toEqual({ A: 3, B: 2, C: null });
  });
});

describe('the provider rows', () => {
  it('says "Replaces version N" from the list, and the codes as served or raw', () => {
    const views = inputViews([input({ id: 1, version: 1 }), input({ id: 2, version: 2, replaces_input_id: 1, accepted: false, codes: ['sheet_missing', 'odd'], findings: [{ code: 'sheet_missing', message: 'The sheet was not found.' }] })]);
    expect(views[1].replaces).toBe('Replaces version 1');
    expect(views[1].label).toBe('Refused');
    expect(views[1].codes).toEqual([{ code: 'sheet_missing', text: 'The sheet was not found.' }, { code: 'odd', text: null }]);
    expect(inputViews([input({ replaces_input_id: 99 })])[0].replaces).toBe('Replaces an earlier file');
  });
  it('tags held and accepted by what the API said', () => {
    expect(inputViews([input({ status: 'held' })])[0].label).toBe('Held');
    expect(inputViews([input({})])[0].label).toBe('Accepted');
  });
  it('draws the expected sheet only when a template names one', () => {
    expect(expectedSheet({ provider: 'A', formats: ['csv'], templates: [{ format: 'csv', sheet: 'Inputs', download_url: 'x' }] })).toBe('Inputs');
    expect(expectedSheet({ provider: 'A', formats: ['csv'], templates: [{ format: 'csv', sheet: null, download_url: 'x' }] })).toBeNull();
    expect(expectedSheet(undefined)).toBeNull();
  });
});

describe('the rows', () => {
  it('reads an unknown amount as Unknown, never 0', () => {
    const v = heldRowView(row({ amount: null, source_amount: null, ready: false, quarantined: false, findings: ['The amount is missing.'] }));
    expect(v.amount).toBe('Unknown');
    expect(v.what).toEqual(['The amount is missing.']);
    expect(v.result).toBe('Held');
    expect(runRowView(row({ amount: null })).amount).toBe('Unknown');
  });
  it('shows a quarantined row as Held with its source amount as served', () => {
    const v = heldRowView(row({ quarantined: true, amount: null, bu: null, source_amount: '300000.00', ready: false, codes: ['row_quarantined'] }));
    expect(v.amount).toBe('300,000.00');
    expect(v.what).toEqual(['row_quarantined']);
    const r = runRowView(row({ quarantined: true, bu: null, ready: false }));
    expect(r.result).toBe('Held');
    expect(r.unit).toBe('Unknown');
  });
  it('derives the result only from served fields', () => {
    expect(runRowView(row({ ready: true })).result).toBe('Ready');
    expect(runRowView(row({ ready: false, codes: ['x_code'], findings: [] })).result).toBe('x_code');
    expect(runRowView(row({ ready: false })).result).toBe('Held');
  });
});

describe('the match counts', () => {
  const ops = (counts: unknown) => ({ working: [{ id: 1, kind: 'match', status: 'held', codes: [], counts }] }) as unknown as PayrollOperations;
  it('draws a figure for each key the API sent and none for a key it did not', () => {
    expect(matchCounts(ops({ matched: 136, held: 2 }))).toEqual([{ label: 'Matched', value: '136' }, { label: 'Held', value: '2' }]);
  });
  it('reads a null figure as Unknown and no counts as null', () => {
    expect(matchCounts(ops({ matched: null }))).toEqual([{ label: 'Matched', value: 'Unknown' }]);
    expect(matchCounts(ops(null))).toBeNull();
    expect(matchCounts(ops({ other: 4 }))).toBeNull();
    expect(matchCounts({ working: [] } as unknown as PayrollOperations)).toBeNull();
  });
});

describe('the report', () => {
  it('lists only the units the API listed, with no staff count', () => {
    const v = reportView(report({ by_business_unit: { Delivery: '31200000.00', Design: '12900000.00' }, eligible_total: '44100000.00' }));
    expect(v.heading).toBe('2026-10 staff costs by business unit');
    expect(v.rows.map((r) => r.unit)).toEqual(['Delivery', 'Design']);
    expect(v.rows[0]).toEqual({ unit: 'Delivery', amount: '31,200,000.00' });
    expect(Object.keys(v.rows[0])).toEqual(['unit', 'amount']);
    expect(v.total).toBe('44,100,000.00');
  });
  it('reads an amount that is not a number as Unknown, never 0', () => {
    const v = reportView(report({ by_business_unit: { Delivery: '' }, eligible_total: 'n/a' }));
    expect(v.rows[0].amount).toBe('Unknown');
    expect(v.total).toBe('Unknown');
  });
});

describe('name checks', () => {
  const flags = { configured: true, can_compare: true, can_route_difference: true, attestation_sides: ['payroll'] as ('payroll' | 'hr')[] };
  it('draws nothing when not configured', () => expect(nameControls({ ...flags, configured: false }, 'different')).toEqual({ any: false, compare: false, route: false, sides: [] }));
  it('hides compare without can_compare', () => expect(nameControls({ ...flags, can_compare: false }, undefined).compare).toBe(false));
  it('offers the difference only when allowed and the names differ', () => {
    expect(nameControls(flags, 'different').route).toBe(true);
    expect(nameControls(flags, 'same').route).toBe(false);
    expect(nameControls({ ...flags, can_route_difference: false }, 'different').route).toBe(false);
  });
  it('offers only the sides the API lists', () => expect(nameControls(flags, undefined).sides).toEqual(['payroll']));
});

describe('failures', () => {
  const err = (status: number, kind: ApiError['kind'], message = 'Ada Example was paid 777000.00', fields: { name: string; message: string }[] = []) => new ApiError(status, kind, 'c', message, fields);
  it('never shows the server reason of a 403 or a name inside any other message', () => {
    for (const kind of ['forbidden', 'not_found', 'stale', 'csrf', 'rate_limited', 'read_limited', 'server', 'network', 'bad_request'] as const) expect(failureOf(err(500, kind)).text).not.toMatch(/Ada|777000/);
  });
  it('says a lost answer cannot be confirmed, and keeps the 422 fields beside their fields', () => {
    expect(failureOf(err(503, 'server')).text).toBe('We couldn’t confirm that this happened. Check the page before trying again.');
    const f = failureOf(err(422, 'invalid', 'm', [{ name: 'reference', message: 'In use.' }]));
    expect(f.fields).toEqual({ reference: 'In use.' });
    expect(f.text).not.toMatch(/In use/);
  });
});
