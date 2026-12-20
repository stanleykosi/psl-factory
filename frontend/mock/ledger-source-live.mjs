// F-104: the ledger source (SCR-58 part 1) in the live shapes of contract 1.24.0: GET /work/{id}, GET /work/{id}/history,
// GET and POST /work/{id}/incumbent-reference, POST /work/{id}/incumbent-reference/observations (multipart), GET .../observations/{check}
// and POST /projects/{case}/incumbent-evidence. Integer ids 8101 to 8110 only; every other id falls through. Sample data; no business
// rules. The project route is matched in both the UUID and the P-nnnn forms.
// 8101 investigating; 8102 observe (lineage 11); 8103 review (found, proof, two evidence rows); 8104 review held (independent
// reviewer required); 8105 rejected (can observe again); 8106 verified; 8107 unknown observation (no review); 8108 nulls in the source
// and the observation; 8109 not yours (404); 8110 like 8102, and the first write answers 409.
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): a status number answers every route here with it; w403, w403csrf,
// w409, w413, w415, w422, w429, w503, w500 answer every write; o422, o500 answer only the observations step; wdrop (the write ran, the
// answer is lost) and wdrop0 (nothing ran); noop (the write answers 201 and changes nothing).
import { parseMultipart as parseBytes } from './received-bids.mjs';
import { workLive } from './work-live.mjs';

export const LEDGER_PATH = /^\/api\/v1\/(?:work\/(81\d\d)(\/history|\/incumbent-reference(?:\/observations(?:\/(\d+))?)?)?|projects\/(?:00000000-0000-4000-8000-00000000|P-)(81\d\d)\/incumbent-evidence)$/;

const NOW = '2026-11-26T09:00:00Z';
const caseOf = (id) => `00000000-0000-4000-8000-00000000${id}`;
const BODIES = {
  400: { code: 'bad_request', message: 'We could not read that request.' },
  401: { code: 'not_signed_in', message: 'Sign in to continue.' },
  403: { code: 'forbidden', message: 'Your role does not allow this.' },
  404: { code: 'not_found', message: 'This record is unavailable.' },
  409: { code: 'stale_version', message: 'Someone changed this since you opened it.' },
  422: { code: 'invalid', message: 'The request was not accepted.', fields: [{ name: 'reason', message: 'A reason is needed.' }] },
  429: { code: 'rate_limited', message: 'Too many requests.' },
  503: { code: 'unavailable', message: 'A dependency is unavailable.' },
};
const CSRF_FAILED = { code: 'csrf_failed', message: 'Your session check failed. Reload and try again.' };
const SCENARIO = {
  w403: [403, { code: 'forbidden', message: 'Only an independent reviewer can do this.' }],
  w403csrf: [403, CSRF_FAILED],
  w409: [409, BODIES[409]],
  w413: [413, { code: 'too_large', message: 'That is too large.' }],
  w415: [415, { code: 'unsupported', message: 'That file type is not accepted.' }],
  w422: [422, BODIES[422]],
  w429: [429, BODIES[429]],
  w503: [503, BODIES[503]],
  w500: [500, { code: 'server_error', message: 'Something broke.' }],
};
const OBSERVE_ONLY = { o422: SCENARIO.w422, o500: SCENARIO.w500 };

const SOURCE = {
  provider: 'quickbooks',
  realm: 'REALM-4410',
  entity: 'Kora Logistics Ltd',
  source_reference: 'JE-7741',
  transaction_date: '2026-10-31',
  accounting_period: '2026-10',
  treatment_evidence_id: 61,
  incumbent_user_reference: 'ada.okafor',
  posting_evidence_id: 62,
  target_reference: 'LED-0049',
  outcome: 'reported_posted',
  provenance: [{ kind: 'ppe_schedule', id: 5 }],
};
const OBSERVATION = (patch = {}) => ({ provider: 'quickbooks', realm: SOURCE.realm, entity: SOURCE.entity, source_reference: SOURCE.source_reference, target_reference: 'LED-0049', state: 'found', observed_at: '2026-11-14T09:30:00Z', transaction_date: SOURCE.transaction_date, accounting_period: SOURCE.accounting_period, treatment_evidence_id: 61, incumbent_version: 'v3', ...patch });
const REVIEW_EVIDENCE = [{ id: 71, version: 1, kind: 'quickbooks_verification', reference: null, at: '2026-11-14T09:00:00Z' }, { id: 72, version: 1, kind: 'ledger_resolution_review', reference: null, at: '2026-11-14T09:10:00Z' }];
const DECISION = (verdict, patch = {}) => ({ id: 5, verdict, reason: verdict === 'reject' ? 'The screenshot shows JE-7714, not JE-7741.' : 'Matches the proof.', reviewer: 'Ada Okafor', at: '2026-11-14T10:05:00Z', ...patch });

const base = (patch = {}) => ({
  stage: 'investigating',
  finding: 'Chidi is checking the source.',
  source_id: 21,
  source: SOURCE,
  lineage_id: 11,
  predecessor_id: null,
  conflict_id: null,
  check_id: null,
  observation: null,
  latest_decision: null,
  review_hold_code: null,
  review_options: [],
  can_observe: false,
  has_attachment: false,
  proof_required: true,
  observation_basis: null,
  verification_evidence: [],
  review_evidence: [],
  suggested_evidence_id: null,
  verified: null,
  supplied: { by: 'Temisan Agbeyegbe', at: '2026-12-02T10:12:00Z' },
  amount: null,
  changed: null,
  finance_lead: null,
  viewer_finance_lead: false,
  self_review: false,
  state: 'processing',
  ...patch,
});
const toReview = { stage: 'review', finding: 'The observation is waiting for an independent review.', check_id: 31, observation: OBSERVATION(), has_attachment: true, review_options: ['approve', 'reject'], review_evidence: REVIEW_EVIDENCE, state: 'action_needed' };
const START = {
  8101: base(),
  8102: base({ stage: 'observe', finding: 'Record what you find in QuickBooks.', can_observe: true, state: 'action_needed' }),
  8103: base(toReview),
  8104: base({ ...toReview, review_options: [], review_hold_code: 'independent_reviewer_required' }),
  8105: base({ stage: 'rejected', finding: 'The reference was rejected.', can_observe: true, latest_decision: DECISION('reject'), state: 'action_needed' }),
  8106: base({ ...toReview, stage: 'verified', finding: 'The reference is recorded.', review_options: [], latest_decision: DECISION('approve'), state: 'verified', verified: { lineage_id: 11, source: SOURCE, check_id: 31, review_id: 5, incumbent: OBSERVATION(), verification_mode: 'supplied_read_only', native_authenticity_verified: false, posting_performed: false } }),
  8107: base({ stage: 'review', finding: 'QuickBooks could not be read; this is not an approval.', check_id: 31, observation: OBSERVATION({ state: 'unknown' }), has_attachment: true, state: 'action_needed' }),
  8108: base({ ...toReview, source: { ...SOURCE, target_reference: null }, observation: OBSERVATION({ target_reference: null, incumbent_version: null }) }),
  8110: base({ stage: 'observe', finding: 'Record what you find in QuickBooks.', can_observe: true, state: 'action_needed' }),
};

// what the writes changed: id -> { read, revision, caseRevision, evidence: Set<number>, staled }
let live = {};
let issued = 8800;
let seen = [];
/** The multipart parts the observations route received (a browser does not hand its own multipart body back). */
export const ledgerLog = () => seen;
export const resetLedgerLive = () => {
  live = {};
  seen = [];
  issued = 8800;
};
const current = (id) => (live[id] ??= { read: START[id], revision: 8, caseRevision: 41, evidence: new Set(), staled: false });

const item = (id) => {
  const c = current(id);
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4101'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  const labels = { processing: 'Processing', action_needed: 'Action needed', verified: 'Verified' };
  return {
    ...template,
    id,
    case_id: caseOf(id),
    title: 'Ledger source JE-7741',
    line: 'finance-ledger/v1',
    state: c.read.state,
    status_label: labels[c.read.state],
    reference: 'LED-0052',
    output_url: null,
    tracking_url: null,
    agent: null,
    verified_at: c.read.state === 'verified' ? '2026-11-25T12:00:00Z' : null,
    updated_at: `${NOW.slice(0, 17)}${String(c.revision).padStart(2, '0')}Z`,
    django_url: `/work/${id}/`,
    api_url: `/api/v1/work/${id}`,
    revision: c.revision,
    case_revision: c.caseRevision,
    actions: [],
    available_control: [],
    current_activity: null,
    tasks: [],
    panels: [{ key: 'incumbent-reference', url: `/api/v1/work/${id}/incumbent-reference`, contract_path: '/api/v1/work/{work_id}/incumbent-reference' }],
  };
};

const detail = (id) => {
  const c = current(id);
  const read = { ...c.read };
  delete read.state;
  return { expected_revision: c.revision, case_revision: c.caseRevision, ...read };
};

const int = (v) => Number.isInteger(v) && v >= 1;
const STATES = ['found', 'not_found', 'unknown', 'multiple'];
const refused = (field) => [400, { code: 'bad_request', message: 'We could not read that request.', fields: [{ name: field, message: 'This field is missing or not accepted.' }] }];
const same = (a, b) => a.length === b.length && a.every((k) => b.includes(k));
const EVIDENCE_KEYS = ['realm', 'entity', 'source_reference', 'target_reference', 'state', 'observed_at', 'transaction_date', 'accounting_period', 'treatment_evidence_id', 'incumbent_version', 'provider'];

/** The first write on 8110 answers 409 and moves the revision, so the re-read differs. */
function firstStale(id, c) {
  if (id !== 8110 || c.staled) return null;
  c.staled = true;
  c.revision += 1;
  return [409, BODIES[409]];
}

function evidence(id, scenario, csrfOk, rawBytes) {
  if (!csrfOk) return [403, CSRF_FAILED];
  const c = current(id);
  let body;
  try {
    body = JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return [400, BODIES[400]];
  }
  const keys = Object.keys(body);
  if (!same(keys, ['kind', 'case_revision', 'value'])) return refused(keys.find((k) => !['kind', 'case_revision', 'value'].includes(k)) ?? 'value');
  if (body.kind !== 'quickbooks_verification') return refused('kind');
  const v = body.value ?? {};
  if (!same(Object.keys(v), EVIDENCE_KEYS) || v.provider !== 'quickbooks' || !STATES.includes(v.state) || typeof v.observed_at !== 'string') return refused('value');
  if (v.incumbent_version !== null) return refused('incumbent_version');
  const stale = firstStale(id, c);
  if (stale) return stale;
  if (body.case_revision !== c.caseRevision) return [409, BODIES[409]];
  if (scenario === 'wdrop0') return ['drop'];
  if (SCENARIO[scenario]) return SCENARIO[scenario];
  issued += 1;
  c.evidence.add(issued);
  if (scenario === 'wdrop') return ['drop'];
  return [201, { id: issued, version: 1, kind: 'quickbooks_verification' }];
}

function observe(id, scenario, csrfOk, rawBytes, contentType, parseMultipart) {
  if (!csrfOk) return [403, CSRF_FAILED];
  const c = current(id);
  const form = parseMultipart(rawBytes, contentType);
  if (!form) return [400, BODIES[400]];
  seen.push({ fields: form.fields, files: form.files, type: contentType });
  const names = Object.keys(form.fields);
  const WANT = ['expected_revision', 'case_revision', 'lineage_id', 'evidence_id', 'outcome'];
  if (!same(names, WANT) || !same(Object.keys(form.files), ['file'])) return refused(names.find((k) => !WANT.includes(k)) ?? WANT.find((k) => !names.includes(k)) ?? 'file');
  if (!/\.(png|pdf)$/i.test(form.files.file.filename)) return [415, SCENARIO.w415[1]];
  const f = Object.fromEntries(Object.entries(form.fields).map(([k, v]) => [k, k === 'outcome' ? v : Number(v)]));
  if (!STATES.includes(f.outcome) || ![f.expected_revision, f.case_revision, f.lineage_id, f.evidence_id].every(int)) return refused('outcome');
  const stale = firstStale(id, c);
  if (stale) return stale;
  if (f.expected_revision !== c.revision || f.case_revision !== c.caseRevision) return [409, BODIES[409]];
  if (!c.read.can_observe || f.lineage_id !== c.read.lineage_id) return [403, BODIES[403]];
  if (!c.evidence.has(f.evidence_id)) return [422, { ...BODIES[422], fields: [{ name: 'evidence_id', message: 'Use the evidence made for this observation.' }] }];
  if (scenario === 'wdrop0') return ['drop'];
  if (SCENARIO[scenario] || OBSERVE_ONLY[scenario]) return SCENARIO[scenario] ?? OBSERVE_ONLY[scenario];
  if (scenario === 'noop') return [201, { work_id: id, state: c.read.state, revision: c.revision, record_id: 31 }];
  c.revision += 1;
  c.read = {
    ...c.read,
    stage: 'review',
    finding: 'The observation is waiting for an independent review.',
    check_id: 31,
    observation: OBSERVATION({ state: f.outcome, observed_at: NOW }),
    has_attachment: true,
    can_observe: false,
    review_options: f.outcome === 'found' || f.outcome === 'not_found' ? ['approve', 'reject'] : [],
    review_evidence: REVIEW_EVIDENCE,
    state: 'action_needed',
  };
  if (scenario === 'wdrop') return ['drop'];
  return [201, { work_id: id, state: c.read.state, revision: c.revision, record_id: 31 }];
}

function review(id, scenario, csrfOk, rawBytes) {
  if (!csrfOk) return [403, CSRF_FAILED];
  const c = current(id);
  let body;
  try {
    body = JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return [400, BODIES[400]];
  }
  const WANT = ['action', 'expected_revision', 'case_revision', 'check_id', 'evidence_id', 'verdict', 'reason'];
  const keys = Object.keys(body);
  if (!same(keys, WANT)) return refused(keys.find((k) => !WANT.includes(k)) ?? WANT.find((k) => !keys.includes(k)));
  if (body.action !== 'review' || !['approve', 'reject'].includes(body.verdict) || ![body.expected_revision, body.case_revision, body.check_id, body.evidence_id].every(int)) return refused('action');
  if (typeof body.reason !== 'string' || body.reason.trim() === '' || body.reason.length > 2000) return [422, BODIES[422]];
  const stale = firstStale(id, c);
  if (stale) return stale;
  if (body.expected_revision !== c.revision || body.case_revision !== c.caseRevision) return [409, BODIES[409]];
  if (!c.read.review_options.includes(body.verdict)) return [403, BODIES[403]];
  if (body.check_id !== c.read.check_id) return [422, { ...BODIES[422], fields: [{ name: 'check_id', message: 'Review the current observation.' }] }];
  if (!c.read.review_evidence.some((e) => e.id === body.evidence_id)) return [422, { ...BODIES[422], fields: [{ name: 'evidence_id', message: 'Choose evidence from the list.' }] }];
  if (scenario === 'wdrop0') return ['drop'];
  if (SCENARIO[scenario]) return SCENARIO[scenario];
  if (scenario === 'noop') return [201, { work_id: id, state: c.read.state, revision: c.revision, record_id: 5 }];
  c.revision += 1;
  const decision = DECISION(body.verdict, { reason: body.reason, at: NOW });
  c.read =
    body.verdict === 'approve'
      ? { ...c.read, stage: 'verified', finding: 'The reference is recorded.', latest_decision: decision, review_options: [], state: 'verified', verified: { lineage_id: 11, source: SOURCE, check_id: 31, review_id: 5, incumbent: c.read.observation, verification_mode: 'supplied_read_only', native_authenticity_verified: false, posting_performed: false } }
      : { ...c.read, stage: 'rejected', finding: 'The reference was rejected.', latest_decision: decision, review_options: [], review_evidence: [], observation: null, check_id: null, has_attachment: false, can_observe: true };
  if (scenario === 'wdrop') return ['drop'];
  return [201, { work_id: id, state: c.read.state, revision: c.revision, record_id: 5 }];
}

/** One ledger read or write. `scenario` is the cookie or header value. */
export function ledgerLive({ method, url, scenario, csrfOk, persona, rawBytes, contentType, parseMultipart = parseBytes }) {
  const found = LEDGER_PATH.exec(url.pathname);
  const status = Number(scenario);
  if (BODIES[status]) return [status, BODIES[status]];
  const id = Number(found[1] ?? found[4]);
  if (persona === 'none' || id === 8109) return [404, BODIES[404]];
  const part = found[2] ?? (found[4] ? '/incumbent-evidence' : '');
  if (method === 'post') {
    if (part === '/incumbent-evidence') return evidence(id, scenario, csrfOk, rawBytes);
    if (part === '/incumbent-reference/observations') return observe(id, scenario, csrfOk, rawBytes, contentType, parseMultipart);
    if (part === '/incumbent-reference') return review(id, scenario, csrfOk, rawBytes);
    return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  }
  if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (part === '') return [200, item(id)];
  if (part === '/history') return [200, { items: [], as_of: NOW, next_before: null }];
  if (part === '/incumbent-reference') return [200, detail(id)];
  const c = current(id);
  if (Number(found[3]) === c.read.check_id && c.read.has_attachment) return ['file', 'qb-screenshot-je7741.png'];
  return [404, BODIES[404]];
}
