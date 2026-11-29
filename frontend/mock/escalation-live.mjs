// F-121: the escalation line (SCR-51) in the live shapes of contract 1.26.x: GET /work/{id}, GET /work/{id}/history,
// GET and POST /work/{id}/escalation and POST /work/{id}/reviews. Integer ids 7201 to 7212 only; every other id falls through.
// Sample data; no business rules.
// 7201 investigating; 7202 decide (PMO Lead: approve, reject, return); 7203 declined (note); 7204 rework; 7205 message drafted;
// 7206 message in review; 7207 delivery recorded, verified; 7208 uncertain delivery (a job, effect_uncertain); 7209 no decision rights;
// 7210 recipients not available; 7211 every write answers 409; 7212 every write answers 403.
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): a status number answers every route here with it; w403, w403csrf,
// w409, w422, w429, w503, w500 answer only the writes; wdrop (the write ran, the answer is lost) and wdrop0 (nothing ran).
import { workLive } from './work-live.mjs';

export const ESCALATION_PATH = /^\/api\/v1\/work\/(72(?:0[1-9]|1[0-2]))(\/history|\/escalation|\/reviews)?$/;

const NOW = '2026-11-28T09:00:00Z';
const CASE = '00000000-0000-4000-8000-000000007200';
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
  w403: [403, { code: 'forbidden', message: 'Only the PMO Lead can do this.' }],
  w403csrf: [403, CSRF_FAILED],
  w409: [409, BODIES[409]],
  w422: [422, BODIES[422]],
  w429: [429, BODIES[429]],
  w503: [503, BODIES[503]],
  w500: [500, { code: 'server_error', message: 'Something broke.' }],
};

const MESSAGE = (recipients = ['Amara Nwosu (sponsor)', 'Ifeanyi Obi (finance contact)']) => ({
  title: 'Escalation to the client',
  version: 1,
  recipients,
  sections: [
    { heading: 'What we need', text: 'The signed data-access form for the Lagoon Health migration.' },
    { heading: 'By when', text: 'Friday 4 December, so cutover can start on schedule.' },
  ],
});
const BASE = { direction: 'escalate', target: 'Client', stage: 'investigating', document_version_id: null, can_request_communication_review: false, review_verdicts: [], client_decisions: [], next_action: 'Tola is gathering the facts.', communication: null, history: [], receipts: [], jobs: [] };
const DECIDE = [{ role: 'PMO Lead', verdicts: ['approve', 'reject', 'return'] }];
const decision = (id, verdict, note, at = '2026-11-26T14:30:00Z') => ({ id, request_id: 8800, role: 'PMO Lead', verdict, created_at: at, note });

const START = {
  7201: { state: 'processing', label: 'Processing', read: {} },
  7202: { state: 'waiting', label: 'Waiting for a decision', read: { stage: 'decide', client_decisions: DECIDE, next_action: 'Decide whether to escalate to the client.' } },
  7203: { state: 'action_needed', label: 'Action needed', read: { stage: 'declined', history: [decision(9001, 'reject', 'Their new lead starts Monday. Ask them directly first.')], next_action: 'The issue stays with its owner.' } },
  7204: { state: 'action_needed', label: 'Action needed', read: { stage: 'rework', history: [decision(9001, 'return', 'Add the contract clause that makes the form due.')], next_action: 'The issue owner reworks the request.' } },
  7205: { state: 'action_needed', label: 'Action needed', read: { stage: 'drafted', history: [decision(9001, 'approve', '')], document_version_id: 9101, can_request_communication_review: true, communication: MESSAGE(), next_action: 'Send the message for review.' } },
  7206: { state: 'waiting', label: 'Waiting for a decision', read: { stage: 'review', history: [decision(9001, 'approve', '')], document_version_id: 9101, review_verdicts: ['approve', 'return'], communication: MESSAGE(), next_action: 'Review the message.' } },
  7207: { state: 'verified', label: 'Verified', read: { stage: 'received', history: [decision(9001, 'approve', '')], document_version_id: 9101, communication: MESSAGE(), receipts: [{ id: 9301, publication_id: 9201, recorded_at: '2026-11-27T10:15:00Z' }], next_action: 'Nothing more to do.' } },
  7208: { state: 'effect_uncertain', label: 'Effect uncertain', read: { stage: 'sending', history: [decision(9001, 'approve', '')], document_version_id: 9101, communication: MESSAGE(), jobs: [{ id: 9401, state: 'unknown', operations: ['retry', 'cancel'] }], next_action: 'Check whether the message arrived.' } },
  7209: { state: 'waiting', label: 'Waiting for a decision', read: { stage: 'decide', next_action: 'The PMO Lead decides.' } },
  7210: { state: 'action_needed', label: 'Action needed', read: { stage: 'drafted', history: [decision(9001, 'approve', '')], document_version_id: 9101, can_request_communication_review: true, communication: MESSAGE(null), next_action: 'Send the message for review.' } },
  7211: { state: 'waiting', label: 'Waiting for a decision', read: { stage: 'decide', client_decisions: DECIDE, next_action: 'Decide whether to escalate to the client.' } },
  7212: { state: 'waiting', label: 'Waiting for a decision', read: { stage: 'decide', client_decisions: DECIDE, next_action: 'Decide whether to escalate to the client.' } },
};

let live = {};
export const resetEscalationLive = () => {
  live = {};
};
const current = (id) => live[id] ?? { state: START[id].state, label: START[id].label, revision: 8, caseRevision: 41, read: { ...BASE, ...START[id].read } };

const item = (id) => {
  const c = current(id);
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4101'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  return {
    ...template,
    id,
    case_id: CASE,
    title: 'Escalation for Lagoon Health',
    line: 'pmo-escalation/v1',
    state: c.state,
    status_label: c.label,
    reference: 'ESC-0031',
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
    panels: [{ key: 'escalation', url: `/api/v1/work/${id}/escalation`, contract_path: '/api/v1/work/{work_id}/escalation' }],
  };
};

const escalation = (id) => {
  const c = current(id);
  return { expected_revision: c.revision, case_revision: c.caseRevision, id: 8800, ...c.read };
};

const int = (v) => Number.isInteger(v) && v >= 1;
const refused = (field) => [400, { code: 'bad_request', message: 'We could not read that request.', fields: [{ name: field, message: 'This field is missing or not accepted.' }] }];
const invalid = (field, message) => [422, { code: 'invalid', message, fields: [{ name: field, message }] }];
const KEYS = {
  decide_client_action: ['action', 'expected_revision', 'case_revision', 'request_id', 'role', 'verdict', 'note', 'delegated'],
  request_communication_review: ['action', 'expected_revision', 'case_revision', 'version_id'],
  recover_delivery: ['action', 'expected_revision', 'case_revision', 'job_id', 'operation', 'reason'],
  check_original_delivery: ['action', 'expected_revision', 'case_revision'],
  review: ['kind', 'expected_revision', 'case_revision', 'version_id', 'verdict', 'note'],
};
const text = (v) => typeof v === 'string' && v.trim() !== '' && v.length <= 4000;

/** A problem with the body (a field name), or null: the contract's exact keys and types. */
function problem(kind, b) {
  const keys = Object.keys(b);
  if (!kind) return 'action';
  if (keys.length !== KEYS[kind].length || !KEYS[kind].every((k) => k in b)) return keys.find((k) => !KEYS[kind].includes(k)) ?? KEYS[kind].find((k) => !(k in b));
  if (!int(b.expected_revision)) return 'expected_revision';
  if (!int(b.case_revision)) return 'case_revision';
  if (kind === 'decide_client_action') {
    if (!int(b.request_id)) return 'request_id';
    if (!['PMO Lead', 'Head of PMO'].includes(b.role)) return 'role';
    if (!['approve', 'return', 'reject'].includes(b.verdict)) return 'verdict';
    if (typeof b.note !== 'string' || b.note.length > 4000) return 'note';
    return b.delegated === false ? null : 'delegated';
  }
  if (kind === 'request_communication_review') return int(b.version_id) ? null : 'version_id';
  if (kind === 'recover_delivery') {
    if (!int(b.job_id)) return 'job_id';
    if (!['cancel', 'retry'].includes(b.operation)) return 'operation';
    return text(b.reason) ? null : 'reason';
  }
  if (kind === 'review') {
    if (b.kind !== 'document') return 'kind';
    if (!int(b.version_id)) return 'version_id';
    if (!['approve', 'return'].includes(b.verdict)) return 'verdict';
    return typeof b.note === 'string' && b.note.length <= 4000 ? null : 'note';
  }
  return null;
}

function write(id, route, scenario, csrfOk, rawBytes) {
  if (!csrfOk) return [403, CSRF_FAILED];
  const c = current(id);
  let body;
  try {
    body = JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return [400, BODIES[400]];
  }
  if (id === 7211) return [409, BODIES[409]];
  if (id === 7212) return [403, BODIES[403]];
  const kind = route === '/reviews' ? 'review' : body.action;
  const bad = problem(kind in KEYS ? kind : null, body);
  if (bad) return refused(bad);
  if (scenario === 'wdrop0') return ['drop'];
  if (SCENARIO[scenario]) return SCENARIO[scenario];
  if (body.expected_revision !== c.revision || body.case_revision !== c.caseRevision) return [409, BODIES[409]];
  const r = c.read;
  const after = { ...c, revision: c.revision + 1, caseRevision: c.caseRevision + 1, read: { ...r } };
  const row = (verdict, note) => decision(9100 + after.revision, verdict, note, NOW);
  if (kind === 'decide_client_action') {
    if (!r.client_decisions.some((d) => d.role === body.role && d.verdicts.includes(body.verdict))) return [403, BODIES[403]];
    if (body.request_id !== r.id && body.request_id !== 8800) return invalid('request_id', 'That request is not current.');
    if (body.verdict !== 'approve' && body.note.trim() === '') return invalid('note', 'A note is needed.');
    after.read = { ...r, client_decisions: [], history: [...r.history, row(body.verdict, body.note)] };
    if (body.verdict === 'approve') Object.assign(after.read, { document_version_id: 9101, can_request_communication_review: true, communication: MESSAGE(), next_action: 'Send the message for review.' });
    after.state = 'action_needed';
    after.label = 'Action needed';
  } else if (kind === 'request_communication_review') {
    if (body.version_id !== r.document_version_id) return invalid('version_id', 'Send the exact current message.');
    after.read = { ...r, can_request_communication_review: false, review_verdicts: ['approve', 'return'], next_action: 'Review the message.' };
  } else if (kind === 'review') {
    if (body.version_id !== r.document_version_id) return invalid('version_id', 'Review the exact current message.');
    if (body.verdict === 'return' && body.note.trim() === '') return invalid('note', 'A note is needed to return.');
    // approving releases the message; a delivery shows only once a receipt is recorded
    after.read = { ...r, review_verdicts: [], next_action: body.verdict === 'approve' ? 'The message is on its way.' : 'The author reworks the message.' };
    after.state = body.verdict === 'approve' ? 'processing' : 'action_needed';
    after.label = body.verdict === 'approve' ? 'Processing' : 'Action needed';
  } else if (kind === 'recover_delivery') {
    const job = r.jobs.find((j) => j.id === body.job_id);
    if (!job || !job.operations.includes(body.operation)) return invalid('operation', 'That job cannot be changed that way.');
    after.read = { ...r, jobs: [] };
  } else if (kind === 'check_original_delivery') {
    after.state = 'processing';
    after.label = 'Processing';
  }
  live[id] = after;
  if (scenario === 'wdrop') return ['drop'];
  return [200, { work_id: id, state: after.state, revision: after.revision, ...(route === '/reviews' ? { review_id: 9500 + after.revision } : { record_id: 9500 + after.revision }) }];
}

/** One escalation read or write. `scenario` is the cookie or header value. */
export function escalationLive({ method, url, scenario, csrfOk, persona, rawBytes }) {
  const found = ESCALATION_PATH.exec(url.pathname);
  const status = Number(scenario);
  if (BODIES[status]) return [status, BODIES[status]];
  const id = Number(found[1]);
  if (persona === 'none') return [404, BODIES[404]];
  const part = found[2] ?? '';
  if (method === 'post') return part === '/escalation' || part === '/reviews' ? write(id, part, scenario, csrfOk, rawBytes) : [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (part === '') return [200, item(id)];
  if (part === '/history') return [200, { items: [], as_of: NOW, next_before: null }];
  return [200, escalation(id)];
}
