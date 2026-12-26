// F-103B: the cash forecast's writes on the live shapes of contract 1.25.0: POST /work/{id}/forecast (review, group_review, actual, match),
// /forecast/actuals/{month} (leave unmatched), /forecast/disclosure, /forecast/observations (multipart) and /forecast/lifecycle (operate), with the
// reads they change (GET /work/{id}, /forecast, /forecast/actuals/{month}, /history?kind=evidence). Integer ids 8201 to 8212 only; every other id falls
// through. Sample data; no business rules. A write changes the state only when it is accepted, and the revisions move with it.
// 8201 review (Finance), two evidence items, month 2026-11 with a row to match; 8202 review with no evidence on file; 8203 no review roles;
// 8204 group version in review (version 51); 8205 disclosure draft; 8206 disclosure whose row carries a staff name and pay (neither may be drawn);
// 8207 uncertain delivery, nothing recorded; 8208 uncertain, recorded as unknown; 8209 four jobs with different permissions, recorded unknown;
// 8210 recorded as delivered; 8211 tokens unknown (null); 8212 unavailable to everyone.
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): a status number answers every route here with it; w403, w403csrf, w409, w422,
// w413, w429, w503, w500 answer only the writes; wdrop (the write ran, the answer is lost) and wdrop0 (nothing ran).
import { workLive } from './work-live.mjs';

export const FORECAST_ACTIONS_PATH = /^\/api\/v1\/work\/(820[1-9]|821[0-2])(\/forecast|\/forecast\/disclosure|\/forecast\/observations|\/forecast\/lifecycle|\/forecast\/actuals\/(\d{4}-\d{2})|\/history)?$/;

const NOW = '2026-11-30T09:00:00Z';
const BODIES = {
  400: { code: 'bad_request', message: 'We could not read that request.' },
  401: { code: 'not_signed_in', message: 'Sign in to continue.' },
  403: { code: 'forbidden', message: 'Your role does not allow this.' },
  404: { code: 'not_found', message: 'This record is unavailable.' },
  409: { code: 'stale_revision', message: 'Someone changed this since you opened it.' },
  422: { code: 'invalid', message: 'The request was not accepted.', fields: [{ name: 'reason', message: 'Say why in a sentence.' }, { name: 'rows', message: 'One row is not in the group list.' }] },
  429: { code: 'rate_limited', message: 'Too many requests.' },
  503: { code: 'unavailable', message: 'A dependency is unavailable.' },
};
const CSRF_FAILED = { code: 'csrf_failed', message: 'Your session check failed. Reload and try again.' };
const SCENARIO = {
  w403: [403, { code: 'forbidden', message: 'The reviewer cannot be the preparer.' }],
  w403csrf: [403, CSRF_FAILED],
  w409: [409, BODIES[409]],
  w422: [422, BODIES[422]],
  w413: [413, { code: 'too_large', message: 'That is too large.' }],
  w429: [429, BODIES[429]],
  w503: [503, BODIES[503]],
  w500: [500, { code: 'server_error', message: 'Something broke.' }],
};

const period = (month, opening, inflow, outflow, closing) => ({ month, opening, inflow, outflow, closing, expected_inflow: inflow, expected_outflow: outflow, actual_inflow: null, actual_outflow: null });
const PERIODS = [period('2026-10', '58500000.00', '0.00', '12000000.00', '46500000.00'), period('2026-11', '46500000.00', '12400000.00', '9800000.00', '49100000.00')];
const RESULT = (patch = {}) => ({
  status: 'ready',
  entity: 'PSL Technologies Ltd',
  currency: 'NGN',
  basis: 'cash',
  as_of: '2026-11-20',
  findings: [],
  items: [{ key: 'kola-receipt', kind: 'invoice', expected_on: '2026-11-15', matched: null, residual: null, evidence_id: 31 }],
  periods: PERIODS,
  actuals: [],
  ...patch,
});
const BASE = {
  scenario_id: 3,
  run_id: 41,
  version_id: 3,
  stage: 'review',
  finding: 'Waiting for the finance review.',
  review_roles: ['Finance'],
  audience: 'management',
  evidence_choices: { actual: [{ id: 188, label: 'Bank statement' }], match: [{ id: 189, label: 'Ledger extract' }] },
  jobs: [],
  disclosure: null,
  can_restart: false,
  restart_policy_id: null,
  observation: null,
  matches: [],
};
const DISCLOSURE = (patch = {}) => ({
  configuration_id: 9,
  row_keys: ['rent', 'loan', 'payroll-cash'],
  recipient_ids: [3, 4],
  oracle_choices: [{ id: 14, version: 2, kind: 'Independent check' }],
  decision_choices: [{ id: 15, version: 1, kind: 'Decision rule' }],
  selected_rows: ['rent'],
  selected_fields: ['kind', 'amount'],
  selected_metadata: ['entity'],
  ...patch,
});
const job = (id, patch = {}) => ({ id, status: 'sent', receipt_ids: [], can_retry: true, can_operate: true, ...patch });
const EVIDENCE = [
  { at: '2026-11-18T10:00:00Z', station: 'Bank statement', status: 'filed', actor_kind: 'person', entry_id: 701, evidence_id: 88 },
  { at: '2026-11-19T14:30:00Z', station: 'Ledger extract', status: 'filed', actor_kind: 'worker', entry_id: 702, evidence_id: 89 },
  { at: '2026-11-19T15:00:00Z', station: 'Cover note', status: 'filed', actor_kind: 'person', entry_id: 703, evidence_id: null },
];
const START = {
  8201: {},
  8202: { evidence: [], evidence_choices: { actual: [], match: [] } },
  8203: { review_roles: [], stage: 'verified', finding: 'The forecast was checked against the ledger.' },
  8204: { audience: 'group', version_id: 51, stage: 'group_review', finding: 'The group version is ready to read.' },
  8205: { audience: 'management', stage: 'draft', review_roles: [], finding: 'The group rows are not chosen yet.', disclosure: DISCLOSURE() },
  8206: {
    audience: 'group',
    stage: 'draft',
    review_roles: [],
    finding: 'The group rows are not chosen yet.',
    disclosure: DISCLOSURE({ row_keys: ['rent', { key: 'payroll-run-nov', staff_name: 'Ngozi Nwosu', pay: '850000.00' }], selected_rows: ['rent'] }),
    result: RESULT({ items: [{ key: 'payroll-run-nov', kind: 'commitment', expected_on: '2026-11-28', matched: null, residual: null, evidence_id: 40, staff_name: 'Ngozi Nwosu', pay: '850000.00' }] }),
  },
  8207: { review_roles: [], stage: 'uncertain', finding: 'The send did not confirm.', jobs: [job(2)], can_restart: true, restart_policy_id: 12 },
  8208: { review_roles: [], stage: 'uncertain', finding: 'The send did not confirm.', jobs: [job(2)], can_restart: true, restart_policy_id: 12, observation: { id: 7, outcome: 'unknown', has_proof: false } },
  8209: {
    review_roles: [],
    stage: 'uncertain',
    finding: 'The send did not confirm.',
    jobs: [job(21, { can_retry: false }), job(22, { can_operate: false }), job(23, { can_retry: false, can_operate: false }), job(24)],
    observation: { id: 7, outcome: 'unknown', has_proof: false },
  },
  8210: { review_roles: [], stage: 'uncertain', finding: 'It was recorded as delivered.', jobs: [job(31)], observation: { id: 8, outcome: 'delivered', has_proof: true } },
  8211: { tokens: null, disclosure: DISCLOSURE(), jobs: [job(2)] },
};

// what the writes changed: id -> the same parts; reset with the mock
let live = {};
export const resetForecastActionsLive = () => {
  live = {};
};
const fresh = (id) => ({
  revision: 7,
  caseRevision: 12,
  matched: {},
  notes: [],
  extraActuals: [],
  ...BASE,
  evidence: EVIDENCE,
  ...START[id],
});
const current = (id) => live[id] ?? fresh(id);

const ROWS = (c) => [
  { key: 'kola-receipt', expected: '1500000.00', actual: c.matched['kola-receipt'] ?? null, status: c.matched['kola-receipt'] ? 'Matched' : c.notes.some((n) => n.item_key === 'kola-receipt') ? 'unmatched' : 'open', notes: c.notes.filter((n) => n.item_key === 'kola-receipt').map((n, i) => ({ id: i + 1, actual_id: n.actual_id, reason: n.reason })) },
  { key: 'rent', expected: '2000000.00', actual: '2000000.00', status: 'Matched', notes: [] },
];
const ACTUALS = (c) => [
  { id: 5, direction: 'inflow', amount: '1000000.00', verified: true },
  { id: 6, direction: 'inflow', amount: null, verified: false },
  ...c.extraActuals,
];

const item = (id) => {
  const c = current(id);
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4101'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  return {
    ...template,
    id,
    title: 'Cash forecast for PSL Technologies',
    line: 'cash_forecast',
    state: 'waiting',
    status_label: 'Waiting',
    output_url: null,
    tracking_url: null,
    revision: c.revision,
    case_revision: c.caseRevision,
    updated_at: `${NOW.slice(0, 17)}${String(c.revision).padStart(2, '0')}Z`,
    django_url: `/work/${id}/`,
    api_url: `/api/v1/work/${id}`,
    panels: [{ key: 'forecast', url: `/api/v1/work/${id}/forecast`, contract_path: null }],
  };
};

const forecast = (id) => {
  const c = current(id);
  const matches = Object.entries(c.matched).map(([item_key, amount], i) => ({ id: i + 1, item_key, actual_id: 5, amount }));
  return {
    expected_revision: c.tokens === null ? null : c.revision,
    case_revision: c.tokens === null ? null : c.caseRevision,
    scenario_id: c.scenario_id,
    run_id: c.run_id,
    version_id: c.version_id,
    stage: c.stage,
    finding: c.finding,
    review_roles: c.review_roles,
    decisions: { approve: c.review_roles, return: c.review_roles, reject: c.review_roles },
    audience: c.audience,
    result: c.result ?? RESULT(),
    evidence_choices: c.evidence_choices,
    jobs: c.jobs,
    disclosure: c.disclosure,
    can_restart: c.can_restart,
    restart_policy_id: c.restart_policy_id,
    observation: c.observation,
    matches,
  };
};

const month = (id, m) => {
  const c = current(id);
  const here = m === '2026-11';
  return {
    expected_revision: c.revision,
    case_revision: c.caseRevision,
    scenario_id: c.scenario_id,
    month: m,
    rows: here ? ROWS(c) : [],
    actuals: here ? ACTUALS(c) : [],
    history: Object.entries(c.matched).map(([item_key, amount], i) => ({ id: i + 1, item_key, actual_id: 5, amount, reversed: false })),
    more_actuals: false,
    more_history: false,
    more_notes: false,
  };
};

const int = (v) => Number.isInteger(v) && v >= 1;
const text = (v, max) => typeof v === 'string' && v.trim() !== '' && v.length <= max;
const invalid = (field, message) => [422, { code: 'invalid', message, fields: [{ name: field, message }] }];
const refused = (field) => [400, { code: 'bad_request', message: 'We could not read that request.', fields: [{ name: field, message: 'This field is missing or not accepted.' }] }];
const ROLE_LIST = ['Finance', 'PMO', 'CEO', 'CTO', 'Legal'];
const AMOUNT = /^\d+(\.\d{1,2})?$/;

/** A problem with the body (a field name), or null. */
function problem(route, b, c) {
  if (!int(b.expected_revision)) return 'expected_revision';
  if (!int(b.case_revision) && route !== 'lifecycle') return 'case_revision';
  if (route === 'forecast') {
    if (b.action === 'review' || b.action === 'group_review') {
      if (!ROLE_LIST.includes(b.role) || !c.review_roles.includes(b.role)) return 'role';
      if (!['approve', 'return', 'reject'].includes(b.verdict)) return 'verdict';
      if (b.action === 'review' && !(int(b.run_id) && int(b.evidence_id))) return 'evidence_id';
      if (b.action === 'group_review' && (!int(b.version_id) || 'evidence_id' in b)) return 'version_id';
      return text(b.reason, 4000) ? null : 'reason';
    }
    if (b.action === 'actual') return c.evidence_choices.actual.some(row => row.id === b.evidence_id) && b.lot_id === null ? null : 'evidence_id';
    if (b.action === 'match') {
      if (!text(b.item_key, 160)) return 'item_key';
      if (!int(b.actual_id)) return 'actual_id';
      if (typeof b.amount !== 'string' || !AMOUNT.test(b.amount)) return 'amount';
      if (!text(b.operation_key, 80)) return 'operation_key';
      return c.evidence_choices.match.some(row => row.id === b.evidence_id) ? null : 'evidence_id';
    }
    return 'action';
  }
  if (route === 'unmatched') return text(b.item_key, 160) && int(b.actual_id) ? (text(b.reason, 2000) ? null : 'reason') : 'item_key';
  if (route === 'disclosure') {
    if (!int(b.run_id) || !int(b.base_configuration)) return 'run_id';
    for (const k of ['rows', 'fields', 'metadata', 'recipients', 'reviewer_roles', 'publisher_roles']) if (!Array.isArray(b[k]) || (k !== 'metadata' && b[k].length === 0)) return k;
    if (!int(b.oracle)) return 'oracle';
    if (!int(b.decision)) return 'decision';
    if (typeof b.allow_preparer_review !== 'boolean') return 'allow_preparer_review';
    return Number.isNaN(Date.parse(b.effective_from)) ? 'effective_from' : null;
  }
  if (route === 'lifecycle') {
    if (b.action !== 'operate') return 'action';
    if (!int(b.job_id)) return 'job_id';
    if (!['retry', 'cancel'].includes(b.operation)) return 'operation';
    return text(b.reason, 2000) ? null : 'reason';
  }
  return null;
}

/** The text fields of a multipart body, and whether a `proof` part carries a file. */
function parts(rawBytes) {
  const raw = Buffer.from(rawBytes ?? []).toString('latin1');
  const fields = {};
  let proof = false;
  for (const m of raw.matchAll(/Content-Disposition: form-data; name="([^"]+)"(; filename="[^"]*")?\r\n(?:Content-Type:[^\r\n]*\r\n)?\r\n([\s\S]*?)\r\n--/g)) {
    if (m[1] === 'proof') proof = proof || (m[2] !== undefined && m[3].length > 0);
    else fields[m[1]] = m[3];
  }
  return { fields, proof };
}

function write(id, route, scenario, csrfOk, rawBytes) {
  if (!csrfOk) return [403, CSRF_FAILED];
  const c = current(id);
  let body;
  let proof = false;
  if (route === 'observations') {
    const p = parts(rawBytes);
    body = { ...p.fields, expected_revision: Number(p.fields.expected_revision), case_revision: Number(p.fields.case_revision), job_id: Number(p.fields.job_id) };
    proof = p.proof;
  } else {
    try {
      body = JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
    } catch {
      return [400, BODIES[400]];
    }
  }
  if (c.tokens === null) return [409, BODIES[409]];
  if (scenario === 'wdrop0') return ['drop'];
  if (SCENARIO[scenario]) return SCENARIO[scenario];
  if (int(body.expected_revision) && body.expected_revision !== c.revision) return [409, BODIES[409]];
  const bad = problem(route, body, c);
  if (bad) return route === 'forecast' && bad === 'action' ? refused(bad) : bad === 'reason' ? invalid(bad, 'Say why in a sentence.') : refused(bad);
  if (route !== 'lifecycle' && int(body.case_revision) && body.case_revision !== c.caseRevision) return [409, BODIES[409]];
  const after = { ...c, revision: c.revision + 1, caseRevision: c.caseRevision + 1 };
  let reply;
  if (route === 'forecast') {
    if (body.action === 'review' || body.action === 'group_review') {
      Object.assign(after, body.verdict === 'approve' ? { stage: 'reviewed', finding: `Recorded as ${body.verdict}d by ${body.role}.`, review_roles: [] } : { stage: 'returned', finding: `Recorded as ${body.verdict} by ${body.role}.`, review_roles: [] });
      reply = [201, { work_id: id, state: 'waiting', revision: after.revision, record_id: 9100 + after.revision }];
    } else if (body.action === 'actual') {
      after.extraActuals = [...c.extraActuals, { id: 7, direction: 'inflow', amount: null, verified: false }];
      reply = [201, { work_id: id, state: 'waiting', revision: after.revision, record_id: 9200 + after.revision }];
    } else {
      if (c.matched[body.item_key]) return [409, BODIES[409]];
      after.matched = { ...c.matched, [body.item_key]: body.amount };
      reply = [201, { work_id: id, state: 'waiting', revision: after.revision, record_id: 9300 + after.revision }];
    }
  } else if (route === 'unmatched') {
    after.notes = [...c.notes, { item_key: body.item_key, actual_id: body.actual_id, reason: body.reason }];
    reply = [201, { work_id: id, state: 'waiting', revision: after.revision, record_id: 9400 + after.revision }];
  } else if (route === 'disclosure') {
    after.stage = 'group_review';
    after.finding = 'The group rows are with the reviewers.';
    after.disclosure = { ...c.disclosure, selected_rows: body.rows, selected_fields: body.fields, selected_metadata: body.metadata };
    reply = [201, { work_id: id, state: 'waiting', revision: after.revision, record_id: 9500 + after.revision }];
  } else if (route === 'observations') {
    if (!['delivered', 'not_delivered', 'unknown'].includes(body.outcome)) return refused('outcome');
    if (body.outcome !== 'unknown' && !proof) return invalid('proof', 'A proof file is needed for this outcome.');
    after.observation = { id: 9, outcome: body.outcome, has_proof: proof };
    reply = [200, { work_id: id, state: 'waiting', revision: after.revision }];
  } else {
    const found = c.jobs.find((j) => j.id === body.job_id);
    if (!found) return invalid('job_id', 'That delivery is not on this forecast.');
    if ((found.status !== 'held' && c.observation === null) || (body.operation === 'retry' && (!found.can_retry || (found.status !== 'held' && c.observation?.outcome === 'delivered'))) || (body.operation === 'cancel' && !found.can_operate)) return [403, BODIES[403]];
    after.jobs = c.jobs.map((j) => (j.id === body.job_id ? { ...j, status: body.operation === 'retry' ? 'retrying' : 'cancelled', can_retry: false, can_operate: false } : j));
    reply = [200, { work_id: id, state: 'waiting', revision: after.revision }];
  }
  live[id] = after;
  return scenario === 'wdrop' ? ['drop'] : reply;
}

/** One forecast read or write. `scenario` is the cookie or header value. */
export function forecastActionsLive({ method, url, scenario, csrfOk, persona, rawBytes }) {
  const found = FORECAST_ACTIONS_PATH.exec(url.pathname);
  const status = Number(scenario);
  if (BODIES[status]) return [status, BODIES[status]];
  const id = Number(found[1]);
  if (persona === 'none' || id === 8212) return [404, BODIES[404]];
  const part = found[2] ?? '';
  const c = current(id);
  if (method === 'post') {
    const route = { '/forecast': 'forecast', '/forecast/disclosure': 'disclosure', '/forecast/observations': 'observations', '/forecast/lifecycle': 'lifecycle' }[part] ?? (found[3] ? 'unmatched' : null);
    return route ? write(id, route, scenario, csrfOk, rawBytes) : [405, { code: 'method_not_allowed', message: 'Read only.' }];
  }
  if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (part === '') return [200, item(id)];
  if (part === '/history') return [200, { items: url.searchParams.get('kind') === 'evidence' ? c.evidence : [], as_of: NOW, next_before: null }];
  if (part === '/forecast') return [200, forecast(id)];
  if (found[3]) return [200, month(id, found[3])];
  return [405, { code: 'method_not_allowed', message: 'Write only.' }];
}
