// F-110B: the payroll run's write bodies, key rules and form gates without a page. The bodies are exactly the contract's members.
import { describe, expect, it } from 'vitest';

import { IDS, payrollCommands, type Ops, type Readback } from '@/features/payroll-run/payrollRunModel';
import { correctionInputs, INSTRUCTION_KEY, reasonHeld, restartKey, restartInputs, reviewInputs, reviewKey, setHeld, successorInputs, withdrawInputs } from '@/features/payroll-run/payrollRunWrites';

// @ts-expect-error plain ESM module without type declarations
import { payrollFollowupLive } from '../mock/payroll-publish.mjs';

const get = (path: string) => structuredClone(payrollFollowupLive({ method: 'get', url: new URL(`http://mock/api/v1${path}`), scenario: undefined, csrfOk: true, persona: 'finance_lead' })[1]);
const readback = (id: number, extra: Partial<Extract<Readback, { kind: 'run' }>> = {}): Readback => ({ kind: 'run', ops: get(`/work/${id}/payroll-operations`) as Ops, request: null, inputs: [], inputsFailed: false, report: null, ...extra });
const find = (r: Readback, id: string, state?: string) => payrollCommands(r, { workId: 9404, revision: 8, state }).find((c) => c.id === id);
const SET = { requestId: 72, inputIds: [721, 722], hrSnapshotId: null };

describe('the bodies', () => {
  it('review: exactly the contract members, kind payroll, a review- key', () => {
    const c = find(readback(9402), IDS.review)!;
    const body = c.body(reviewInputs({ subject: 'run', subjectId: 402, verdict: 'approve', evidenceId: 5, note: 'ok' }));
    expect(Object.keys(body).sort()).toEqual(['case_revision', 'evidence_id', 'expected_revision', 'kind', 'note', 'operation_key', 'subject', 'subject_id', 'verdict']);
    expect(body).toMatchObject({ kind: 'payroll', subject: 'run', subject_id: 402, verdict: 'approve', evidence_id: 5, expected_revision: 8, case_revision: 41 });
    expect(String(body.operation_key)).toMatch(/^review-/);
    expect(c.disabledReason).toBe('No review evidence is available yet.');
  });
  it('publish: only the action and the two tokens', () => {
    expect(find(readback(9404), IDS.publish)!.body({})).toEqual({ action: 'publish', expected_revision: 8, case_revision: 41 });
  });
  it('withdraw: the read’s publication id, the evidence and the reason; off for want of evidence', () => {
    const c = find(readback(9405), IDS.withdraw)!;
    expect(c.body(withdrawInputs(3, 'wrong'))).toEqual({ action: 'withdraw', expected_revision: 8, case_revision: 41, publication_id: 501, evidence_id: 3, reason: 'wrong' });
    expect(c.disabledReason).toBe('No evidence is available yet to withdraw these totals.');
  });
  it('successor: two ids and a null snapshot stays null', () => {
    expect(find(readback(9405), IDS.successor)!.body(successorInputs(SET, 'why'))).toEqual({ action: 'successor', expected_revision: 8, case_revision: 41, publication_id: 501, request_id: 72, inputs: { input_ids: [721, 722], hr_snapshot_id: null }, reason: 'why' });
  });
  it('restart: the recovery’s own values and tokens, and a key that matches the pattern', () => {
    const restart = get('/work/9408/payroll-recovery').restart;
    const c = find(readback(9408, { restart }), IDS.restart, 'cancelled')!;
    const body = c.body(restartInputs('why'));
    expect(body).toMatchObject({ action: 'restart', expected_revision: 8, case_revision: 41, request_id: 71, configuration_id: 5, reason: 'why', inputs: { input_ids: [94081, 94082], hr_snapshot_id: 303 } });
    expect(String(body.instruction_key)).toMatch(INSTRUCTION_KEY);
    expect(restartKey()).toMatch(INSTRUCTION_KEY);
    expect(reviewKey()).not.toBe(reviewKey());
  });
  it('correction: the finance-payroll/v1 body', () => {
    expect(find(readback(9402), IDS.correct)!.body(correctionInputs(SET, 'fix'))).toEqual({ expected_revision: 8, case_revision: 41, line: 'finance-payroll/v1', reason: 'fix', source: { request_id: 72, inputs: { input_ids: [721, 722], hr_snapshot_id: null } } });
  });
  it('receipt: only the publication id, no tokens', () => {
    const report = { ...get('/projects/P-9410/payroll/reports/501'), can_acknowledge: true, receipt_id: null };
    expect(find(readback(9405, { report }), IDS.acknowledge)!.body({})).toEqual({ publication_id: 501 });
  });
});

describe('the gates', () => {
  it('publish needs a complete aggregate and no publication', () => {
    expect(find(readback(9404), IDS.publish)).toBeDefined();
    expect(find(readback(9401), IDS.publish)).toBeUndefined();
    expect(find(readback(9405), IDS.publish)).toBeUndefined();
  });
  it('restart needs a restart offer and a cancelled or follow-up state', () => {
    const restart = get('/work/9408/payroll-recovery').restart;
    expect(find(readback(9408, { restart }), IDS.restart, 'cancelled')).toBeDefined();
    expect(find(readback(9408, { restart }), IDS.restart, 'followup_needed')).toBeDefined();
    expect(find(readback(9408, { restart }), IDS.restart, 'action_needed')).toBeUndefined();
    expect(find(readback(9409, { restart: null }), IDS.restart, 'cancelled')).toBeUndefined();
  });
  it('ask HR needs unmatched or conflict above 0, never from a null count', () => {
    expect(find(readback(9402), IDS.correct)).toBeDefined();
    expect(find(readback(9403), IDS.correct)).toBeUndefined();
    expect(find(readback(9404), IDS.correct)).toBeDefined();
  });
  it('receipt only when the report says can_acknowledge and no receipt yet', () => {
    const base = get('/projects/P-9410/payroll/reports/501');
    expect(find(readback(9405, { report: { ...base, can_acknowledge: false } }), IDS.acknowledge)).toBeUndefined();
    expect(find(readback(9405, { report: { ...base, can_acknowledge: true, receipt_id: 9 } }), IDS.acknowledge)).toBeUndefined();
    expect(find(readback(9405, { report: 'failed' }), IDS.acknowledge)).toBeUndefined();
  });
  it('a missing token turns every write off and sends nothing', () => {
    const r = readback(9404);
    if (r.kind === 'run') r.ops = { ...r.ops, expected_revision: 0 };
    expect(find(r, IDS.publish)!.disabledReason).toBe('This can’t be changed right now.');
  });
  it('the reason is required, 1 to 2000 characters; a set needs a request and two different inputs', () => {
    expect(reasonHeld('')).not.toBeNull();
    expect(reasonHeld('   ')).not.toBeNull();
    expect(reasonHeld('x'.repeat(2001))).not.toBeNull();
    expect(reasonHeld('x'.repeat(2000))).toBeNull();
    expect(setHeld({ requestId: null, inputIds: [1, 2], hrSnapshotId: null })).not.toBeNull();
    expect(setHeld({ requestId: 1, inputIds: [1, 1], hrSnapshotId: null })).not.toBeNull();
    expect(setHeld({ requestId: 1, inputIds: [1], hrSnapshotId: null })).not.toBeNull();
    expect(setHeld({ requestId: 1, inputIds: [1, 2], hrSnapshotId: null })).toBeNull();
  });
});
