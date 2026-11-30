// F-110B: the payroll run's decisions and follow-up (SCR-59 part 2) in the live shapes of contract 1.25: the publish, successor and
// restart operations, corrections (finance-payroll/v1), the recipient's aggregate receipt, and the two reads the replace picker uses.
// Integer ids 9401 to 9414 only; every other id falls through. Sample data, fictional names, no business rules.
// 9401 input review (no review evidence); 9402 match complete with unmatched rows (Ask HR); 9403 match with a null unmatched count;
// 9404 aggregate complete, not published; 9405 published; 9406 publish refused 422 (small group); 9407 409 on the first write; 9408 withdrawn,
// restart offered; 9409 withdrawn, no restart; 9410 recipient who can acknowledge; 9411 already acknowledged; 9412 effect_uncertain; 9413 review served (API 1.27: two input subjects and two proofs);
// 9414 published, follow-up needed, withdrawal served (one publication, two proofs). 9401 and 9405 leave `review` and `withdrawal` absent (held).
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): a status number answers every route here with it; w403, w403csrf, w409,
// w422, w429, w503, w500 answer only the writes; wdrop (the write ran, the answer is lost).
import { workLive } from './work-live.mjs';

export const PAYROLL_FOLLOWUP_PATH = /^\/api\/v1\/work\/(94(?:0[1-9]|1[0-4]))(\/history|\/payroll-operations|\/payroll-recovery|\/reviews|\/corrections|\/aggregate-receipt)?$/;
export const PAYROLL_FOLLOWUP_PROJECT_PATH = /^\/api\/v1\/projects\/(?:00000000-0000-4000-8000-0000000094|P-94)(0[1-9]|1[0-4])\/payroll\/(requests|requests\/\d+\/inputs|requests\/\d+\/start-choices|(?:input|run)\/\d+\/working-rows|reports\/\d+)$/;

const NOW = '2026-11-28T09:00:00Z';
const CASE = (id) => `00000000-0000-4000-8000-0000000094${String(id - 9400).padStart(2, '0')}`;
const BODIES = {
  401: { code: 'not_signed_in', message: 'Sign in to continue.' },
  403: { code: 'forbidden', message: 'Your role does not allow this.' },
  404: { code: 'not_found', message: 'This record is unavailable.' },
  409: { code: 'stale_version', message: 'Someone changed this since you opened it.' },
  429: { code: 'rate_limited', message: 'Too many requests.' },
  503: { code: 'unavailable', message: 'A dependency is unavailable.' },
};
const CSRF_FAILED = { code: 'csrf_failed', message: 'Your session check failed. Reload and try again.' };
const SCENARIO = {
  w403: [403, { code: 'forbidden', message: 'Only the payroll operator can do this.' }],
  w403csrf: [403, CSRF_FAILED],
  w409: [409, BODIES[409]],
  w422: [422, { code: 'invalid', message: 'The request was not accepted.', fields: [{ name: 'action', message: 'That cannot be done yet.' }] }],
  w429: [429, BODIES[429]],
  w503: [503, BODIES[503]],
  w500: [500, { code: 'server_error', message: 'Something broke.' }],
};

const run = (id, kind, status, codes, counts) => ({ id, kind, status, codes, counts });
const COMBINE = run(401, 'combine', 'complete', [], { total: 140, held: 2, conflict: 0, matched: null, unmatched: null });
const MATCH = run(402, 'match', 'complete', [], { total: 139, held: 2, conflict: 1, matched: 136, unmatched: 2 });
const MATCH_NULL = run(402, 'match', 'complete', [], { total: 139, held: 2, conflict: 0, matched: null, unmatched: null });
const AGGREGATE = run(403, 'aggregate', 'complete', [], { total: 139, held: 2, conflict: 1, matched: 136, unmatched: 2 });
const HR = { snapshot_id: 303, receipt_id: 9, can_acknowledge: false, proofs: [] };
const base = (extra) => ({ stage: 'input_review', finding: 'Both provider files are in. Combine them next.', publication_id: null, working: [], hr_receipt: null, ...extra });
const PUBLISHED = { stage: 'receipts', finding: 'Totals are published. Waiting for receipts.', working: [COMBINE, MATCH, AGGREGATE], hr_receipt: HR, publication_id: 501 };
const REVIEW_PROOFS = [{ id: 9801, version: 1, kind: 'payroll_review' }, { id: 9802, version: 2, kind: 'payroll_review' }];
const START = {
  9401: { state: 'action_needed', label: 'Action needed', ops: base({}) },
  9402: { state: 'action_needed', label: 'Action needed', ops: base({ stage: 'match_review', finding: 'The match is ready to review.', working: [COMBINE, MATCH], hr_receipt: HR }) },
  9403: { state: 'action_needed', label: 'Action needed', ops: base({ stage: 'match_review', finding: 'The match is ready to review.', working: [COMBINE, MATCH_NULL], hr_receipt: HR }) },
  9404: { state: 'action_needed', label: 'Action needed', ops: base({ stage: 'aggregated', finding: 'The totals are ready to publish.', working: [COMBINE, MATCH, AGGREGATE], hr_receipt: HR }) },
  9405: { state: 'waiting', label: 'Waiting', ops: base(PUBLISHED) },
  9406: { state: 'action_needed', label: 'Action needed', ops: base({ stage: 'aggregated', finding: 'The totals are ready to publish.', working: [COMBINE, MATCH, AGGREGATE], hr_receipt: HR }) },
  9407: { state: 'action_needed', label: 'Action needed', ops: base({ stage: 'aggregated', finding: 'The totals are ready to publish.', working: [COMBINE, MATCH, AGGREGATE], hr_receipt: HR }) },
  9408: { state: 'cancelled', label: 'Cancelled', ops: base({ stage: 'withdrawn', finding: 'The published totals were withdrawn.', working: [COMBINE, MATCH, AGGREGATE], hr_receipt: HR }) },
  9409: { state: 'cancelled', label: 'Cancelled', ops: base({ stage: 'withdrawn', finding: 'The published totals were withdrawn.', working: [COMBINE, MATCH, AGGREGATE], hr_receipt: HR }) },
  9410: { state: 'waiting', label: 'Waiting', ops: base(PUBLISHED) },
  9411: { state: 'waiting', label: 'Waiting', ops: base(PUBLISHED) },
  9413: { state: 'action_needed', label: 'Action needed', ops: base({ review: { subjects: [{ subject: 'input', subject_id: 94131, kind: 'input', verdicts: ['approve', 'return'] }, { subject: 'input', subject_id: 94132, kind: 'input', verdicts: ['approve', 'return'] }], proofs: REVIEW_PROOFS } }) },
  9414: { state: 'followup_needed', label: 'Follow-up needed', ops: base({ ...PUBLISHED, withdrawal: { publication_id: 501, proofs: REVIEW_PROOFS } }) },
  9412: { state: 'effect_uncertain', label: 'Effect uncertain', ops: base({ stage: 'aggregated', finding: 'The publication may not have finished.', working: [COMBINE, MATCH, AGGREGATE], hr_receipt: HR }) },
};
const REPORT = { id: 501, version: 1, period: '2026-10', entity: 'PSL', currency: 'NGN', by_business_unit: { Delivery: '61400000.00', Design: '19800000.00', Finance: '8100000.00', Other: '9900000.00' }, eligible_total: '99200000.00', receipt_id: null, can_acknowledge: false, revision: 3 };
const REQUESTS = [
  { id: 71, reference: 'PAY-2026-10', version: 1, period: '2026-10', currency: 'NGN', providers: ['SeamlessHR', 'Pension provider'] },
  { id: 72, reference: 'PAY-2026-09', version: 1, period: '2026-09', currency: 'NGN', providers: ['SeamlessHR', 'Pension provider'] },
];
const PREVIOUS = { publication: 501, version: 1, withdrawn_at: '2026-11-16T09:00:00Z', receipt_id: 9, received_at: '2026-11-14T10:00:00Z' };

let live = {};
let conflicted = new Set();
let keys = new Set();
export const resetPayrollFollowup = () => {
  live = {};
  conflicted = new Set();
  keys = new Set();
};
const current = (id) => live[id] ?? { state: START[id].state, label: START[id].label, revision: 8, caseRevision: 41, acknowledged: id === 9411, ops: { ...START[id].ops, selected: { input_ids: [id * 10 + 1, id * 10 + 2], hr_snapshot_id: 303 }, request_id: 71 } };

const item = (id) => {
  const c = current(id);
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4101'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  return {
    ...template,
    id,
    case_id: CASE(id),
    title: 'Payroll run for October',
    line: 'finance-payroll/v1',
    state: c.state,
    status_label: c.label,
    reference: 'PAY-2026-10',
    output_url: null,
    tracking_url: null,
    agent: null,
    verified_at: null,
    updated_at: `${NOW.slice(0, 17)}${String(c.revision).padStart(2, '0')}Z`,
    django_url: `/work/${id}/`,
    api_url: `/api/v1/work/${id}`,
    revision: c.revision,
    case_revision: c.caseRevision,
    actions: [],
    available_control: [],
    current_activity: null,
    tasks: [],
    panels: [
      { key: 'payroll-operations', url: `/api/v1/work/${id}/payroll-operations`, contract_path: '/api/v1/work/{work_id}/payroll-operations' },
      { key: 'payroll-recovery', url: `/api/v1/work/${id}/payroll-recovery`, contract_path: '/api/v1/work/{work_id}/payroll-recovery' },
    ],
  };
};
const operations = (id) => {
  const c = current(id);
  return { expected_revision: c.revision, case_revision: c.caseRevision, ...c.ops };
};
const restartOf = (id) => {
  const c = current(id);
  return id === 9408 && c.state === 'cancelled' ? { expected_revision: c.revision, case_revision: c.caseRevision, request_id: 71, selected: c.ops.selected, configuration_id: 5 } : null;
};

const int = (v) => Number.isInteger(v) && v >= 1;
const text = (v, max) => typeof v === 'string' && v.trim() !== '' && v.length <= max;
const inputsOk = (v) => v && Object.keys(v).sort().join() === 'hr_snapshot_id,input_ids' && Array.isArray(v.input_ids) && v.input_ids.length === 2 && v.input_ids.every(int) && v.input_ids[0] !== v.input_ids[1] && (v.hr_snapshot_id === null || int(v.hr_snapshot_id));
const exact = (b, want) => Object.keys(b).length === want.length && want.every((k) => k in b);
const refused = (field) => [400, { code: 'bad_request', message: 'We could not read that request.', fields: [{ name: field, message: 'This field is missing or not accepted.' }] }];
const KEYS = {
  publish: ['action', 'expected_revision', 'case_revision'],
  withdraw: ['action', 'expected_revision', 'case_revision', 'publication_id', 'evidence_id', 'reason'],
  successor: ['action', 'expected_revision', 'case_revision', 'publication_id', 'request_id', 'inputs', 'reason'],
  restart: ['action', 'expected_revision', 'case_revision', 'request_id', 'inputs', 'configuration_id', 'instruction_key', 'reason'],
};

/** A problem with an operations body (a field name), or null. */
function operationProblem(b) {
  const want = KEYS[b.action];
  if (!want || !exact(b, want)) return want ? (Object.keys(b).find((k) => !want.includes(k)) ?? want.find((k) => !(k in b))) : 'action';
  if (!int(b.expected_revision)) return 'expected_revision';
  if (!int(b.case_revision)) return 'case_revision';
  if ('publication_id' in b && !int(b.publication_id)) return 'publication_id';
  if ('evidence_id' in b && !int(b.evidence_id)) return 'evidence_id';
  if ('request_id' in b && !int(b.request_id)) return 'request_id';
  if ('inputs' in b && !inputsOk(b.inputs)) return 'inputs';
  if ('configuration_id' in b && !int(b.configuration_id)) return 'configuration_id';
  if ('instruction_key' in b && !/^restart-[A-Za-z0-9][A-Za-z0-9_.:-]{0,91}$/.test(String(b.instruction_key))) return 'instruction_key';
  if ('reason' in b && !text(b.reason, 2000)) return 'reason';
  return null;
}
function correctionProblem(b) {
  if (!exact(b, ['expected_revision', 'case_revision', 'line', 'reason', 'source'])) return Object.keys(b).find((k) => !['expected_revision', 'case_revision', 'line', 'reason', 'source'].includes(k)) ?? 'source';
  if (!int(b.expected_revision)) return 'expected_revision';
  if (!int(b.case_revision)) return 'case_revision';
  if (b.line !== 'finance-payroll/v1') return 'line';
  if (!text(b.reason, 2000)) return 'reason';
  if (!b.source || !exact(b.source, ['request_id', 'inputs']) || !int(b.source.request_id) || !inputsOk(b.source.inputs)) return 'source';
  return null;
}

function write(id, part, scenario, csrfOk, rawBytes) {
  if (!csrfOk) return [403, CSRF_FAILED];
  const c = current(id);
  let body;
  try {
    body = JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return [400, { code: 'bad_request', message: 'We could not read that request.' }];
  }
  if (part === '/aggregate-receipt') {
    if (!exact(body, ['publication_id']) || !int(body.publication_id)) return refused('publication_id');
    if (SCENARIO[scenario]) return SCENARIO[scenario];
    if (c.ops.publication_id !== body.publication_id) return [409, BODIES[409]];
    live[id] = { ...c, acknowledged: true, revision: c.revision + 1 };
    if (scenario === 'wdrop') return ['drop'];
    return [200, { receipt_id: 9, publication_id: body.publication_id }];
  }
  if (part === '/reviews') {
    const want = ['kind', 'expected_revision', 'case_revision', 'subject', 'subject_id', 'verdict', 'operation_key', 'evidence_id', 'note'];
    if (!exact(body, want)) return refused(Object.keys(body).find((k) => !want.includes(k)) ?? want.find((k) => !(k in body)));
    if (body.kind !== 'payroll' || !['input', 'run'].includes(body.subject) || !int(body.subject_id) || !int(body.evidence_id) || typeof body.operation_key !== 'string' || typeof body.note !== 'string') return refused('subject');
    if (SCENARIO[scenario]) return SCENARIO[scenario];
    if (body.expected_revision !== c.revision || body.case_revision !== c.caseRevision) return [409, BODIES[409]];
    const served = c.ops.review;
    const subject = served?.subjects.find((x) => x.subject === body.subject && x.subject_id === body.subject_id);
    if (!subject || !subject.verdicts.includes(body.verdict)) return [422, { code: 'invalid', message: 'That decision is not offered.', fields: [{ name: 'verdict', message: 'That decision is not offered.' }] }];
    if (!served.proofs.some((x) => x.id === body.evidence_id)) return [422, { code: 'invalid', message: 'Choose a listed proof.', fields: [{ name: 'evidence_id', message: 'Choose a listed proof.' }] }];
    const verdicts = body.verdict === 'approve' ? ['return', 'revoke'] : ['approve', 'return'];
    const ops = { ...c.ops, review: { ...served, subjects: served.subjects.map((x) => (x === subject ? { ...x, verdicts } : x)) } };
    live[id] = { ...c, ops, revision: c.revision + 1, caseRevision: c.caseRevision + 1 };
    if (scenario === 'wdrop') return ['drop'];
    return [200, { work_id: id, state: c.state, revision: c.revision + 1, review_id: 9600 + c.revision }];
  }
  const bad = part === '/corrections' ? correctionProblem(body) : operationProblem(body);
  if (bad) return refused(bad);
  if (SCENARIO[scenario]) return SCENARIO[scenario];
  if (id === 9407 && !conflicted.has(id)) {
    conflicted.add(id);
    live[id] = { ...c, revision: c.revision + 1, caseRevision: c.caseRevision + 1 };
    return [409, BODIES[409]];
  }
  if (id === 9406) return [422, { code: 'invalid', message: 'A group is too small to publish.', fields: [{ name: 'action', message: 'Held until the group is large enough.' }] }];
  if (part !== '/corrections' && body.action === 'restart') {
    const r = restartOf(id);
    if (!r || body.expected_revision !== r.expected_revision || body.case_revision !== r.case_revision) return [409, BODIES[409]];
    if (keys.has(body.instruction_key)) return [409, BODIES[409]];
    keys.add(body.instruction_key);
  } else if (body.expected_revision !== c.revision || body.case_revision !== c.caseRevision) return [409, BODIES[409]];
  const ops = { ...c.ops };
  const after = { ...c, revision: c.revision + 1, caseRevision: c.caseRevision + 1, ops, state: 'action_needed', label: 'Action needed' };
  if (part === '/corrections') {
    ops.finding = 'HR was asked to correct the inputs.';
  } else if (body.action === 'publish') {
    if (ops.publication_id !== null || !ops.working.some((w) => w.kind === 'aggregate' && w.status === 'complete')) return [422, { code: 'invalid', message: 'There is nothing to publish.', fields: [] }];
    Object.assign(ops, PUBLISHED);
    after.state = 'waiting';
    after.label = 'Waiting';
  } else if (body.action === 'withdraw') {
    if (c.ops.withdrawal !== undefined && !c.ops.withdrawal.proofs.some((x) => x.id === body.evidence_id)) return [422, { code: 'invalid', message: 'Choose a listed proof.', fields: [{ name: 'evidence_id', message: 'Choose a listed proof.' }] }];
    Object.assign(ops, { publication_id: null, stage: 'withdrawn', finding: 'The published totals were withdrawn.', withdrawal: null });
    after.state = 'cancelled';
    after.label = 'Cancelled';
  } else {
    Object.assign(ops, { publication_id: null, working: [], stage: 'input_review', finding: 'A new run starts from its inputs.', selected: body.inputs ? { input_ids: body.inputs.input_ids, hr_snapshot_id: body.inputs.hr_snapshot_id } : ops.selected });
  }
  live[id] = after;
  if (scenario === 'wdrop') return ['drop'];
  return [200, { work_id: id, state: after.state, revision: after.revision, record_id: 9500 + after.revision }];
}

function projectRead(id, tail) {
  const c = current(id);
  let m;
  if (tail === 'requests') return [200, { revision: 3, items: REQUESTS, next_page: null }];
  if ((m = /^requests\/(\d+)\/start-choices$/.exec(tail))) {
    const req = REQUESTS.find((r) => r.id === Number(m[1]));
    if (!req) return [404, BODIES[404]];
    return [200, { case_revision: c.caseRevision, request: req, inputs: [{ id: req.id * 10 + 1, provider: 'SeamlessHR', version: 1 }, { id: req.id * 10 + 2, provider: 'Pension provider', version: 1 }], hr_snapshots: [{ id: 303, captured_at: NOW, period: req.period }] }];
  }
  if ((m = /^requests\/(\d+)\/inputs$/.exec(tail))) {
    const ids = c.ops.selected.input_ids;
    const providers = ['SeamlessHR', 'Pension provider'];
    return [200, { revision: 3, request: { id: Number(m[1]), reference: 'PAY-2026-10', version: 1, period: '2026-10', currency: 'NGN', providers }, provider_options: [], inputs: ids.map((n, i) => ({ id: n, provider: providers[i], version: 1, accepted: true, status: 'complete', codes: [], created_at: NOW, replaces_input_id: null, findings: [] })), next_page: null }];
  }
  if (/^(input|run)\/\d+\/working-rows$/.test(tail)) return [200, { record_id: 1, currency: 'NGN', period: '2026-10', status: 'all', rows: [], total: 139, ready: 139, held: 0, next_page: null }];
  if ((m = /^reports\/(\d+)$/.exec(tail))) {
    if (Number(m[1]) !== c.ops.publication_id) return [404, BODIES[404]];
    const can = id === 9410 && !c.acknowledged;
    return [200, { ...REPORT, receipt_id: c.acknowledged ? 9 : null, can_acknowledge: can }];
  }
  return [404, BODIES[404]];
}

/** One payroll publish read or write. `scenario` is the cookie or header value. */
export function payrollFollowupLive({ method, url, scenario, csrfOk, persona, rawBytes }) {
  const status = Number(scenario);
  if (BODIES[status]) return [status, BODIES[status]];
  const project = PAYROLL_FOLLOWUP_PROJECT_PATH.exec(url.pathname);
  if (project) {
    if (persona === 'none') return [404, BODIES[404]];
    if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
    return projectRead(9400 + Number(project[1]), project[2]);
  }
  const found = PAYROLL_FOLLOWUP_PATH.exec(url.pathname);
  const id = Number(found[1]);
  if (persona === 'none') return [404, BODIES[404]];
  const part = found[2] ?? '';
  if (method === 'post') return ['/payroll-operations', '/reviews', '/corrections', '/aggregate-receipt'].includes(part) ? write(id, part, scenario, csrfOk, rawBytes) : [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (part === '') return [200, item(id)];
  if (part === '/history') return [200, { items: [], as_of: NOW, next_before: null }];
  if (part === '/payroll-recovery') return [200, { work_id: id, restart: restartOf(id), previous_receipt: id === 9408 || id === 9409 ? PREVIOUS : null }];
  if (part === '/payroll-operations') return [200, operations(id)];
  return [405, { code: 'method_not_allowed', message: 'Write only.' }];
}
