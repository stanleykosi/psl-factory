// F-115B: the hypercare write forms on the live work item (log an observation, set the criteria, review the draft) in the live shapes of
// contract 1.26.x: GET and POST /work/{id}/stability, POST /work/{id}/stability/criteria, GET /work/{id}/stability/events (a plain read
// here), GET /setup/{case}/policy-configurations?component=D11.hypercare_criteria_ref and POST .../{id}/review. Ids 8901 to 8914 only.
// Sample data; no business rules. The writes change what the reads answer only after a successful write.
// 8901 observation (both owners, one proof), 8902 one owner, 8903 no proofs, 8904 no owners (no form), 8905 no criteria and no draft right
// (no form), 8906 criteria setup (policy decision proof, the viewer can review), 8907 criteria setup where the viewer cannot review,
// 8908 criteria setup with no policy decision proof, 8909 both forms with write failures per scenario, 8910 the observation write runs and
// the answer is lost, 8911 the answer is lost and nothing ran, 8912 null expected_revision, 8913 null case_revision, 8914 activation
// answers 200 but the stability read keeps its old criteria.
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): a status number answers every route here with it; w403, w403csrf, w409,
// w409stale, w422, w429, w503, w500 answer only the writes; wdrop (the write ran, the answer is lost) and wdrop0 (nothing ran).
import { workLive } from './work-live.mjs';

const ROOT = '00000000-0000-4000-8000-00000000';
export const HYPERCARE_RECORD_PATH = new RegExp(
  `^/api/v1/(?:work/(89(?:0[1-9]|1[0-4]))(/stability/events|/stability/criteria|/stability)?|setup/${ROOT}(89(?:0[1-9]|1[0-4]))/policy-configurations(?:/(\\d+)/review)?)$`,
);

const NOW = '2026-11-26T09:00:00Z';
const BODIES = {
  400: { code: 'bad_request', message: 'We could not read that request.' },
  401: { code: 'not_signed_in', message: 'Sign in to continue.' },
  403: { code: 'forbidden', message: 'Your role does not allow this.' },
  404: { code: 'not_found', message: 'This record is unavailable.' },
  409: { code: 'stale_revision', message: 'Someone changed this since you opened it.' },
  422: { code: 'invalid', message: 'The request was not accepted.', fields: [{ name: 'reference', message: 'This cannot be accepted now.' }] },
  429: { code: 'rate_limited', message: 'Too many requests.' },
  503: { code: 'unavailable', message: 'A dependency is unavailable.' },
};
const CSRF_FAILED = { code: 'csrf_failed', message: 'Your session check failed. Reload and try again.' };
const SCENARIO = {
  w403: [403, { code: 'forbidden', message: 'Only the owner can do this.' }],
  w403csrf: [403, CSRF_FAILED],
  w409: [409, BODIES[409]],
  w409stale: [409, { code: 'stale_version', message: 'Review the current stability rule before recording observations.' }],
  w422: [422, BODIES[422]],
  w429: [429, BODIES[429]],
  w503: [503, BODIES[503]],
  w500: [500, { code: 'server_error', message: 'Something broke.' }],
};

const CRITERIA = {
  clock: 'elapsed_hours_since_release',
  minimum_hours: 720,
  confirmation_owners: ['Engineering', 'Infrastructure'],
  metrics: [
    { key: 'error_rate', unit: 'percent', owner: 'Engineering', operator: 'lte', threshold: 2 },
    { key: 'uptime', unit: 'percent', owner: 'Infrastructure', operator: 'gte', threshold: 99.5 },
  ],
  financial_controls: 'independent',
};
const MONITORING = { id: 61, version: 1, kind: 'monitoring_export' };
const POLICY = [{ id: 71, version: 1, kind: 'policy_decision' }, { id: 72, version: 1, kind: 'notes' }];
const CASE_REVISION = 41;
const POLICY_CASE_REVISION = 55;

const base = (patch = {}) => ({
  expected_revision: 8,
  case_revision: CASE_REVISION,
  dossier_id: 7,
  checks: [
    { name: 'release', status: 'ready', finding: null },
    { name: 'acceptance', status: 'ready', finding: null },
    { name: 'stability', status: 'held', finding: 'Hypercare is not yet qualified.' },
  ],
  proofs: [MONITORING],
  configuration_id: 88,
  criteria: CRITERIA,
  can_draft_criteria: false,
  observation_owners: ['Engineering', 'Infrastructure'],
  assessment_id: null,
  qualified: null,
  observations: [],
  criterion_results: [],
  findings: [],
  due_at: '2026-12-26T09:00:00Z',
  verified: false,
  ...patch,
});
const setup = (patch = {}) => base({ criteria: null, configuration_id: null, can_draft_criteria: true, observation_owners: [], proofs: POLICY, due_at: null, ...patch });

const START = {
  8901: base(),
  8902: base({ observation_owners: ['Infrastructure'] }),
  8903: base({ proofs: [] }),
  8904: base({ observation_owners: [], proofs: [] }),
  8905: base({ criteria: null, configuration_id: null, observation_owners: [], proofs: [], due_at: null }),
  8906: setup(),
  8907: setup(),
  8908: setup({ proofs: [POLICY[1]] }),
  8909: base({ can_draft_criteria: true, proofs: [MONITORING, ...POLICY] }),
  8910: base(),
  8911: base(),
  8912: base({ expected_revision: null }),
  8913: base({ case_revision: null }),
  8914: setup(),
};
// what each fixture's viewer may do in the policy review; 8907 may not review
const canReview = (id) => id !== 8907;

// what the writes changed: id -> { revision, observations, criteria, configurationId, drafted, reviewState, stateId, activated }
let live = {};
export const resetHypercareRecordLive = () => {
  live = {};
};
const L = (id) => (live[id] ??= { revision: START[id].expected_revision ?? 8, observations: [], criteria: null, configurationId: null, draft: null, state: null, stateId: null, written: [] });
export const hypercareRecordLog = () => Object.fromEntries(Object.entries(live).map(([id, l]) => [id, l.written]));

const stabilityOf = (id) => {
  const l = L(id);
  const s = START[id];
  const criteria = l.criteria ?? s.criteria;
  const results = l.observations.flatMap((o) =>
    Object.entries(o.metrics).map(([key, value]) => {
      const m = criteria.metrics.find((x) => x.key === key && x.owner === o.owner);
      const met = value === null ? 'unknown' : m && ((m.operator === 'lte' && value <= m.threshold) || (m.operator === 'gte' && value >= m.threshold) || (m.operator === 'eq' && value === m.threshold)) ? 'met' : 'not_met';
      return { owner: o.owner, key: `metric:${key}`, status: met };
    }),
  );
  return {
    ...s,
    expected_revision: s.expected_revision === null ? null : l.revision,
    criteria,
    configuration_id: l.configurationId ?? s.configuration_id,
    observations: l.observations.map((o) => ({ owner: o.owner, source_id: o.source_id, verification_id: o.source_id + 100 })),
    criterion_results: results,
  };
};

const item = (id) => {
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4101'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  return {
    ...template,
    id,
    case_id: `${ROOT}${id}`,
    title: 'Hypercare for Kora Logistics',
    line: 'delivery-hypercare/v1',
    state: 'processing',
    status_label: 'Processing',
    reference: 'HYP-0092',
    output_url: null,
    tracking_url: null,
    agent: null,
    verified_at: null,
    updated_at: `${NOW.slice(0, 17)}${String(L(id).revision).padStart(2, '0')}Z`,
    django_url: `/work/${id}/`,
    api_url: `/api/v1/work/${id}`,
    revision: L(id).revision,
    case_revision: CASE_REVISION,
    actions: [],
    available_control: [],
    current_activity: { label: 'Evaluating hypercare', watching: true },
    panels: [
      { key: 'stability', url: `/api/v1/work/${id}/stability`, contract_path: '/api/v1/work/{work_id}/stability' },
      { key: 'stability/events', url: `/api/v1/work/${id}/stability/events`, contract_path: '/api/v1/work/{work_id}/stability/events' },
    ],
  };
};

const events = (id) => ({
  expected_revision: L(id).revision,
  case_revision: CASE_REVISION,
  can_record_release: false,
  readiness_ids: [],
  release_evidence: [{ id: 61, version: 1, kind: 'release_record' }],
  signatures: [],
  private_logs: [],
  acceptance_packet: null,
  receipts: [],
});

const refused = (field) => [400, { code: 'bad_request', message: 'We could not read that request.', fields: [{ name: field, message: 'This field is missing or not accepted.' }] }];
const parse = (rawBytes) => {
  try {
    return JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return null;
  }
};
const exactKeys = (body, keys) => Object.keys(body).find((k) => !keys.includes(k)) ?? keys.find((k) => !(k in body));

function observe(id, body, scenario) {
  const l = L(id);
  const s = START[id];
  const bad = exactKeys(body, ['expected_revision', 'case_revision', 'configuration_id', 'owner', 'observed_at', 'confirmed', 'reference', 'evidence_id', 'metrics']);
  if (bad) return refused(bad);
  if (!Number.isInteger(body.expected_revision) || !Number.isInteger(body.case_revision)) return refused('expected_revision');
  if (scenario === 'wdrop0' || id === 8911) return ['drop'];
  if (SCENARIO[scenario]) return SCENARIO[scenario];
  if (body.expected_revision !== l.revision) return [409, BODIES[409]];
  if (!s.observation_owners.includes(body.owner)) return [403, BODIES[403]];
  if (body.configuration_id !== (l.configurationId ?? s.configuration_id)) return [422, { code: 'invalid', message: 'STALE_VERSION: Review the current stability rule before recording observations.', fields: [] }];
  const keys = (s.criteria?.metrics ?? []).filter((m) => m.owner === body.owner).map((m) => m.key);
  if (keys.length !== Object.keys(body.metrics).length || !keys.every((k) => k in body.metrics)) return [422, { code: 'invalid', message: 'Supply each metric in the current rule. Use null for an unknown value.', fields: [] }];
  l.written.push({ kind: 'observation', body });
  l.revision += 1;
  l.observations.push({ owner: body.owner, source_id: 700 + l.observations.length + 1, metrics: body.metrics });
  if (scenario === 'wdrop' || id === 8910) return ['drop'];
  return [201, { work_id: id, state: 'processing', revision: l.revision, record_id: 700 + l.observations.length }];
}

function criteria(id, body, scenario) {
  const l = L(id);
  const bad = exactKeys(body, ['case_revision', 'criteria', 'evidence_id', 'effective_from']);
  if (bad) return refused(bad);
  if (!Number.isInteger(body.case_revision)) return refused('case_revision');
  if (scenario === 'wdrop0') return ['drop'];
  if (SCENARIO[scenario]) return SCENARIO[scenario];
  if (!START[id].proofs.some((p) => p.id === body.evidence_id && p.kind === 'policy_decision')) return [422, { code: 'invalid', message: 'Choose an available project policy decision.', fields: [] }];
  l.written.push({ kind: 'criteria', body });
  l.draft = body.criteria;
  l.state = 'draft';
  l.stateId = 301;
  if (scenario === 'wdrop') return ['drop'];
  return [201, { configuration_id: 90 }];
}

function review(id, body, scenario, configurationId) {
  const l = L(id);
  const bad = exactKeys(body, ['case_revision', 'state_id', 'transition']);
  if (bad) return refused(bad);
  if (scenario === 'wdrop0') return ['drop'];
  if (SCENARIO[scenario]) return SCENARIO[scenario];
  if (configurationId !== 90 || l.state === null) return [404, BODIES[404]];
  if (body.case_revision !== POLICY_CASE_REVISION || body.state_id !== l.stateId) return [409, { code: 'stale_version', message: 'Reload the current policy state before recording the decision.' }];
  if (!canReview(id) || !['validated', 'active'].includes(body.transition)) return [403, BODIES[403]];
  l.written.push({ kind: 'review', body, path: configurationId });
  l.state = body.transition;
  l.stateId += 1;
  if (body.transition === 'active' && id !== 8914) {
    l.criteria = l.draft;
    l.configurationId = 90;
    l.revision += 1;
  }
  if (scenario === 'wdrop') return ['drop'];
  return [200, policyItem(id)];
}

const policyItem = (id) => {
  const l = L(id);
  const actions = !canReview(id) ? [] : l.state === 'draft' ? ['validated'] : l.state === 'validated' ? ['active'] : [];
  return { id: 90, component: 'D11.hypercare_criteria_ref', version: 2, state_id: l.stateId, state: l.state, actions };
};

function policy(id, url) {
  const l = L(id);
  const page = Number(url.searchParams.get('page') ?? '1');
  if (url.searchParams.get('component') !== 'D11.hypercare_criteria_ref') return [422, { code: 'invalid_filter', message: 'Choose a registered policy component.' }];
  const older = { id: 80, component: 'D11.hypercare_criteria_ref', version: 1, state_id: 280, state: 'superseded', actions: [] };
  if (page === 1) return [200, { case_revision: POLICY_CASE_REVISION, items: l.state === null ? [] : [policyItem(id)], next_page: 2 }];
  return [200, { case_revision: POLICY_CASE_REVISION, items: [older], next_page: null }];
}

/** One read or write of the hypercare forms. `scenario` is the cookie or header value. */
export function hypercareRecordLive({ method, url, scenario, csrfOk, persona, rawBytes }) {
  const found = HYPERCARE_RECORD_PATH.exec(url.pathname);
  const status = Number(scenario);
  if (BODIES[status]) return [status, BODIES[status]];
  const id = Number(found[1] ?? found[3]);
  if (persona === 'none') return [404, BODIES[404]];
  if (method === 'post') {
    if (!csrfOk) return [403, CSRF_FAILED];
    const body = parse(rawBytes);
    if (body === null) return [400, BODIES[400]];
    if (found[2] === '/stability') return observe(id, body, scenario);
    if (found[2] === '/stability/criteria') return criteria(id, body, scenario);
    if (found[3] && found[4]) return review(id, body, scenario, Number(found[4]));
    return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  }
  if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (found[3]) return found[4] ? [405, { code: 'method_not_allowed', message: 'Read only.' }] : policy(id, url);
  if (!found[2]) return [200, item(id)];
  if (found[2] === '/stability/events') return [200, events(id)];
  if (found[2] === '/stability/criteria') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  return [200, stabilityOf(id)];
}
