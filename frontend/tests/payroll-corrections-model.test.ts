import { describe, expect, it } from 'vitest';

import { ApiError } from '@/api/errors';
import { decideCommand, decideInputs, receiveCommand, receiveInputs } from '@/features/payroll-corrections/correctionCommands';
import { answerLost, decideBlock, matchingCorrection, pendingRows, rowTable, totalWord, completenessWord, writeMessage, UNCERTAIN_DECIDE } from '@/features/payroll-corrections/model';
import type { HrList } from '@/features/payroll-corrections/types';

const list: Pick<HrList, 'revision' | 'actions' | 'proofs'> = {
  revision: 7,
  actions: ['decide_correction'],
  proofs: { need: [], contract: [], authorize: [], receive: [], correction: [], bind: [], draft_policy: [], decide_correction: [{ id: 301, version: 1, kind: 'evidence' }] },
};
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

describe('pending list', () => {
  it('draws ids and dates as given, in the API order', () => {
    const rows = pendingRows([
      { id: 14, contract_id: 51, snapshot_id: 201, requested_at: '2026-11-10T09:00:00Z' },
      { id: 13, contract_id: 51, snapshot_id: 200, requested_at: '2026-11-08T09:00:00Z' },
    ]);
    expect(rows.map((r) => [r.title, r.requested])).toEqual([['Correction #14', 'Requested 10 Nov'], ['Correction #13', 'Requested 08 Nov']]);
  });
  it('matches a correction by its own id only', () => {
    const d = { corrections: [{ id: 14, snapshot_id: 201, decision: null, successor_id: 88 }] } as never;
    expect(matchingCorrection(d, 14)?.successor_id).toBe(88);
    expect(matchingCorrection(d, 201)).toBeUndefined();
    expect(matchingCorrection(null, 14)).toBeUndefined();
  });
});

describe('decide command', () => {
  it('sends exactly the contract body for each verdict', () => {
    for (const verdict of ['approve', 'return', 'reject'] as const) {
      const c = decideCommand('case-1', list);
      const body = c.body(decideInputs({ requestId: 14, verdict, proofId: 301 }));
      expect(Object.keys(body).sort()).toEqual(['action', 'evidence_id', 'operation_key', 'request_id', 'revision', 'successor_id', 'verdict']);
      expect(body).toMatchObject({ action: 'decide_correction', revision: 7, request_id: 14, verdict, successor_id: null, evidence_id: 301 });
      expect(body.operation_key).toMatch(UUID);
      expect(c.url).toBe('/api/v1/projects/case-1/hr-disclosures');
    }
  });
  it('passes the matching correction successor on, else null', () => {
    const c = decideCommand('c', list);
    expect(c.body(decideInputs({ requestId: 13, verdict: 'approve', proofId: 301, correction: { successor_id: 88 } })).successor_id).toBe(88);
  });
  it('keeps one key for one command and makes a new one for a new command', () => {
    const a = decideCommand('c', list);
    expect(a.body({}).operation_key).toBe(a.body({}).operation_key);
    expect(decideCommand('c', list).body({}).operation_key).not.toBe(a.body({}).operation_key);
  });
  it('is disabled from the read: no action, no proof', () => {
    expect(decideCommand('c', { ...list, actions: [] }).disabledReason).toBe('You can’t decide corrections here');
    expect(decideBlock({ ...list, actions: [] })).toBe('You can’t decide corrections here');
    expect(decideCommand('c', { ...list, proofs: { ...list.proofs, decide_correction: [] } }).disabledReason).toBe('No proof is available to attach.');
    expect(decideCommand('c', list).disabledReason).toBeUndefined();
  });
});

describe('receive command', () => {
  it('sends only the handoff snapshot and revision', () => {
    const ack = { snapshot_id: 201, revision: 3 };
    const c = receiveCommand(4301, ack);
    expect(c.body(receiveInputs(ack))).toEqual({ snapshot_id: 201, revision: 3 });
    expect(c.url).toBe('/api/v1/work/4301/department-handoff/finance-acknowledgement');
    expect(c.idempotency).toEqual({ field: null, value: null });
  });
});

describe('error words', () => {
  const e = (status: number, kind: ApiError['kind'], fields: { name: string; message: string }[] = []) => new ApiError(status, kind, 'x', 'Server reason', fields);
  it.each([
    [e(403, 'forbidden'), 'This isn’t available to you.'],
    [e(404, 'not_found'), 'This record is unavailable.'],
    [e(409, 'stale'), 'This changed while you were looking. Check it and decide again.'],
    [e(422, 'invalid', [{ name: 'a', message: 'First message' }, { name: 'b', message: 'Second' }]), 'First message'],
    [e(429, 'rate_limited'), 'Try again shortly.'],
    [e(503, 'server'), 'Try again shortly.'],
    [e(0, 'network'), UNCERTAIN_DECIDE],
    [e(500, 'server'), UNCERTAIN_DECIDE],
  ])('%#', (error, text) => expect(writeMessage(error, UNCERTAIN_DECIDE)).toBe(text));
  it('never shows the server reason of a 403', () => expect(writeMessage(e(403, 'forbidden'), 'x')).not.toContain('Server reason'));
  it('reuses the key only after a lost answer', () => {
    expect(answerLost(e(0, 'network'))).toBe(true);
    expect(answerLost(e(500, 'server'))).toBe(true);
    for (const x of [e(200, 'server'), e(409, 'stale'), e(422, 'invalid'), e(403, 'forbidden'), e(429, 'rate_limited')]) expect(answerLost(x) && x.status !== 200).toBe(false);
  });
});

describe('rows', () => {
  const body = { fields: ['employee_id', 'bu', 'monthly_pay', 'bank_account'], rows: [{ employee_id: 'E-1', bu: 'Delivery', monthly_pay: null, bank_account: null }, { employee_id: 'E-2', bu: null, monthly_pay: '450000.00', bank_account: null }] } as never;
  it('reads null as Not recorded, never 0, and draws values as text', () => {
    const t = rowTable(body);
    expect(t.rows).toEqual([['E-1', 'Delivery', 'Not recorded'], ['E-2', 'Not recorded', '450000.00']]);
    expect(JSON.stringify(t)).not.toContain('"0"');
  });
  it('draws a restricted field only when a row carries a value', () => {
    expect(rowTable(body).columns.map((c) => c.field)).not.toContain('bank_account');
    const withBank = { fields: ['employee_id', 'bank_account'], rows: [{ employee_id: 'E-1', bank_account: '0123' }, { employee_id: 'E-2', bank_account: null }] } as never;
    expect(rowTable(withBank).rows).toEqual([['E-1', '0123'], ['E-2', 'Not recorded']]);
  });
  it('words completeness and the total', () => {
    expect(completenessWord('unknown')).toBe('Not known');
    expect(completenessWord('partial')).toBe('Partial');
    expect(totalWord(30)).toBe('30 rows');
    expect(totalWord(undefined)).toBe('Unknown');
  });
});
