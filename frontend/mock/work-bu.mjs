// F-107: BU totals (SCR-57 part 1) in the live shapes of contract 1.25.0+: GET /work/{id}, GET /work/{id}/business-units,
// GET /projects/{case}/business-unit-intake and POST /work/{id}/reviews (kind business_unit). Integer ids 7601 to 7609 only; every other
// id falls through. Sample data; no business rules. The project routes are matched in the UUID and the P-nnnn forms.
// 7601 source and rule review (one Payroll staff match, two exception rules, one proof); 7602 investigating; 7603 held (a served
// finding); 7604 result review (can_publish true, subjects staff and historical); 7605 result review with one unknown amount;
// 7606 recipient only; 7607 held with an empty finding; 7608 not yours (404); 7609 forbidden (403, the same words on the page);
// 7610 source review with no proofs.
// Every fixture 7601 to 7607 carries, in the raw response only, keys the real API never sends to this person (CANARY); the page must
// not draw any of them.
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): intake_fail (the intake read answers 500), stale (every review answers
// 409), invalid (422 with a field), csrf (403 csrf_failed), drop (the review ran, the answer is lost), drop0 (nothing ran); a status
// number answers every route here with it.
import { workLive } from './work-live.mjs';

export const BU_PATH = /^\/api\/v1\/(?:work\/(76(?:0[1-9]|10))(\/business-units|\/reviews|\/history)?|projects\/(?:00000000-0000-4000-8000-00000000|P-)(76(?:0[1-9]|10))\/business-unit-intake)$/;

const NOW = '2026-11-27T09:00:00Z';
const caseOf = (id) => `00000000-0000-4000-8000-00000000${id}`;
const BODIES = {
  400: { code: 'bad_request', message: 'We could not read that request.' },
  401: { code: 'not_signed_in', message: 'Sign in to continue.' },
  403: { code: 'forbidden', message: 'Your role does not allow this.' },
  404: { code: 'not_found', message: 'This record is unavailable.' },
  409: { code: 'stale_version', message: 'Someone changed this since you opened it.' },
  422: { code: 'invalid', message: 'The request was not accepted.', fields: [{ name: 'evidence_id', message: 'Choose evidence this reviewer may use.' }] },
  429: { code: 'rate_limited', message: 'Too many requests.' },
  503: { code: 'unavailable', message: 'A dependency is unavailable.' },
};
const CSRF_FAILED = { code: 'csrf_failed', message: 'Your session check failed. Reload and try again.' };

export const CANARY = { staff_count: 'CANARY-staff-137', employee_id: 'CANARY-emp-9911', names: ['CANARY Name'], legal_staff: 'CANARY-legal-2', recipient_count: 'CANARY-recip-7', min_group_size: 'CANARY-min-3' };

const STAFF_INPUTS = { mode: 'staff', payroll_id: 10, source_id: null, rule_ids: [21, 22], comparison: null };
const PROOFS = [{ id: 31, version: 1, kind: 'pdf_copy' }];
const TOTALS = { Consulting: '4200000.00', Delivery: '3150000.50', Support: '1020000.00' };
const SCOPE = { entity: 'PSL', period: '2026-10', currency: 'NGN' };
const base = { stage: 'calculating', finding: '', recipient_only: false, inputs: null, result: null, publication_id: null, receipt_id: null, receipt_ids: [], totals: null, period: null, currency: null, review_subjects: [], proofs: [], can_publish: false, can_correct: false, verified_at: null };
const complete = (totals) => ({ ...base, stage: 'result_review', inputs: STAFF_INPUTS, result: { id: 7, kind: 'staff', status: 'complete', codes: [], scope: SCOPE, totals, ...CANARY }, totals, period: '2026-10', currency: 'NGN', proofs: PROOFS, review_subjects: [{ id: 7, kind: 'staff', version: 1, purposes: ['staff', 'historical'] }], can_publish: true });
const held = (finding) => ({ ...base, stage: 'held', finding, inputs: STAFF_INPUTS, result: { id: 7, kind: 'staff', status: 'held', codes: ['small_group'], scope: SCOPE, totals: null, ...CANARY } });

const START = {
  7601: { ...base, stage: 'source_review', inputs: STAFF_INPUTS, proofs: PROOFS, review_subjects: [{ id: 10, kind: 'source', version: 1, purposes: ['source'] }, { id: 21, kind: 'rule', version: 2, purposes: ['rule'] }] },
  7602: { ...base, stage: 'calculating' },
  7603: held('Publishing is held until a Finance Lead sets the disclosure rule.'),
  7604: complete(TOTALS),
  7605: complete({ Consulting: '4200000.00', Delivery: null }),
  7606: { ...base, stage: 'receipt', recipient_only: true, finding: 'Approved aggregate for October.', totals: TOTALS, period: '2026-10', currency: 'NGN' },
  7607: held(''),
  7610: { ...base, stage: 'source_review', inputs: STAFF_INPUTS, proofs: [], review_subjects: [{ id: 10, kind: 'source', version: 1, purposes: ['source'] }] },
};
const INTAKE = { case_revision: 41, payroll: [{ id: 10, reference: 'PAY-MATCH-0210' }], events: [], rules: [{ id: 21, reference: 'RULE-21', version: 2, payroll_id: 10 }, { id: 22, reference: 'RULE-22', version: 2, payroll_id: 10 }], comparisons: [] };

// what the writes changed: id -> { revision, bu }; reset with the mock
let live = {};
let posts = [];
export const resetBuLive = () => {
  live = {};
  posts = [];
};
export const buLog = () => posts;
const current = (id) => live[id] ?? { revision: 8, caseRevision: 41, bu: START[id] };

const item = (id) => {
  const c = current(id);
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4101'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  return {
    ...template,
    id,
    case_id: caseOf(id),
    title: 'BU totals for October',
    line: 'finance-bu/v1',
    state: 'action_needed',
    status_label: 'Action needed',
    reference: 'BU-0021',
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
    panels: [{ key: 'business-units', url: `/api/v1/work/${id}/business-units`, contract_path: '/api/v1/work/{work_id}/business-units' }],
  };
};

const detail = (id) => {
  const c = current(id);
  const withCanary = id <= 7607 ? CANARY : {};
  return { ...c.bu, ...withCanary, expected_revision: c.revision, case_revision: c.caseRevision };
};

const KEYS = ['kind', 'expected_revision', 'case_revision', 'work_id', 'purpose', 'verdict', 'operation_key', 'evidence_id'];
const int = (v) => Number.isInteger(v) && v >= 1;

function write(id, scenario, csrfOk, rawBytes) {
  if (!csrfOk || scenario === 'csrf') return [403, CSRF_FAILED];
  let body;
  try {
    body = JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return [400, BODIES[400]];
  }
  posts.push({ id, body });
  const c = current(id);
  const keys = Object.keys(body);
  const extra = keys.find((k) => !KEYS.includes(k)) ?? KEYS.find((k) => !(k in body));
  if (extra) return [400, { ...BODIES[400], fields: [{ name: extra, message: 'This field is missing or not accepted.' }] }];
  if (scenario === 'drop0') return ['drop'];
  if (scenario === 'stale') return [409, BODIES[409]];
  if (scenario === 'invalid') return [422, BODIES[422]];
  if (body.kind !== 'business_unit' || body.work_id !== id || !int(body.expected_revision) || !int(body.case_revision) || typeof body.operation_key !== 'string' || body.operation_key === '') return [400, BODIES[400]];
  if (body.expected_revision !== c.revision || body.case_revision !== c.caseRevision) return [409, BODIES[409]];
  if (!['approve', 'return', 'revoke'].includes(body.verdict)) return [422, BODIES[422]];
  if (!c.bu.proofs.some((p) => p.id === body.evidence_id)) return [422, BODIES[422]];
  const listed = c.bu.review_subjects.some((s) => s.purposes.includes(body.purpose));
  if (!listed) return [403, BODIES[403]];
  const review_subjects = c.bu.review_subjects.map((s) => ({ ...s, purposes: s.purposes.filter((p) => p !== body.purpose) })).filter((s) => s.purposes.length > 0);
  live[id] = { revision: c.revision + 1, caseRevision: c.caseRevision, bu: { ...c.bu, review_subjects, ...(review_subjects.length === 0 && c.bu.result === null ? { stage: 'calculating' } : {}) } };
  if (scenario === 'drop') return ['drop'];
  return [201, { work_id: id, state: 'action_needed', revision: c.revision + 1, review_id: 9800 + c.revision }];
}

/** One BU read or write. `scenario` is the cookie or header value. */
export function buLive({ method, url, scenario, csrfOk, persona, rawBytes }) {
  const found = BU_PATH.exec(url.pathname);
  const status = Number(scenario);
  if (BODIES[status]) return [status, BODIES[status]];
  const id = Number(found[1] ?? found[3]);
  if (persona === 'none') return [404, BODIES[404]];
  const part = found[2] ?? (found[3] ? '/intake' : '');
  if (method === 'post') return part === '/reviews' ? write(id, scenario, csrfOk, rawBytes) : [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (part === '') return [200, item(id)];
  // 7608 and 7609: the work item loads, the BU read itself is refused (the page draws the same words for both)
  if (part !== '/history' && (id === 7608 || id === 7609)) return id === 7608 ? [404, BODIES[404]] : [403, BODIES[403]];
  if (part === '/history') return [200, { items: [], as_of: NOW, next_before: null }];
  if (part === '/intake') return scenario === 'intake_fail' ? [500, { code: 'server_error', message: 'Something broke.' }] : [200, INTAKE];
  return [200, detail(id)];
}
