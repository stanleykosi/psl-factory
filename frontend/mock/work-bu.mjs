// F-107: BU totals (SCR-57 part 1) in the live shapes of contract 1.25.0+: GET /work/{id}, GET /work/{id}/business-units,
// GET /projects/{case}/business-unit-intake and POST /work/{id}/reviews (kind business_unit). Integer ids 7601 to 7609 only; every other
// id falls through. Sample data; no business rules. The project routes are matched in the UUID and the P-nnnn forms.
// 7601 source and rule review (one Payroll staff match, two exception rules, one proof); 7602 investigating; 7603 held (a served
// finding); 7604 result review (can_publish true, subjects staff and historical); 7605 result review with one unknown amount;
// 7606 recipient only; 7607 held with an empty finding; 7608 not yours (404); 7609 forbidden (403, the same words on the page);
// 7610 source review with no proofs.
// F-107B (publish, receipts, verified), ids 8710 to 8721: 8710 publish-ready; 8711 still in review; 8712 can_publish false; 8713 published,
// waiting for receipts (Finance); 8714 recipient, not confirmed; 8715 recipient, confirmed; 8716 recipient, nothing published; 8717 verified
// (Finance); 8718 recipient, verified; 8719 held with can_publish true; 8720 a job claim: stage Verified, two receipts, no verified_at;
// 8721 publish-ready with an unknown amount and no period or currency. Their raw responses carry CANARY2 keys, and the recipient ones
// a second unit's row and a name, which the page must never draw.
// Every fixture 7601 to 7607 carries, in the raw response only, keys the real API never sends to this person (CANARY); the page must
// not draw any of them.
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): forbidden (403 on a write), missing (404 on a write), rate (429 on a write), already (409: the receipt
// was already recorded), noapply (the write is accepted and the re-read still shows nothing), intake_fail (the intake read answers 500), stale (every review answers
// 409), invalid (422 with a field), csrf (403 csrf_failed), drop (the review ran, the answer is lost), drop0 (nothing ran); a status
// number answers every route here with it.
import { workLive } from './work-live.mjs';

export const BU_PATH = /^\/api\/v1\/(?:work\/(76(?:0[1-9]|10)|87(?:1\d|2[01]))(\/business-units|\/reviews|\/history|\/aggregate-receipt)?|projects\/(?:00000000-0000-4000-8000-00000000|P-)(76(?:0[1-9]|10)|87(?:1\d|2[01]))\/business-unit-intake)$/;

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

export const CANARY2 = {
  ...CANARY,
  recipient_names: ['CANARY Recipient'],
  receipts_expected: 'CANARY-expected-7',
  other_bu_totals: { 'CANARY-Other-Unit': '999999.99' },
  bu_publisher: 'CANARY-publisher',
};

const STAFF_INPUTS = { mode: 'staff', payroll_id: 10, source_id: null, rule_ids: [21, 22], comparison: null };
const PROOFS = [{ id: 31, version: 1, kind: 'pdf_copy' }];
const TOTALS = { Consulting: '4200000.00', Delivery: '3150000.50', Support: '1020000.00' };
const SCOPE = { entity: 'PSL', period: '2026-10', currency: 'NGN' };
const base = { stage: 'calculating', finding: '', recipient_only: false, inputs: null, result: null, publication_id: null, receipt_id: null, receipt_ids: [], totals: null, period: null, currency: null, review_subjects: [], proofs: [], can_publish: false, can_correct: false, verified_at: null };
const complete = (totals) => ({ ...base, stage: 'result_review', inputs: STAFF_INPUTS, result: { id: 7, kind: 'staff', status: 'complete', codes: [], scope: SCOPE, totals, ...CANARY }, totals, period: '2026-10', currency: 'NGN', proofs: PROOFS, review_subjects: [{ id: 7, kind: 'staff', version: 1, purposes: ['staff', 'historical'] }], can_publish: true });
const held = (finding) => ({ ...base, stage: 'held', finding, inputs: STAFF_INPUTS, result: { id: 7, kind: 'staff', status: 'held', codes: ['small_group'], scope: SCOPE, totals: null, ...CANARY } });

const MINE = { Delivery: '61400000.00' };
const pubReady = (over = {}) => ({ ...complete(TOTALS), review_subjects: [], ...over });
const sent = (over = {}) => pubReady({ stage: 'published', publication_id: 31, receipt_ids: [91], ...over });
const mine = (over = {}) => ({ ...base, stage: 'receipt', recipient_only: true, finding: 'Approved aggregate for October.', totals: MINE, period: '2026-10', currency: 'NGN', publication_id: 31, ...over });

const START = {
  8710: pubReady(),
  8711: { ...pubReady(), review_subjects: [{ id: 7, kind: 'staff', version: 1, purposes: ['staff'] }] },
  8712: pubReady({ can_publish: false }),
  8713: sent(),
  8714: mine(),
  8715: mine({ receipt_id: 92 }),
  8716: mine({ publication_id: null, totals: null }),
  8717: sent({ stage: 'verified', receipt_ids: [91, 92], verified_at: '2026-11-23T10:15:00Z' }),
  8718: mine({ receipt_id: 92, verified_at: '2026-11-23T10:15:00Z' }),
  8719: { ...held('Publishing is held until a Finance Lead sets the disclosure rule.'), can_publish: true },
  8720: sent({ stage: 'Verified', receipt_ids: [91, 92] }),
  8721: pubReady({ totals: { Consulting: '4200000.00', Delivery: null }, period: null, currency: null }),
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
  const recipient = c.bu.recipient_only ? { other_bu_totals: { 'CANARY-Other-Unit': '999999.99' }, recipient_names: ['CANARY Recipient'], names: ['CANARY Name'] } : {};
  const withCanary = id >= 8700 ? { ...CANARY2, ...recipient } : id <= 7607 ? CANARY : {};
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

// the shared start of a F-107B write: the session check, the body and the scenarios that answer before the state is looked at
function early(id, scenario, csrfOk, rawBytes, keys, kind) {
  if (!csrfOk || scenario === 'csrf') return [[403, CSRF_FAILED]];
  let body;
  try {
    body = JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return [[400, BODIES[400]]];
  }
  posts.push({ id, kind, body });
  const extra = Object.keys(body).find((k) => !keys.includes(k)) ?? keys.find((k) => !(k in body));
  if (extra) return [[400, { ...BODIES[400], fields: [{ name: extra, message: 'This field is missing or not accepted.' }] }]];
  if (scenario === 'drop0') return [['drop']];
  if (scenario === 'missing') return [[404, BODIES[404]]];
  if (scenario === 'forbidden') return [[403, BODIES[403]]];
  if (scenario === 'rate') return [[429, BODIES[429]]];
  if (scenario === 'invalid') return [[422, BODIES[422]]];
  return [null, body];
}

function publish(id, scenario, csrfOk, rawBytes) {
  const [stop, body] = early(id, scenario, csrfOk, rawBytes, ['action', 'expected_revision', 'case_revision'], 'publish');
  if (stop) return stop;
  const c = current(id);
  if (scenario === 'stale') {
    live[id] = { ...c, revision: c.revision + 1 };
    return [409, BODIES[409]];
  }
  if (body.action !== 'publish' || !int(body.expected_revision) || !int(body.case_revision)) return [400, BODIES[400]];
  if (body.expected_revision !== c.revision || body.case_revision !== c.caseRevision) return [409, BODIES[409]];
  if (!c.bu.can_publish || c.bu.publication_id !== null || c.bu.review_subjects.length > 0) return [409, BODIES[409]];
  if (scenario !== 'noapply') live[id] = { revision: c.revision + 1, caseRevision: c.caseRevision, bu: { ...c.bu, stage: 'published', publication_id: 31, receipt_ids: [] } };
  if (scenario === 'drop') return ['drop'];
  return [201, { work_id: id, state: 'action_needed', revision: c.revision + 1, record_id: 31 }];
}

function receipt(id, scenario, csrfOk, rawBytes) {
  const [stop, body] = early(id, scenario, csrfOk, rawBytes, ['publication_id'], 'receipt');
  if (stop) return stop;
  const c = current(id);
  if (!c.bu.recipient_only || c.bu.publication_id === null) return [403, BODIES[403]];
  if (scenario === 'already') {
    live[id] = { ...c, bu: { ...c.bu, receipt_id: 92 } };
    return [409, { code: 'already_recorded', message: 'Your receipt for this publication is already recorded.' }];
  }
  if (body.publication_id !== c.bu.publication_id) return [409, BODIES[409]];
  if (c.bu.receipt_id !== null) return [409, { code: 'already_recorded', message: 'Your receipt for this publication is already recorded.' }];
  if (scenario !== 'noapply') live[id] = { ...c, bu: { ...c.bu, receipt_id: 92 } };
  if (scenario === 'drop') return ['drop'];
  return [200, { receipt_id: 92, publication_id: 31 }];
}

/** One BU read or write. `scenario` is the cookie or header value. */
export function buLive({ method, url, scenario, csrfOk, persona, rawBytes }) {
  const found = BU_PATH.exec(url.pathname);
  const status = Number(scenario);
  if (BODIES[status]) return [status, BODIES[status]];
  const id = Number(found[1] ?? found[3]);
  if (persona === 'none') return [404, BODIES[404]];
  const part = found[2] ?? (found[3] ? '/intake' : '');
  if (method === 'post') {
    if (part === '/reviews') return write(id, scenario, csrfOk, rawBytes);
    if (part === '/business-units') return publish(id, scenario, csrfOk, rawBytes);
    if (part === '/aggregate-receipt') return receipt(id, scenario, csrfOk, rawBytes);
    return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  }
  if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (part === '') return [200, item(id)];
  // 7608 and 7609: the work item loads, the BU read itself is refused (the page draws the same words for both)
  if (part !== '/history' && (id === 7608 || id === 7609)) return id === 7608 ? [404, BODIES[404]] : [403, BODIES[403]];
  if (part === '/history') return [200, { items: [], as_of: NOW, next_before: null }];
  if (part === '/intake') return scenario === 'intake_fail' ? [500, { code: 'server_error', message: 'Something broke.' }] : [200, INTAKE];
  return [200, detail(id)];
}
