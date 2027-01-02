// F-101B: the income schedule's three writes on the live work item, in the live shapes of contract 1.25.0: POST /work/{id}/finance-schedule
// (resubmit_row, resolve_duplicates, export_adjustment) and GET /projects/{case_id}/accounting-adjustments/{id}. Integer ids 8410 to 8415
// and 8499 only; every other id falls through. 8410 held duplicates (two rows to settle, one settled); 8411 returned, two rows; 8412 export
// ready (rows of both kinds, one amount unknown); 8413 exported (list, no form); 8414 null tokens with a returned row; 8415 no evidence
// (duplicates held, can_export); 8499 unavailable to every caller. Adjustments 71 (not reviewed), 72 (approved), 73 (unavailable).
// A scenario applies to the write only: w409 (answers 409 once), w422, w429, w503, wcsrf (403 csrf_failed), w403 (403 forbidden), wdrop
// (no answer, nothing recorded), wstale (201 but the schedule is unchanged on the re-read). Sample data; no business rules.
import { workLive } from './work-live.mjs';

export const SCHEDULE_ACTIONS_PATH = /^\/api\/v1\/(?:work\/(841[0-5]|8499)(\/finance-schedule)?|projects\/(?:00000000-0000-4000-8000-00000000|P-)(841[0-5]|8499)\/accounting-adjustments\/(\d+))$/;

const NOW = '2026-11-25T09:00:00Z';
const caseOf = (id) => `00000000-0000-4000-8000-00000000${id}`;
const BODIES = {
  400: { code: 'bad_request', message: 'We could not read that request.' },
  403: { code: 'forbidden', message: 'Your role does not allow this.' },
  404: { code: 'not_found', message: 'This record is unavailable.' },
  409: { code: 'stale_revision', message: 'Someone changed this since you opened it.' },
  422: { code: 'invalid', message: 'The request was not accepted.', fields: [{ name: 'reason', message: 'The reason is needed.' }] },
  429: { code: 'rate_limited', message: 'Too many requests.' },
  503: { code: 'unavailable', message: 'A dependency is unavailable.' },
};
const CSRF_FAILED = { code: 'csrf_failed', message: 'Your session check failed. Reload and try again.' };
const EVIDENCE = [
  { id: 61, version: 1, kind: 'finance_review', label: 'Finance review note · 1 Oct 09:00', at: '2026-10-01T09:00:00Z' },
  { id: 62, version: 2, kind: 'finance_adjustment', label: 'Adjustment record · 2 Oct 09:00', at: '2026-10-02T09:00:00Z' },
];
const row = (key, relationship, amount, state = 'not_assessed', evidence = null) => ({ key, relationship, amount, unit: 'NGN', source_accounts: ['4100'], evidence_id: 61, duplicate_state: state, duplicate_resolution_evidence_id: evidence, adjustment_lines: [] });
const income = (rows) => ({ entity: 'kora-logistics', period: '2026-09', currency: 'NGN', report_line: 'service_income', source_unit: 'NGN', target_unit: 'NGN', rows });
const RESULT = { status: 'ready', findings: [], held: [], adjusted_total: null, parent_amount: null, additive_total: '600000.00', reclassification_total: null, target_unit: 'NGN', coverage: null, complete_inventory: null, missing_required: [], included_schedules: [] };

const schedule = (patch) => ({
  expected_revision: 7,
  case_revision: 20,
  schedule_id: 12,
  kind: 'income',
  stage: 'Chidi is checking the income rows.',
  finding: 'Income rows were read from the September ledger.',
  duplicates: [],
  returned: null,
  review_id: null,
  review_verdicts: [],
  can_export: false,
  review_hold_code: null,
  evidence: EVIDENCE,
  exports: [],
  income: income([row('row-36', 'additive', '600000.00', 'separately_justified', 61)]),
  inventory: null,
  result: null,
  ...patch,
});
const START = {
  8410: schedule({ stage: 'The schedule is held.', duplicates: ['row-36'], income: income([row('row-36', 'additive', '600000.00'), row('row-37', 'additive', null), row('row-38', 'additive', '125000.00', 'separately_justified', 61)]) }),
  8411: schedule({ stage: 'The schedule was returned.', returned: { review_id: 40, rows: [{ key: 'row-12', relationship: 'disaggregation' }, { key: 'row-14', relationship: 'additive' }] }, income: income([row('row-12', 'disaggregation', '300000.00', 'already_represented'), row('row-14', 'additive', null, 'already_represented')]) }),
  8412: schedule({ stage: 'The schedule is verified.', can_export: true, result: RESULT, income: income([row('row-20', 'additive', '600000.00', 'already_represented'), row('row-21', 'reclassification', null, 'already_represented'), row('row-22', 'reclassification', '90000.00', 'already_represented')]) }),
  8413: schedule({ stage: 'The schedule is verified.', exports: [{ id: 71, kind: 'additive', adjustment_id: 71 }], result: RESULT }),
  8414: schedule({ expected_revision: null, case_revision: null, returned: { review_id: 40, rows: [{ key: 'row-12', relationship: 'disaggregation' }] } }),
  8415: schedule({ evidence: [], can_export: true, income: income([row('row-36', 'additive', '600000.00'), row('row-37', 'additive', null)]), result: RESULT }),
};
const ADJUSTMENTS = {
  71: { id: 71, source_id: 5, reference: 'ADJ-0071', version: 1, kind: 'additive', lines: [{ account: '4100', amount: '600000.00' }, { account: '4200', amount: '-600000.00' }], evidence_id: 61, review_id: null, review_verdict: null, case_revision: 21 },
  72: { id: 72, source_id: 5, reference: 'ADJ-0072', version: 1, kind: 'reclassification', lines: [{ account: '4100', amount: '90000.00' }], evidence_id: 61, review_id: 44, review_verdict: 'approve', case_revision: 21 },
};

let live = {};
let staled = new Set();
let conflicted = new Set();
export const resetScheduleActionsLive = () => {
  live = {};
  staled = new Set();
  conflicted = new Set();
};
const current = (id) => live[id] ?? START[id];

function item(id, p) {
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4101'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  return {
    ...template,
    id,
    case_id: caseOf(id),
    title: 'Income schedule for Kora Logistics',
    line: 'finance-schedules/v1',
    state: 'waiting',
    status_label: 'Waiting',
    reference: 'Income schedule: Kora Logistics · September 2026',
    output_url: null,
    tracking_url: null,
    agent: null,
    verified_at: null,
    updated_at: NOW,
    api_url: `/api/v1/work/${id}`,
    revision: p.expected_revision,
    case_revision: p.case_revision,
    panels: [{ key: 'finance-schedule', url: `/api/v1/work/${id}/finance-schedule`, contract_path: '/api/v1/work/{work_id}/finance-schedule' }],
  };
}

const fieldError = (name, message) => [422, { code: 'invalid', message: 'The request was not accepted.', fields: [{ name, message }] }];
const int = (v) => Number.isInteger(v) && v >= 1;
const SHAPES = {
  resubmit_row: ['action', 'expected_revision', 'case_revision', 'schedule_id', 'return_id', 'row_key', 'relationship'],
  resolve_duplicates: ['action', 'expected_revision', 'case_revision', 'schedule_id', 'decisions', 'evidence_id', 'reason'],
  export_adjustment: ['action', 'expected_revision', 'case_revision', 'schedule_id', 'kind', 'evidence_id'],
};
const RELATIONSHIPS = ['disaggregation', 'reclassification', 'additive'];
const TREATMENTS = ['already_represented', 'separately_justified'];

function write(id, scenario, csrfOk, rawBytes) {
  const p = current(id);
  if (!p) return [404, BODIES[404]];
  if (!csrfOk || scenario === 'wcsrf') return [403, CSRF_FAILED];
  let body;
  try {
    body = JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return [400, BODIES[400]];
  }
  const shape = SHAPES[body?.action];
  if (!shape || typeof body !== 'object') return [400, BODIES[400]];
  const extra = Object.keys(body).find((k) => !shape.includes(k));
  if (extra) return fieldError(extra, 'This field is not accepted.');
  const missing = shape.find((k) => !(k in body));
  if (missing) return fieldError(missing, 'This field is required.');
  if (!int(body.expected_revision) || !int(body.case_revision) || !int(body.schedule_id)) return [400, BODIES[400]];
  if (body.action === 'resubmit_row' && (!int(body.return_id) || typeof body.row_key !== 'string' || !RELATIONSHIPS.includes(body.relationship))) return fieldError('relationship', 'Choose how this row should be treated.');
  if (body.action === 'export_adjustment' && (!['additive', 'reclassification'].includes(body.kind) || !int(body.evidence_id))) return fieldError('kind', 'Choose the kind.');
  if (body.action === 'resolve_duplicates') {
    if (!Array.isArray(body.decisions) || body.decisions.length > 100 || body.decisions.some((d) => !d || typeof d.key !== 'string' || !TREATMENTS.includes(d.treatment) || Object.keys(d).length !== 2)) return fieldError('decisions', 'Check each decision.');
    if (!int(body.evidence_id)) return fieldError('evidence_id', 'Choose the evidence.');
    if (typeof body.reason !== 'string' || body.reason.trim() === '' || body.reason.length > 2000) return fieldError('reason', 'The reason is needed.');
  }
  if (scenario === 'w422') return [422, BODIES[422]];
  if (scenario === 'w429') return [429, BODIES[429]];
  if (scenario === 'w503') return [503, BODIES[503]];
  if (scenario === 'w403') return [403, { code: 'forbidden', message: 'Your role does not allow this on this schedule.' }];
  if (scenario === 'wdrop') return ['drop', null];
  if (scenario === 'w409' && !conflicted.has(id)) {
    conflicted.add(id);
    // someone else settled the first open row meanwhile: the schedule moves on and the row is gone
    const rows = p.income ? p.income.rows.map((r, i) => (i === 0 && r.duplicate_state === 'not_assessed' ? { ...r, duplicate_state: 'already_represented' } : r)) : p.income;
    live[id] = { ...p, expected_revision: p.expected_revision + 1, income: p.income ? { ...p.income, rows } : p.income };
    return [409, BODIES[409]];
  }
  if (body.expected_revision !== p.expected_revision || body.case_revision !== p.case_revision) return [409, BODIES[409]];
  if (body.schedule_id !== p.schedule_id) return [422, BODIES[422]];
  const next = { ...p, expected_revision: p.expected_revision + 1, case_revision: p.case_revision + 1 };
  if (body.action === 'resubmit_row') {
    if (!p.returned || p.returned.review_id !== body.return_id || !p.returned.rows.some((r) => r.key === body.row_key)) return [422, BODIES[422]];
    const rows = p.returned.rows.filter((r) => r.key !== body.row_key);
    next.returned = rows.length > 0 ? { ...p.returned, rows } : null;
  } else if (body.action === 'resolve_duplicates') {
    const open = (p.income?.rows ?? []).filter((r) => r.duplicate_state === 'not_assessed');
    if (!p.evidence.some((e) => e.id === body.evidence_id) || open.length !== body.decisions.length || open.some((r) => !body.decisions.some((d) => d.key === r.key))) return [422, BODIES[422]];
    next.income = { ...p.income, rows: p.income.rows.map((r) => { const d = body.decisions.find((x) => x.key === r.key); return d ? { ...r, duplicate_state: d.treatment, duplicate_resolution_evidence_id: body.evidence_id } : r; }) };
    next.duplicates = [];
  } else {
    if (!p.can_export || !p.evidence.some((e) => e.id === body.evidence_id)) return [422, BODIES[422]];
    next.can_export = false;
    next.exports = [...p.exports, { id: 71, kind: body.kind, adjustment_id: 71 }];
  }
  if (scenario === 'wstale') staled.add(id);
  live[id] = next;
  return [201, { work_id: id, state: 'waiting', revision: next.expected_revision, record_id: 71 }];
}

/** One work item read, finance-schedule read or write, or adjustment read. `scenario` is the cookie or header value. */
export function scheduleActionsLive({ method, url, scenario, csrfOk, persona, rawBytes }) {
  const found = SCHEDULE_ACTIONS_PATH.exec(url.pathname);
  if (persona === 'none') return [404, BODIES[404]];
  if (found[4] !== undefined) {
    if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
    const a = ADJUSTMENTS[Number(found[4])];
    if (scenario === 'a429') return [429, BODIES[429]];
    return !a || Number(found[3]) === 8499 ? [404, BODIES[404]] : [200, a];
  }
  const id = Number(found[1]);
  const part = found[2] ?? '';
  if (id === 8499) return [404, BODIES[404]];
  if (method === 'post') return part === '/finance-schedule' ? write(id, scenario, csrfOk, rawBytes) : [405, { code: 'method_not_allowed', message: 'Not offered here.' }];
  if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (part === '') return [200, item(id, current(id))];
  // the re-read after a stale-scenario write still shows the schedule as it was, with the new version numbers
  if (staled.has(id)) return [200, { ...START[id], expected_revision: current(id).expected_revision, case_revision: current(id).case_revision }];
  return [200, current(id)];
}
