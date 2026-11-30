// F-110: the payroll run (SCR-59 part 1) in the live shapes of contract 1.24+: GET /work/{id}, /history, GET and POST
// /work/{id}/payroll-operations, GET /work/{id}/payroll-recovery, and the project reads behind them (request inputs, working-rows,
// reports). Integer ids 7801 to 7816 only; every other id falls through. Sample data, fictional names, no business rules.
// 7801 input review; 7802 combined; 7803 match held, HR snapshot unconfirmed (one proof); 7804 match complete; 7805 published, waiting;
// 7806 verified; 7807 cancelled after publishing (earlier receipt); 7808 null counts; 7809 the run read answers 404 for any caller; 7810 403 (no payroll
// grant); 7811 409 on the first write, then works; 7812 effect_uncertain; 7813 as 7803 with two proofs; 7814 report 403; 7815 one input's
// rows 403; 7816 the inputs read fails (500).
// The row read carries staff names and pay in the live API; this mock answers it with `rows: []` and the three counts only.
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): a status number answers every route here with it; w403, w403csrf,
// w409, w422, w429, w503, w500 answer only the writes; wdrop (the write ran, the answer is lost) and wdrop0 (nothing ran).
import { workLive } from './work-live.mjs';

export const PAYROLL_PATH = /^\/api\/v1\/work\/(78(?:0\d|1[0-6]))(\/history|\/payroll-operations|\/payroll-recovery)?$/;
// the server rewrites a project's uuid to its P-nnnn form before routing (projects.mjs), so both forms are accepted
export const PAYROLL_PROJECT_PATH = /^\/api\/v1\/projects\/(?:00000000-0000-4000-8000-0000000078|P-78)(0\d|1[0-6])\/payroll\/(requests\/\d+\/inputs|(?:input|run)\/\d+\/working-rows|reports\/\d+)$/;

const NOW = '2026-11-28T09:00:00Z';
const CASE = (id) => `00000000-0000-4000-8000-0000000078${String(id - 7800).padStart(2, '0')}`;
const BODIES = {
  400: { code: 'bad_request', message: 'We could not read that request.' },
  401: { code: 'not_signed_in', message: 'Sign in to continue.' },
  403: { code: 'forbidden', message: 'Your role does not allow this.' },
  404: { code: 'not_found', message: 'This record is unavailable.' },
  409: { code: 'stale_version', message: 'Someone changed this since you opened it.' },
  422: { code: 'invalid', message: 'The request was not accepted.', fields: [{ name: 'stage', message: 'That station cannot run yet.' }] },
  429: { code: 'rate_limited', message: 'Too many requests.' },
  503: { code: 'unavailable', message: 'A dependency is unavailable.' },
};
const CSRF_FAILED = { code: 'csrf_failed', message: 'Your session check failed. Reload and try again.' };
const SCENARIO = {
  w403: [403, { code: 'forbidden', message: 'Only the payroll operator can do this.' }],
  w403csrf: [403, CSRF_FAILED],
  w409: [409, BODIES[409]],
  w422: [422, BODIES[422]],
  w429: [429, BODIES[429]],
  w503: [503, BODIES[503]],
  w500: [500, { code: 'server_error', message: 'Something broke.' }],
};

const run = (id, kind, status, codes, counts) => ({ id, kind, status, codes, counts });
const COMBINE = run(401, 'combine', 'complete', [], { total: 140, held: 2, conflict: 0, matched: null, unmatched: null });
const MATCH_HELD = run(402, 'match', 'held', ['hr_receipt_missing'], null);
const MATCH_DONE = run(402, 'match', 'complete', [], { total: 139, held: 2, conflict: 1, matched: 136, unmatched: 2 });
const AGGREGATE = run(403, 'aggregate', 'complete', [], { total: 139, held: 2, conflict: 1, matched: 136, unmatched: 2 });
const PROOF = { id: 77, version: 1, kind: 'hr_snapshot_receipt' };
const HR = (receipt, proofs = [PROOF], can = true) => ({ snapshot_id: 303, receipt_id: receipt, can_acknowledge: can, proofs });

const base = (extra) => ({ stage: 'input_review', finding: 'Both provider files are in. Combine them next.', publication_id: null, working: [], hr_receipt: null, ...extra });
const START = {
  7801: { state: 'action_needed', label: 'Action needed', ops: base({}) },
  7802: { state: 'action_needed', label: 'Action needed', ops: base({ stage: 'combined', finding: 'The two files are combined.', working: [COMBINE] }) },
  7803: { state: 'action_needed', label: 'Action needed', ops: base({ stage: 'match', finding: 'Matching is held.', working: [COMBINE, MATCH_HELD], hr_receipt: HR(null) }) },
  7804: { state: 'action_needed', label: 'Action needed', ops: base({ stage: 'match_review', finding: 'The match is ready to review.', working: [COMBINE, MATCH_DONE], hr_receipt: HR(9) }) },
  7805: { state: 'waiting', label: 'Waiting', ops: base({ stage: 'receipts', finding: 'Totals are published. Waiting for receipts.', working: [COMBINE, MATCH_DONE, AGGREGATE], hr_receipt: HR(9), publication_id: 501 }) },
  7806: { state: 'verified', label: 'Verified', ops: base({ stage: 'received', finding: 'Every receipt is in.', working: [COMBINE, MATCH_DONE, AGGREGATE], hr_receipt: HR(9), publication_id: 501 }) },
  7807: { state: 'cancelled', label: 'Cancelled', ops: base({ stage: 'withdrawn', finding: 'The published totals were withdrawn.', working: [COMBINE, MATCH_DONE, AGGREGATE], hr_receipt: HR(9) }) },
  7808: { state: 'action_needed', label: 'Action needed', ops: base({ stage: 'combined', finding: 'The combined set has no counts yet.', working: [run(401, 'combine', 'complete', [], null), run(402, 'match', 'complete', [], { total: 139, held: 2, conflict: 1, matched: null, unmatched: null })], hr_receipt: HR(9) }) },
  7809: { state: 'action_needed', label: 'Action needed', ops: base({}) },
  7810: { state: 'action_needed', label: 'Action needed', ops: base({}) },
  7811: { state: 'action_needed', label: 'Action needed', ops: base({}) },
  7812: { state: 'effect_uncertain', label: 'Effect uncertain', ops: base({ stage: 'combine', finding: 'The combine may not have finished.', working: [] }) },
  7813: { state: 'action_needed', label: 'Action needed', ops: base({ stage: 'match', finding: 'Matching is held.', working: [COMBINE, MATCH_HELD], hr_receipt: HR(null, [PROOF, { id: 78, version: 2, kind: 'hr_snapshot_receipt' }]) }) },
  7814: { state: 'waiting', label: 'Waiting', ops: base({ stage: 'receipts', finding: 'Totals are published.', working: [COMBINE, MATCH_DONE, AGGREGATE], hr_receipt: HR(9), publication_id: 501 }) },
  7815: { state: 'action_needed', label: 'Action needed', ops: base({}) },
  7816: { state: 'action_needed', label: 'Action needed', ops: base({}) },
};
const REPORT = { id: 501, version: 1, period: '2026-10', entity: 'PSL', currency: 'NGN', by_business_unit: { Delivery: '61400000.00', Design: '19800000.00', Finance: '8100000.00', Other: '9900000.00' }, eligible_total: '99200000.00', receipt_id: null, can_acknowledge: false, revision: 3 };
const INPUTS = [
  { provider: 'SeamlessHR', version: 1, accepted: false, status: 'held', codes: ['rows_held'], total: 142, held: 2 },
  { provider: 'Pension provider', version: 1, accepted: true, status: 'complete', codes: [], total: 139, held: 0 },
];
const PREVIOUS = { publication: 501, version: 1, withdrawn_at: '2026-11-16T09:00:00Z', receipt_id: 9, received_at: '2026-11-14T10:00:00Z' };

let live = {};
let conflicted = new Set();
export const resetPayrollRun = () => {
  live = {};
  conflicted = new Set();
};
const current = (id) => live[id] ?? { state: START[id].state, label: START[id].label, revision: 8, caseRevision: 41, ops: { ...START[id].ops, selected: { input_ids: [id * 10 + 1, id * 10 + 2], hr_snapshot_id: 303 }, request_id: id } };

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
    verified_at: c.state === 'verified' ? '2026-11-27T10:20:00Z' : null,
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

const int = (v) => Number.isInteger(v) && v >= 1;
const refused = (field) => [400, { code: 'bad_request', message: 'We could not read that request.', fields: [{ name: field, message: 'This field is missing or not accepted.' }] }];
const invalid = (field, message) => [422, { code: 'invalid', message, fields: [{ name: field, message }] }];
const KEYS = { working: ['action', 'expected_revision', 'case_revision', 'stage'], receive_hr: ['action', 'expected_revision', 'case_revision', 'snapshot_id', 'evidence_id'] };

/** A problem with the body (a field name), or null: the contract's exact keys and types. */
function problem(b) {
  const keys = Object.keys(b);
  const want = KEYS[b.action];
  if (!want) return 'action';
  if (keys.length !== want.length || !want.every((k) => k in b)) return keys.find((k) => !want.includes(k)) ?? want.find((k) => !(k in b));
  if (!int(b.expected_revision)) return 'expected_revision';
  if (!int(b.case_revision)) return 'case_revision';
  if (b.action === 'working') return ['combine', 'match', 'aggregate'].includes(b.stage) ? null : 'stage';
  if (!int(b.snapshot_id)) return 'snapshot_id';
  return int(b.evidence_id) ? null : 'evidence_id';
}

function write(id, scenario, csrfOk, rawBytes) {
  if (!csrfOk) return [403, CSRF_FAILED];
  const c = current(id);
  let body;
  try {
    body = JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return [400, BODIES[400]];
  }
  const bad = problem(body);
  if (bad) return refused(bad);
  if (scenario === 'wdrop0') return ['drop'];
  if (SCENARIO[scenario]) return SCENARIO[scenario];
  // 7811: someone else changes the run first, so the first press is stale; the re-read has the new revisions
  if (id === 7811 && !conflicted.has(id)) {
    conflicted.add(id);
    live[id] = { ...c, revision: c.revision + 1, caseRevision: c.caseRevision + 1 };
    return [409, BODIES[409]];
  }
  if (body.expected_revision !== c.revision || body.case_revision !== c.caseRevision) return [409, BODIES[409]];
  const ops = { ...c.ops, working: [...c.ops.working] };
  const after = { ...c, revision: c.revision + 1, caseRevision: c.caseRevision + 1, ops, state: 'action_needed', label: 'Action needed' };
  if (body.action === 'working') {
    const next = ['combine', 'match', 'aggregate'].find((k) => !ops.working.some((w) => w.kind === k && w.status === 'complete'));
    if (body.stage !== next) return invalid('stage', 'That station cannot run yet.');
    if (body.stage === 'match' && ops.hr_receipt && ops.hr_receipt.receipt_id === null) return invalid('stage', 'Matching needs the HR staff snapshot receipt first.');
    const done = { combine: COMBINE, match: MATCH_DONE, aggregate: AGGREGATE }[body.stage];
    ops.working = [...ops.working.filter((w) => w.kind !== body.stage), done];
    ops.stage = `${body.stage}d`;
    ops.finding = `The ${body.stage} step finished.`;
  } else {
    if (!ops.hr_receipt || body.snapshot_id !== ops.hr_receipt.snapshot_id) return invalid('snapshot_id', 'That is not your HR staff snapshot.');
    if (!ops.hr_receipt.proofs.some((p) => p.id === body.evidence_id)) return invalid('evidence_id', 'That proof is not for this snapshot.');
    ops.hr_receipt = { ...ops.hr_receipt, receipt_id: 9 };
    ops.finding = 'The HR staff snapshot is confirmed. Run the match.';
  }
  live[id] = after;
  if (scenario === 'wdrop') return ['drop'];
  return [200, { work_id: id, state: after.state, revision: after.revision, record_id: 9500 + after.revision }];
}

function projectRead(id, tail) {
  const c = current(id);
  if (id === 7809) return [404, BODIES[404]];
  if (id === 7810) return [403, BODIES[403]];
  let m;
  if ((m = /^requests\/(\d+)\/inputs$/.exec(tail))) {
    if (id === 7816) return [500, { code: 'server_error', message: 'Something broke.' }];
    const ids = c.ops.selected.input_ids;
    return [200, { revision: 3, request: { id: Number(m[1]), reference: 'PAY-2026-10', version: 1, period: '2026-10', currency: 'NGN', providers: ['SeamlessHR', 'Pension provider'] }, provider_options: [], inputs: ids.map((n, i) => ({ id: n, provider: INPUTS[i].provider, version: INPUTS[i].version, accepted: INPUTS[i].accepted, status: INPUTS[i].status, codes: INPUTS[i].codes, created_at: NOW, replaces_input_id: null, findings: [] })), next_page: null }];
  }
  if ((m = /^input\/(\d+)\/working-rows$/.exec(tail))) {
    const n = Number(m[1]);
    const i = c.ops.selected.input_ids.indexOf(n);
    if (i < 0) return [404, BODIES[404]];
    if (id === 7815 && i === 1) return [403, BODIES[403]];
    const d = INPUTS[i];
    return [200, { record_id: n, currency: 'NGN', period: '2026-10', status: 'all', rows: [], total: d.total, ready: d.total - d.held, held: d.held, next_page: null }];
  }
  if (/^run\/\d+\/working-rows$/.test(tail)) return [200, { record_id: 0, currency: 'NGN', period: '2026-10', status: 'all', rows: [], total: 0, ready: 0, held: 0, next_page: null }];
  if ((m = /^reports\/(\d+)$/.exec(tail))) {
    if (id === 7814) return [403, BODIES[403]];
    if (Number(m[1]) !== c.ops.publication_id) return [404, BODIES[404]];
    return [200, { ...REPORT, receipt_id: id === 7806 ? 9 : null }];
  }
  return [404, BODIES[404]];
}

/** One payroll read or write. `scenario` is the cookie or header value. */
export function payrollRunLive({ method, url, scenario, csrfOk, persona, rawBytes }) {
  const status = Number(scenario);
  if (BODIES[status]) return [status, BODIES[status]];
  const project = PAYROLL_PROJECT_PATH.exec(url.pathname);
  if (project) {
    if (persona === 'none') return [404, BODIES[404]];
    if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
    return projectRead(7800 + Number(project[1]), project[2]);
  }
  const found = PAYROLL_PATH.exec(url.pathname);
  const id = Number(found[1]);
  if (persona === 'none') return [404, BODIES[404]];
  const part = found[2] ?? '';
  if (method === 'post') return part === '/payroll-operations' ? write(id, scenario, csrfOk, rawBytes) : [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (part === '') return [200, item(id)];
  if (part === '/history') return [200, { items: [], as_of: NOW, next_before: null }];
  if (id === 7809) return [404, BODIES[404]];
  if (id === 7810) return [403, BODIES[403]];
  if (part === '/payroll-recovery') return [200, { work_id: id, restart: id === 7807 ? { expected_revision: 8, case_revision: 41, request_id: id, selected: current(id).ops.selected, configuration_id: 5 } : null, previous_receipt: id === 7807 ? PREVIOUS : null }];
  return [200, operations(id)];
}
