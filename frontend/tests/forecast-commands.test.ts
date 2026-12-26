// F-103B: the cash forecast's write descriptors, body builders and holds (no network): tokens from the read and null kept, the closed lists, the amount
// check, the operation key, the multipart body, the order of recovery and the evidence mapper.
import { describe, expect, it } from 'vitest';

import type { LiveForecast } from '@/api/types';
import {
  IDS,
  actualHeld,
  actualInputs,
  amountHeld,
  disclosureHeld,
  disclosureInputs,
  disclosureRows,
  effectiveIso,
  evidenceChoices,
  forecastCommands,
  leaveUnmatchedCommand,
  matchHeld,
  matchInputs,
  observableJobs,
  observeHeld,
  observeInputs,
  operateHeld,
  operateInputs,
  reviewHeld,
  reviewInputs,
  showsActuals,
  showsDisclosure,
  showsReview,
  startingDisclosure,
  unmatchedHeld,
  unmatchedInputs,
  type DisclosureState,
} from '@/features/forecast/forecastCommands';
import { toFormData } from '@/features/workspace/useWorkCommand';

// @ts-expect-error plain ESM module without type declarations
import { forecastActionsLive } from '../mock/forecast-actions-live.mjs';

const read = (id: number, scenario?: string) => (forecastActionsLive({ method: 'get', url: new URL(`/api/v1/work/${id}/forecast`, 'http://m.local'), scenario, csrfOk: true, persona: 'finance_lead' }) as [number, LiveForecast])[1];
const ctx = { workId: 8201 };
const byId = (f: LiveForecast, id: string) => forecastCommands(f, ctx).find((c) => c.id === id)!;

it('offers no disclosure command when the field was omitted', () => {
  const f = read(8211);
  Reflect.deleteProperty(f, 'disclosure');
  expect(showsDisclosure(f)).toBe(false);
  expect(byId(f, IDS.disclosure)).toBeUndefined();
});

describe('tokens (AC4)', () => {
  it('every write is held with one reason when either token is unknown, and null is never sent as 0', () => {
    const f = read(8211);
    expect(f.expected_revision).toBeNull();
    const commands = forecastCommands(f, ctx);
    expect(commands.map((c) => c.id)).toEqual(expect.arrayContaining([IDS.review, IDS.actual, IDS.match, IDS.disclosure, IDS.observe, IDS.operate]));
    for (const c of commands) {
      expect(c.disabledReason).toBe('This page can’t be changed until it has finished loading.');
      expect(c.body({})).toMatchObject({ expected_revision: null, case_revision: null });
    }
    expect(leaveUnmatchedCommand(f, ctx, '2026-11')!.disabledReason).toBeTruthy();
    expect(forecastCommands({ ...read(8201), case_revision: null } as unknown as LiveForecast, ctx).every((c) => c.disabledReason)).toBe(true);
  });

  it('the tokens, ids and action come from the read, not the form: a form cannot override them', () => {
    const f = read(8201);
    const body = byId(f, IDS.review).body({ ...reviewInputs({ role: 'Finance', verdict: 'approve', evidence: '88', note: 'ok' }, false), expected_revision: 1, run_id: 5, action: 'verify' });
    expect(body).toEqual({ action: 'review', expected_revision: 7, case_revision: 12, scenario_id: 3, run_id: 41, role: 'Finance', verdict: 'approve', evidence_id: 88, reason: 'ok' });
  });
});

describe('review (AC1, AC3, AC5, AC6)', () => {
  it('is drawn only with review roles, a result and a run; a group version needs a version and sends no evidence', () => {
    expect(showsReview(read(8201))).toBe(true);
    expect(showsReview(read(8203))).toBe(false);
    expect(showsReview({ ...read(8201), run_id: null })).toBe(false);
    expect(showsReview({ ...read(8201), result: null })).toBe(false);
    const group = read(8204);
    expect(showsReview(group)).toBe(true);
    const calculation = { ...group, stage: 'review', version_id: null };
    expect(byId(calculation, IDS.review).body(reviewInputs({ role: 'Finance', verdict: 'reject', evidence: '', note: 'n' }, false)))
      .toMatchObject({ action: 'review', run_id: group.run_id, verdict: 'reject' });
    expect(byId(calculation, IDS.groupReview)).toBeUndefined();
    expect(showsReview({ ...group, version_id: null })).toBe(false);
    expect(byId(group, IDS.groupReview).body(reviewInputs({ role: 'Finance', verdict: 'return', evidence: '88', note: 'n' }, true))).toEqual({ action: 'group_review', expected_revision: 7, case_revision: 12, scenario_id: 3, version_id: 51, role: 'Finance', verdict: 'return', reason: 'n' });
  });
  it('an empty or whitespace note keeps all three verdicts off; the note goes verbatim', () => {
    for (const note of ['', '   ', '\n']) expect(reviewHeld({ role: 'Finance', evidence: '88', note })).toBeTruthy();
    expect(reviewHeld({ role: 'Finance', evidence: '88', note: ' ok ' })).toBeNull();
    expect(reviewInputs({ role: 'Finance', verdict: 'approve', evidence: '88', note: ' ok ' }, false).reason).toBe(' ok ');
  });
  it('nothing is preselected: no role keeps it off; the evidence is optional (the forecast’s own record stands when none is chosen)', () => {
    expect(reviewHeld({ role: '', evidence: '88', note: 'n' })).toBeTruthy();
    expect(reviewHeld({ role: 'Finance', evidence: '', note: 'n' })).toBeNull();
  });
  it('sends no evidence id when none is chosen', () => {
    expect(reviewInputs({ role: 'Finance', verdict: 'approve', evidence: '', note: 'ok' }, false)).toEqual({ role: 'Finance', verdict: 'approve', reason: 'ok' });
  });
});

describe('actuals (AC10, AC11, AC12, AC13)', () => {
  it('"abc", "1,000", "", "-5" and "1.234" keep Match off; typed decimals pass and are sent exactly as typed', () => {
    for (const amount of ['abc', '1,000', '', '-5', '1.234', ' 5', '5.', '.5']) expect(amountHeld(amount), amount).toBeTruthy();
    for (const amount of ['5', '1000000.00', '0.5', '007']) expect(amountHeld(amount), amount).toBeNull();
    expect(matchHeld({ actual: '5', amount: 'abc', evidence: '88' })).toBeTruthy();
    expect(matchHeld({ actual: '', amount: '1.00', evidence: '88' })).toBeTruthy();
    expect(matchHeld({ actual: '5', amount: '1.00', evidence: '' })).toBeTruthy();
    expect(matchHeld({ actual: '5', amount: '1.00', evidence: '88' })).toBeNull();
  });
  it('the match body carries the item, the chosen actual, the amount as typed, the operation key and the evidence; lot_id is null on record', () => {
    const f = read(8201);
    expect(byId(f, IDS.match).body(matchInputs({ itemKey: 'kola-receipt', actual: '5', amount: '1000000.00', evidence: '88' }, 'm-1'))).toEqual({
      action: 'match', expected_revision: 7, case_revision: 12, scenario_id: 3, item_key: 'kola-receipt', actual_id: 5, amount: '1000000.00', operation_key: 'm-1', evidence_id: 88,
    });
    expect(byId(f, IDS.actual).body(actualInputs({ evidence: '89' }))).toEqual({ action: 'actual', expected_revision: 7, case_revision: 12, scenario_id: 3, evidence_id: 89, lot_id: null });
    expect(actualHeld({ evidence: '' })).toBeTruthy();
  });
  it('a repeat of the same press carries the same key (the key is an input, made once by the form)', () => {
    const f = read(8201);
    const once = matchInputs({ itemKey: 'a', actual: '5', amount: '1', evidence: '88' }, 'same');
    expect(byId(f, IDS.match).body(once).operation_key).toBe(byId(f, IDS.match).body(once).operation_key);
  });
  it('leave unmatched goes to the month route with item, actual and reason; an empty reason is off', () => {
    const f = read(8201);
    const c = leaveUnmatchedCommand(f, ctx, '2026-11')!;
    expect(c.url).toBe('/api/v1/work/8201/forecast/actuals/2026-11');
    expect(c.body(unmatchedInputs({ itemKey: 'kola-receipt', actual: '5', reason: 'r' }))).toEqual({ expected_revision: 7, case_revision: 12, item_key: 'kola-receipt', actual_id: 5, reason: 'r' });
    expect(unmatchedHeld({ actual: '5', reason: '  ' })).toBeTruthy();
    expect(unmatchedHeld({ actual: '', reason: 'r' })).toBeTruthy();
    expect(unmatchedHeld({ actual: '5', reason: 'r' })).toBeNull();
    for (const month of ['', '2026-1', '../x', '2026-11/../..', '2026-11?x=1', 'abc']) expect(leaveUnmatchedCommand(f, ctx, month), month).toBeNull();
  });
  it('actuals are offered only for a non-group forecast with a result', () => {
    expect(showsActuals(read(8201))).toBe(true);
    expect(showsActuals(read(8204))).toBe(false);
    expect(showsActuals({ ...read(8201), result: null })).toBe(false);
  });
});

describe('disclosure (AC15, AC16)', () => {
  const full = (): DisclosureState => ({ rows: ['rent'], fields: ['kind'], metadata: [], recipients: [3], oracle: '14', decision: '15', reviewerRoles: ['Finance'], publisherRoles: ['Finance'], allowPreparerReview: false, effectiveFrom: '2026-11-30T09:00' });
  it('starts from the group version, with the waiver off and nothing else ticked', () => {
    const d = read(8205).disclosure!;
    expect(startingDisclosure(d)).toEqual({ rows: ['rent'], fields: ['kind', 'amount'], metadata: ['entity'], recipients: [], oracle: '', decision: '', reviewerRoles: [], publisherRoles: [], allowPreparerReview: false, effectiveFrom: '' });
  });
  it('offers rows only from row_keys, as key text; a staff name or pay in a row object is never read', () => {
    const d = read(8206).disclosure!;
    expect(disclosureRows(d)).toEqual(['rent', 'payroll-run-nov']);
    expect(JSON.stringify(disclosureRows(d))).not.toMatch(/Ngozi|850000/);
    expect(startingDisclosure({ ...d, selected_rows: ['rent', 'not-offered'] }).rows).toEqual(['rent']);
  });
  it('each missing input keeps Send off', () => {
    expect(disclosureHeld(full())).toBeNull();
    const without: Partial<DisclosureState>[] = [{ rows: [] }, { fields: [] }, { recipients: [] }, { oracle: '' }, { decision: '' }, { reviewerRoles: [] }, { publisherRoles: [] }, { effectiveFrom: '' }, { effectiveFrom: 'soon' }];
    for (const patch of without) expect(disclosureHeld({ ...full(), ...patch }), JSON.stringify(patch)).toBeTruthy();
    expect(disclosureHeld({ ...full(), metadata: [] })).toBeNull();
  });
  it('the body matches the contract, with base_configuration from the read and the typed time as an ISO date-time', () => {
    const f = read(8205);
    expect(showsDisclosure(f)).toBe(true);
    expect(showsDisclosure({ ...f, run_id: null })).toBe(false);
    expect(showsDisclosure(read(8201))).toBe(false);
    const body = byId(f, IDS.disclosure).body(disclosureInputs(full()));
    expect(body).toEqual({
      expected_revision: 7, case_revision: 12, run_id: 41, base_configuration: 9, rows: ['rent'], fields: ['kind'], metadata: [], recipients: [3],
      reviewer_roles: ['Finance'], publisher_roles: ['Finance'], allow_preparer_review: false, oracle: 14, decision: 15, effective_from: effectiveIso('2026-11-30T09:00'),
    });
    expect(effectiveIso('')).toBeNull();
    expect(effectiveIso('nonsense')).toBeNull();
  });
});

describe('recovery (AC19 to AC22)', () => {
  it('Record needs a file for delivered and not delivered, and none for unknown; nothing chosen is off', () => {
    const file = new File(['x'], 'proof.pdf');
    expect(observeHeld({ outcome: '', proof: null })).toBeTruthy();
    expect(observeHeld({ outcome: 'delivered', proof: null })).toBeTruthy();
    expect(observeHeld({ outcome: 'delivered', proof: file })).toBeNull();
    expect(observeHeld({ outcome: 'not_delivered', proof: null })).toBeNull();
    expect(observeHeld({ outcome: 'unknown', proof: null })).toBeNull();
  });
  it('the observation is multipart with job_id, outcome, the tokens and the file as `proof`; no file means no proof part', () => {
    const f = read(8207);
    const c = byId(f, IDS.observe);
    expect(c.contentType).toBe('multipart/form-data');
    expect(c.url).toBe('/api/v1/work/8201/forecast/observations');
    const withFile = toFormData(c.body(observeInputs({ jobId: 2, outcome: 'delivered', proof: new File(['x'], 'proof.pdf') })));
    expect([...withFile.keys()].sort()).toEqual(['case_revision', 'expected_revision', 'job_id', 'outcome', 'proof']);
    expect(withFile.get('job_id')).toBe('2');
    expect((withFile.get('proof') as File).name).toBe('proof.pdf');
    const none = toFormData(c.body(observeInputs({ jobId: 2, outcome: 'unknown', proof: null })));
    expect(none.has('proof')).toBe(false);
  });
  it('checks retry and cancel independently on held jobs without an observation', () => {
    const f = read(8207);
    const held = { ...f.jobs[0], status: 'held' };
    expect(operateHeld(f, { ...held, can_retry: false }, 'retry')).toBeTruthy();
    expect(operateHeld(f, { ...held, can_operate: false }, 'cancel')).toBeTruthy();
    expect(operateHeld(f, { ...held, can_operate: false }, 'retry')).toBeNull();
    expect(operateHeld(f, { ...held, can_retry: false }, 'cancel')).toBeNull();
    expect(observableJobs({ ...f, jobs: [held] })).toEqual([]);
  });
  it('retry and cancel are off until something is recorded, retry is off after delivered, and each follows the job', () => {
    const none = read(8207);
    expect(operateHeld(none, none.jobs[0], 'retry')).toBe('Record what happened first.');
    expect(operateHeld(none, none.jobs[0], 'cancel')).toBe('Record what happened first.');
    const unknown = read(8208);
    expect(operateHeld(unknown, unknown.jobs[0], 'retry')).toBeNull();
    expect(operateHeld(unknown, unknown.jobs[0], 'cancel')).toBeNull();
    const delivered = read(8210);
    expect(operateHeld(delivered, delivered.jobs[0], 'retry')).toBe('It was recorded as delivered.');
    expect(operateHeld(delivered, delivered.jobs[0], 'cancel')).toBeNull();
    const four = read(8209);
    expect(four.jobs.map((j) => [operateHeld(four, j, 'retry') === null, operateHeld(four, j, 'cancel') === null])).toEqual([[false, true], [true, false], [false, false], [true, true]]);
  });
  it('operate sends the job, the operation and the reason on the lifecycle route', () => {
    const c = byId(read(8208), IDS.operate);
    expect(c.url).toBe('/api/v1/work/8201/forecast/lifecycle');
    expect(c.body(operateInputs({ jobId: 2, operation: 'retry', reason: 'checked' }))).toEqual({ action: 'operate', expected_revision: 7, case_revision: 12, job_id: 2, operation: 'retry', reason: 'checked' });
    expect(c.body(operateInputs({ jobId: 2, operation: 'cancel', reason: 'stop' })).operation).toBe('cancel');
  });
  it('record forms are drawn for a job not finished, or for every job while the outcome is unknown', () => {
    expect(observableJobs(read(8207)).map((j) => j.id)).toEqual([2]);
    expect(observableJobs(read(8201))).toEqual([]);
    expect(observableJobs({ ...read(8207), jobs: [{ ...read(8207).jobs[0], status: 'delivered' }] })).toEqual([]);
    expect(observableJobs({ ...read(8208), jobs: [{ ...read(8208).jobs[0], status: 'delivered' }] })).toHaveLength(1);
  });
  it('no restart, withdraw or post command exists', () => {
    for (const id of [8201, 8205, 8207, 8208, 8210]) expect(forecastCommands(read(id), ctx).map((c) => c.id).join()).not.toMatch(/restart|withdraw|post/);
  });
});

describe('evidence (AC2)', () => {
  it('lists only rows that carry an evidence id, once each, labelled by time, station and status', () => {
    const rows = [
      { at: '2026-11-18T10:00:00Z', station: 'Bank statement', status: 'filed', evidence_id: 88 },
      { at: '2026-11-19T10:00:00Z', station: 'No file', status: 'filed', evidence_id: null },
      { at: '2026-11-19T11:00:00Z', station: 'No id', status: 'filed' },
      { at: '2026-11-20T10:00:00Z', station: 'Again', status: 'filed', evidence_id: 88 },
    ];
    const choices = evidenceChoices(rows);
    expect(choices.map((c) => c.id)).toEqual([88]);
    expect(choices[0].label).toMatch(/Bank statement · filed/);
    expect(choices[0].label).not.toBe('88');
    expect(evidenceChoices([])).toEqual([]);
  });
});
