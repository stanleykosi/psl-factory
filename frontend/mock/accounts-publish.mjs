// F-106: management accounts reviews, drafting, publication, uncertain delivery and the verified result (SCR-53) in the live shapes
// of contract 1.24: GET /work/{id} and GET and POST /work/{id}/accounting, POST /work/{id}/actions, POST /tasks/{id}/claim and
// /decision. Integer work ids 8501 to 8508, task ids 8801 to 8807 only; every other id falls through. Sample data; no business rules.
// 8501 reviews (one task to claim), 8502 drafting, 8503 publishing (two jobs), 8504 uncertain (can reconcile), 8505 verified, 8506 not
// yours (404 everywhere), 8507 a task to decide with no review evidence, 8508 reviews with a task to decide (all verdicts), a
// successor and recheck and reassess offered; 8509 a job that sent without a publication (publishing, never verified).
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): a status number answers every route here with it; w403, w403csrf,
// w409, w422, w503 answer only the writes; wdrop (the write ran, the answer is lost) and wdrop0 (nothing ran).
import { workLive } from './work-live.mjs';

export const PUBLISH_PATH = /^\/api\/v1\/(?:work\/(85\d\d)(\/accounting|\/actions)?|tasks\/(88\d\d)\/(claim|decision))$/;

const NOW = '2026-11-29T09:00:00Z';
const BODIES = {
  400: { code: 'bad_request', message: 'We could not read that request.' },
  401: { code: 'not_signed_in', message: 'Sign in to continue.' },
  403: { code: 'forbidden', message: 'Your role does not allow this.' },
  404: { code: 'not_found', message: 'This record is unavailable.' },
  409: { code: 'stale_version', message: 'Someone changed this since you opened it.' },
  422: { code: 'invalid', message: 'The request was not accepted.', fields: [{ name: 'note', message: 'A note is needed.' }] },
  429: { code: 'rate_limited', message: 'Too many requests.' },
  503: { code: 'unavailable', message: 'A dependency is unavailable.' },
};
const CSRF_FAILED = { code: 'csrf_failed', message: 'Your session check failed. Reload and try again.' };
const SCENARIO = {
  w403: [403, { code: 'forbidden', message: 'Only the Finance Lead can do this.' }],
  w403csrf: [403, CSRF_FAILED],
  w409: [409, BODIES[409]],
  w422: [422, BODIES[422]],
  w503: [503, BODIES[503]],
};

const stations = (second) => [
  { label: 'Source', subjects: [{ id: 1, status: 'approved', review_id: 11, evidence_id: 301, reviewed_at: '2026-11-28T10:00:00Z' }] },
  { label: 'Mapping rule', subjects: [{ id: 2, status: second, review_id: null, evidence_id: null, reviewed_at: null }] },
];
const task = (id, patch) => ({ id, revision: 3, label: 'Mapping rule', can_claim: false, can_decide: false, verdicts: ['approve', 'return', 'reject'], ...patch });
const PUB = { id: 7, run_id: 3, version_id: 5, receipt_ids: [21, 22, 23], ledger_posted: false, published_at: '2026-11-29T08:00:00Z', verified_at: '2026-11-29T08:30:00Z' };
const EVIDENCE = [{ id: 301, version: 1, kind: 'finance_review' }];

const WORKS = {
  8501: { state: 'action_needed', label: 'Action needed', next_action: 'Take the Mapping rule review.', stations: stations('waiting'), tasks: [task(8801, { can_claim: true })], review_evidence: EVIDENCE, can_recheck_reviewers: true },
  8502: { state: 'processing', label: 'Processing', next_action: 'Chidi is drafting the report.', mapping_id: 61, allocation_id: 71, formula_id: 81, calculated_at: '2026-11-29T07:00:00Z', stations: stations('approved'), setup_missing: ['Report template'] },
  8503: { state: 'waiting', label: 'Waiting', next_action: 'Waiting for the recipients.', report_version_id: 5, calculated_at: '2026-11-29T07:00:00Z', stations: stations('approved'), publication: { ...PUB, verified_at: '2026-11-29T08:30:00Z', receipt_ids: [21] }, jobs: [{ id: 1, status: 'pending' }, { id: 2, status: 'leased' }, { id: 3, status: 'held' }] },
  8504: { state: 'effect_uncertain', label: 'Effect uncertain', next_action: 'Check what happened.', report_version_id: 5, stations: stations('approved'), publication: PUB, jobs: [{ id: 1, status: 'unknown' }], can_reconcile: true },
  8505: { state: 'verified', label: 'Verified', report_version_id: 5, calculated_at: '2026-11-29T07:00:00Z', stations: stations('approved'), publication: PUB },
  8507: { state: 'action_needed', label: 'Action needed', next_action: 'Decide the Mapping rule review.', stations: stations('waiting'), tasks: [task(8802, { can_decide: true })], review_evidence: [] },
  8508: { state: 'action_needed', label: 'Action needed', next_action: 'Decide the Mapping rule review.', stations: stations('waiting'), tasks: [task(8803, { can_decide: true }), task(8804, { label: 'Other part', can_claim: false, can_decide: false })], review_evidence: EVIDENCE, can_reassess: true, can_recheck_reviewers: true, source_id: 501, successor_id: 8505, predecessor_id: 8501 },
  8509: { state: 'waiting', label: 'Waiting', next_action: 'Waiting for the recipients.', report_version_id: 5, stations: stations('approved'), publication: null, jobs: [{ id: 1, status: 'sent' }] },
};

let works = {};
let log = [];
export const resetPublishLive = () => {
  works = {};
  log = [];
};
export const publishLog = () => log;
const current = (id) => ({ revision: 3, ...WORKS[id], ...works[id] });
const caseOf = (id) => `00000000-0000-4000-8000-00000000${id}`;

const item = (id) => {
  const c = current(id);
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4101'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  return {
    ...template,
    id,
    case_id: caseOf(id),
    title: 'Management accounts for PSL Ltd',
    line: 'finance-accounts/v1',
    state: c.state,
    status_label: c.label,
    reference: 'MA-0008',
    output_url: null,
    tracking_url: null,
    agent: null,
    verified_at: null,
    updated_at: `${NOW.slice(0, 17)}${String(c.revision).padStart(2, '0')}Z`,
    django_url: `/work/${id}/`,
    api_url: `/api/v1/work/${id}`,
    revision: c.revision,
    case_revision: 7,
    actions: c.can_reconcile ? ['reconcile'] : [],
    available_control: [],
    current_activity: null,
    tasks: [],
    panels: [{ key: 'accounting', url: `/api/v1/work/${id}/accounting`, contract_path: '/api/v1/work/{work_id}/accounting' }],
  };
};

const accounting = (id) => {
  const c = current(id);
  return {
    expected_revision: c.revision,
    case_revision: 7,
    state: c.state,
    next_action: c.next_action ?? '',
    finding: c.finding ?? '',
    source_id: c.source_id ?? null,
    mapping_id: c.mapping_id ?? null,
    allocation_id: c.allocation_id ?? null,
    formula_id: c.formula_id ?? null,
    report_version_id: c.report_version_id ?? null,
    publication: c.publication ?? null,
    tasks: c.tasks ?? [],
    calculated_at: c.calculated_at ?? null,
    review_stations: c.stations ?? [],
    delivery_jobs: c.jobs ?? [],
    can_reassess: c.can_reassess ?? false,
    can_recheck_reviewers: c.can_recheck_reviewers ?? false,
    can_reconcile: c.can_reconcile ?? false,
    sources: c.source_id ? [c.source_id] : [],
    setup_missing: c.setup_missing ?? [],
    correction: null,
    predecessor_id: c.predecessor_id ?? null,
    successor_id: c.successor_id ?? null,
    review_evidence: c.review_evidence ?? [],
  };
};

const parse = (rawBytes) => {
  try {
    return JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return null;
  }
};
const refused = (field) => [400, { code: 'bad_request', message: 'We could not read that request.', fields: [{ name: field, message: 'This field is missing or not accepted.' }] }];
const exact = (b, keys) => {
  const have = Object.keys(b);
  return have.length === keys.length && keys.every((k) => k in b) ? null : (have.find((k) => !keys.includes(k)) ?? keys.find((k) => !(k in b)));
};
const owner = (taskId) => Object.keys(WORKS).map(Number).find((id) => (WORKS[id].tasks ?? []).some((t) => t.id === taskId));

function taskWrite(taskNo, kind, scenario, csrfOk, rawBytes) {
  const early = !csrfOk ? [403, CSRF_FAILED] : (SCENARIO[scenario] ?? null);
  if (early) return early;
  const id = owner(taskNo);
  if (id === undefined) return [404, BODIES[404]];
  const c = current(id);
  const t = c.tasks.find((x) => x.id === taskNo);
  const body = parse(rawBytes);
  if (body === null) return [400, BODIES[400]];
  if (kind === 'claim') {
    const bad = exact(body, ['expected_revision']);
    if (bad) return refused(bad);
    if (!t.can_claim) return [403, BODIES[403]];
  } else {
    const bad = exact(body, ['expected_revision', 'verdict', 'evidence_id', 'note']);
    if (bad) return refused(bad);
    if (!t.can_decide) return [403, BODIES[403]];
    if (!t.verdicts.includes(body.verdict)) return refused('verdict');
    if (!(c.review_evidence ?? []).some((e) => e.id === body.evidence_id)) return refused('evidence_id');
    if (typeof body.note !== 'string' || body.note.length > 2000) return refused('note');
    if (body.verdict !== 'approve' && body.note.trim() === '') return [422, BODIES[422]];
  }
  if (body.expected_revision !== t.revision) return [409, BODIES[409]];
  log.push({ route: kind, task: taskNo, body });
  if (scenario === 'wdrop0') return ['drop'];
  const tasks = kind === 'claim' ? c.tasks.map((x) => (x.id === taskNo ? { ...x, revision: x.revision + 1, can_claim: false, can_decide: true } : x)) : c.tasks.filter((x) => x.id !== taskNo);
  works[id] = { ...c, tasks, revision: c.revision + 1 };
  if (scenario === 'wdrop') return ['drop'];
  return kind === 'claim' ? [200, { task_id: taskNo, revision: t.revision + 1, claimed_by: 1 }] : [200, { task_id: taskNo, review_id: 99, verdict: body.verdict, work_state: c.state }];
}

function workWrite(id, kind, scenario, csrfOk, rawBytes) {
  const early = !csrfOk ? [403, CSRF_FAILED] : (SCENARIO[scenario] ?? null);
  if (early) return early;
  const c = current(id);
  const body = parse(rawBytes);
  if (body === null) return [400, BODIES[400]];
  if (body.expected_revision !== c.revision) return [409, BODIES[409]];
  if (kind === '/actions') {
    if (exact(body, ['expected_revision', 'action']) || body.action !== 'reconcile' || !c.can_reconcile) return refused('action');
    log.push({ route: 'reconcile', work: id, body });
    if (scenario === 'wdrop0') return ['drop'];
    works[id] = { ...c, revision: c.revision + 1 };
    if (scenario === 'wdrop') return ['drop'];
    return [202, { work_id: id, state: c.state, revision: works[id].revision }];
  }
  if (body.action === 'recheck_reviewers') {
    if (exact(body, ['action', 'expected_revision']) || !c.can_recheck_reviewers) return refused('action');
  } else if (body.action === 'reassess') {
    if (exact(body, ['action', 'expected_revision', 'case_revision', 'source_id', 'adjustment_ids', 'reason']) || !c.can_reassess) return refused('action');
    if (typeof body.reason !== 'string' || body.reason.trim() === '') return [422, { code: 'invalid', message: 'A reason is needed.', fields: [{ name: 'reason', message: 'A reason is needed.' }] }];
  } else return refused('action');
  log.push({ route: body.action, work: id, body });
  if (scenario === 'wdrop0') return ['drop'];
  works[id] = { ...c, revision: c.revision + 1 };
  if (scenario === 'wdrop') return ['drop'];
  return [200, { work_id: id, state: c.state, revision: works[id].revision }];
}

/** One read or write of these routes. `scenario` is the cookie or header value. */
export function publishLive({ method, url, scenario, csrfOk, persona, rawBytes }) {
  const found = PUBLISH_PATH.exec(url.pathname);
  const status = Number(scenario);
  if (BODIES[status]) return [status, BODIES[status]];
  if (persona === 'none') return [404, BODIES[404]];
  if (found[3] !== undefined) return method === 'post' ? taskWrite(Number(found[3]), found[4], scenario, csrfOk, rawBytes) : [405, { code: 'method_not_allowed', message: 'Read only.' }];
  const id = Number(found[1]);
  if (id === 8506 || !WORKS[id]) return [404, BODIES[404]];
  if (method === 'post') return found[2] ? workWrite(id, found[2], scenario, csrfOk, rawBytes) : [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  return [200, found[2] === '/accounting' ? accounting(id) : item(id)];
}
