// F-110: the payroll run's rules without a page: the sections from each read, the two write bodies, which station is next, and the
// no-leak reduction of the row read. The reads are the live-shaped mock's own answers.
import { describe, expect, it } from 'vitest';

import { payrollCommands, payrollSections, nextStation, totalText, type Readback, type Ops, type InputRow } from '@/features/payroll-run/payrollRunModel';

// @ts-expect-error plain ESM module without type declarations
import { payrollRunLive } from '../mock/payroll-run.mjs';

const get = (path: string) => structuredClone(payrollRunLive({ method: 'get', url: new URL(`http://mock/api/v1${path}`), scenario: undefined, csrfOk: true, persona: 'finance_lead' })[1]);
const ops = (id: number): Ops => get(`/work/${id}/payroll-operations`);
const inputs = (id: number): InputRow[] => [
  { id: id * 10 + 1, provider: 'SeamlessHR', version: 1, status: 'held', counts: { total: 142, held: 2 } },
  { id: id * 10 + 2, provider: 'Pension provider', version: 1, status: 'complete', counts: { total: 139, held: 0 } },
];
const run = (id: number, extra: Partial<Extract<Readback, { kind: 'run' }>> = {}): Readback => ({ kind: 'run', ops: ops(id), request: { period: '2026-10', reference: 'PAY-2026-10' }, inputs: inputs(id), inputsFailed: false, report: null, ...extra });
const flat = (r: Readback) => payrollSections(r).flatMap((s) => [s.title, ...s.items.flatMap((i) => [i.text, i.label, i.value, i.detail, i.tag?.label, ...(i.cells ?? []).map((c) => c.text ?? c.tag?.label)])]).filter(Boolean).join('\n');
const ctx = { workId: 7801, revision: 8 };
const byId = (r: Readback, id: string) => payrollCommands(r, ctx).find((c) => c.id === id)!;

describe('the sections', () => {
  it('input review: two input rows with provider, rows and checks; the finding; no run block, no decision', () => {
    const t = flat(run(7801));
    expect(t).toContain('SeamlessHR');
    expect(t).toContain('142');
    expect(t).toContain('2 held');
    expect(t).toContain('Passed');
    expect(t).toContain('Both provider files are in');
    expect(t).not.toMatch(/Combined|Approve|Return|Publish|Withdraw|STATE|Needs you/);
  });
  it('combined: Complete with total and held; matched and unmatched are Not recorded, never 0', () => {
    const sections = payrollSections(run(7802));
    const combined = sections.find((s) => s.title === 'Combined')!;
    const by = Object.fromEntries(combined.items.map((i) => [i.label, i.value]));
    expect(by).toMatchObject({ Result: 'Complete', 'Staff rows': '140', 'Held from import': '2', Matched: 'Not recorded', 'Unmatched · ask HR': 'Not recorded' });
  });
  it('null counts on a run read Not recorded; a null matched stays Not recorded beside a real conflict count', () => {
    const t = flat(run(7808));
    expect(t).toContain('Counts');
    expect(t).toMatch(/Conflict\n1/);
    expect(t).toMatch(/Matched\nNot recorded/);
    expect(t).not.toMatch(/Matched\n0/);
  });
  it('match complete: the four counts and no reason for a conflict', () => {
    const t = flat(run(7804));
    expect(t).toMatch(/Matched\n136/);
    expect(t).toMatch(/Unmatched · ask HR\n2/);
    expect(t).toMatch(/Conflict\n1/);
    expect(t).not.toMatch(/paid after leaving/i);
  });
  it('match held: the notice, the code in words, and the snapshot as Not confirmed', () => {
    const t = flat(run(7803));
    expect(t).toContain('Matching can’t start.');
    expect(t).toContain('The HR staff snapshot has not been confirmed.');
    expect(t).toContain('Not confirmed');
  });
  it('no notice when the person cannot confirm; an unknown code and an unknown stage show raw', () => {
    const r = run(7803);
    if (r.kind !== 'run') throw new Error('run');
    r.ops.hr_receipt!.can_acknowledge = false;
    r.ops.working[1].codes = ['odd_code'];
    r.ops.stage = 'mystery_stage';
    r.ops.finding = '';
    const t = flat(r);
    expect(t).not.toContain('Matching can’t start.');
    expect(t).toContain('odd_code');
    expect(t).toContain('mystery_stage');
  });
  it('HR snapshot: none assigned, and none drawn when no snapshot is selected either', () => {
    const r = run(7801);
    if (r.kind !== 'run') throw new Error('run');
    expect(flat(r)).toContain('No HR staff snapshot is assigned to you.');
    r.ops.selected.hr_snapshot_id = null;
    expect(flat(r)).not.toContain('HR staff snapshot');
  });
  it('an input missing from the imports read is "Input n" with no provider; unavailable counts say so and show no number', () => {
    const r = run(7801, { inputs: [{ id: 78012, provider: 'Pension provider', version: 1, status: 'complete', counts: 'unavailable' }] });
    const t = flat(r);
    expect(t).toContain('Input 78011');
    expect(t).toContain('Not available to you.');
    expect(t).not.toMatch(/\b142\b|\b139\b/);
  });
  it('an input whose check is unknown is Not recorded, never Passed', () => {
    const t = flat(run(7801, { inputs: [{ id: 78011, provider: 'SeamlessHR', version: 1, status: null, counts: { total: 10, held: 0 } }] }));
    expect(t).toContain('Not recorded');
    expect(t).not.toContain('Passed');
  });
  it('report: the total as returned with its currency, the units in order, the version and own receipt; no staff counts', () => {
    const report = get('/projects/00000000-0000-4000-8000-000000007805/payroll/reports/501');
    const r = run(7805, { report });
    const t = flat(r);
    expect(t).toContain('NGN 99,200,000.00');
    expect(t).toContain('Version 1');
    expect(t).toMatch(/Your receipt\nNone/);
    expect(t.indexOf('Delivery')).toBeLessThan(t.indexOf('Design'));
    expect(t).not.toMatch(/Unknown|staff count|Receipts 2 of 2|Written to HR records|Posted to the ledger/);
  });
  it('a business unit that is absent has no row and no 0; a total the formatter cannot take is not drawn as a number', () => {
    const report = get('/projects/00000000-0000-4000-8000-000000007805/payroll/reports/501');
    delete report.by_business_unit.Other;
    const units = payrollSections(run(7805, { report })).find((x) => x.key === 'report-units')!;
    expect(units.items.map((i) => i.cells?.map((c) => c.text).join(' '))).toEqual(['Delivery 61,400,000.00', 'Design 19,800,000.00', 'Finance 8,100,000.00']);
    expect(totalText({ ...report, eligible_total: 'a lot' })).toBeNull();
    expect(totalText({ ...report, currency: 'USD', eligible_total: '5.5' })).toBe('USD 5.50');
  });
  it('a report that is not allowed hides only the totals; a failed one says so', () => {
    expect(flat(run(7814, { report: 'unavailable' }))).toContain('The totals aren’t available to you.');
    expect(flat(run(7814, { report: 'unavailable' }))).toContain('Combined');
    expect(flat(run(7814, { report: 'failed' }))).toContain('We couldn’t load the totals.');
  });
  it('the earlier receipt: version, withdrawn date and received time; a null receipt and a null time read as such', () => {
    const previous = get('/work/7807/payroll-recovery').previous_receipt;
    const t = flat({ kind: 'recovery', previous, failed: false });
    expect(t).toContain('Totals version 1 were withdrawn 16 Nov 2026.');
    expect(t).toMatch(/Receipt recorded .*14 Nov/);
    expect(t).not.toMatch(/corrected run/i);
    expect(flat({ kind: 'recovery', previous: { ...previous, receipt_id: null, received_at: null }, failed: false })).toContain('No receipt was recorded.');
    expect(flat({ kind: 'recovery', previous: { ...previous, receipt_id: 9, received_at: null }, failed: false })).toContain('Receipt recorded Not recorded');
    expect(payrollSections({ kind: 'recovery', previous: null, failed: false })).toEqual([]);
  });
  it('unavailable draws one sentence and nothing else', () => {
    expect(flat({ kind: 'unavailable' })).toBe('This record is unavailable.');
  });
});

describe('the next station and the writes', () => {
  it('combine, then match, then aggregate; a held run is run again; nothing once all three are complete', () => {
    expect(nextStation([])).toBe('combine');
    expect(nextStation(ops(7802).working)).toBe('match');
    expect(nextStation(ops(7803).working)).toBe('match');
    expect(nextStation(ops(7804).working)).toBe('aggregate');
    expect(nextStation(ops(7805).working)).toBeNull();
  });
  it('run a station: exactly action, stage and the two revisions from the read', () => {
    const r = run(7801);
    const body = byId(r, 'payroll.run_combine').body({});
    expect(body).toEqual({ action: 'working', stage: 'combine', expected_revision: 8, case_revision: 41 });
    expect(byId(r, 'payroll.run_aggregate').body({})).toMatchObject({ stage: 'aggregate' });
  });
  it('confirm the snapshot: the snapshot id from the read and the chosen proof', () => {
    expect(byId(run(7803), 'payroll.receive_hr').body({ evidence_id: 77 })).toEqual({ action: 'receive_hr', expected_revision: 8, case_revision: 41, snapshot_id: 303, evidence_id: 77 });
    expect(byId(run(7801), 'payroll.receive_hr').disabledReason).toBe('No HR staff snapshot is assigned to you.');
  });
  it('a token that is missing, null or 0 disables every write; nothing is drawn for an unavailable read', () => {
    for (const bad of [null, 0, undefined]) {
      const r = run(7801);
      if (r.kind !== 'run') throw new Error('run');
      (r.ops as { expected_revision: unknown }).expected_revision = bad;
      for (const c of payrollCommands(r, ctx)) expect(c.disabledReason, String(bad)).toBeTruthy();
    }
    expect(payrollCommands({ kind: 'unavailable' }, ctx)).toEqual([]);
    expect(payrollCommands(run(7801), { workId: 7801, revision: null }).every((c) => c.disabledReason)).toBe(true);
  });
});
