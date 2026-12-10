// F-121: the escalation line (SCR-51) in the live shapes of contract 1.26.x: GET /work/{id}, GET /work/{id}/history,
// GET and POST /work/{id}/escalation and POST /work/{id}/reviews. Integer ids 7201 to 7212 only; every other id falls through.
// Sample data; no business rules.
// 7201 investigating; 7202 decide (PMO Lead: approve, reject, return); 7203 declined (note); 7204 rework; 7205 message drafted;
// 7206 message in review; 7207 delivery recorded, verified; 7208 uncertain delivery (a job, effect_uncertain); 7209 no decision rights;
// 7210 recipients not available; 7211 every write answers 409; 7212 every write answers 403.
// 10 Dec 2026 (L09 stations): every id serves /tracking (five stations: the problem, decide, draft, review, send); 7213 is the send station where the
// PM records the send (sending is not set up); 7214 is a sent note with the client's answer.
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): a status number answers every route here with it; w403, w403csrf,
// w409, w422, w429, w503, w500 answer only the writes; wdrop (the write ran, the answer is lost) and wdrop0 (nothing ran).
import { workLive } from './work-live.mjs';

export const ESCALATION_PATH = /^\/api\/v1\/work\/(72(?:0[1-9]|1[0-4]))(\/history|\/escalation|\/reviews|\/tracking)?$/;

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
const PROBLEM = {
  reference: 'ISS-0042',
  title: 'Data-access form not signed',
  severity: 'High',
  status: 'Open',
  owner: 'Seyi Okafor',
  days_open: 12,
  next_action: 'Chase the sponsor for the signature.',
  milestone: 'Cutover',
  reason: 'The signed form is three weeks late and cutover cannot start without it.',
  raised_by: 'Camala Chelsea',
  raised_at: '2026-11-25T09:00:00Z',
};
const TRAIL = (verdict = null) => ({ drafted_at: '2026-11-26T15:00:00Z', decision: verdict ? { verdict, by: 'Kemi Adebayo', at: '2026-11-27T09:30:00Z' } : null });
const RECORD = (sent = null, answers = []) => ({ mode: 'record', can_record_sent: sent === null, record_reason: null, sent, can_record_answer: sent !== null, answers });
const BASE = { problem: PROBLEM, trail: null, deciders: ['Kemi Adebayo'], direction: 'escalate', target: 'Client', stage: 'investigating', document_version_id: null, can_request_communication_review: false, review_verdicts: [], client_decisions: [], next_action: 'Tola is gathering the facts.', communication: null, history: [], receipts: [], jobs: [] };
const DECIDE = [{ role: 'PMO Lead', verdicts: ['approve', 'reject', 'return'] }];
const decision = (id, verdict, note, at = '2026-11-26T14:30:00Z') => ({ id, request_id: 8800, role: 'PMO Lead', verdict, created_at: at, note, by: 'Kemi Adebayo' });
const SENT = { to: 'Amara Nwosu', how: 'email', where: 'amara@example.com', sent_on: '2026-11-27', by: 'Camala Chelsea', recorded_at: '2026-11-27T11:00:00Z' };

const START = {
  7201: { stations: ['current', 'todo', 'todo', 'todo', 'todo'], state: 'processing', label: 'Processing', read: {} },
  7202: { stations: ['done', 'current', 'todo', 'todo', 'todo'], state: 'waiting', label: 'Waiting for a decision', read: { stage: 'decide', client_decisions: DECIDE, next_action: 'Decide whether to escalate to the client.' } },
  7203: { stations: ['done', 'done', 'skipped', 'skipped', 'skipped'], state: 'action_needed', label: 'Action needed', read: { stage: 'declined', history: [decision(9001, 'reject', 'Their new lead starts Monday. Ask them directly first.')], next_action: 'The issue stays with its owner.' } },
  7204: { stations: ['done', 'current', 'todo', 'todo', 'todo'], state: 'action_needed', label: 'Action needed', read: { stage: 'rework', history: [decision(9001, 'return', 'Add the contract clause that makes the form due.')], next_action: 'The issue owner reworks the request.' } },
  7205: { stations: ['done', 'done', 'current', 'todo', 'todo'], state: 'action_needed', label: 'Action needed', read: { stage: 'drafted', trail: TRAIL(), history: [decision(9001, 'approve', '')], document_version_id: 9101, can_request_communication_review: true, communication: MESSAGE(), next_action: 'Send the message for review.' } },
  7206: { stations: ['done', 'done', 'done', 'current', 'todo'], state: 'waiting', label: 'Waiting for a decision', read: { stage: 'review', trail: TRAIL(), history: [decision(9001, 'approve', '')], document_version_id: 9101, review_verdicts: ['approve', 'return'], communication: MESSAGE(), next_action: 'Review the message.' } },
  7207: { stations: ['done', 'done', 'done', 'done', 'done'], state: 'verified', label: 'Verified', read: { stage: 'received', trail: TRAIL('approve'), sending: RECORD(SENT), history: [decision(9001, 'approve', '')], document_version_id: 9101, communication: MESSAGE(), receipts: [{ id: 9301, publication_id: 9201, recorded_at: '2026-11-27T10:15:00Z' }], next_action: 'Nothing more to do.' } },
  7208: { stations: ['done', 'done', 'done', 'done', 'current'], state: 'effect_uncertain', label: 'Effect uncertain', read: { stage: 'sending', history: [decision(9001, 'approve', '')], document_version_id: 9101, communication: MESSAGE(), jobs: [{ id: 9401, state: 'unknown', operations: ['retry', 'cancel'] }], next_action: 'Check whether the message arrived.' } },
  7209: { stations: ['done', 'current', 'todo', 'todo', 'todo'], state: 'waiting', label: 'Waiting for a decision', read: { stage: 'decide', next_action: 'The PMO Lead decides.' } },
  7210: { stations: ['done', 'done', 'current', 'todo', 'todo'], state: 'action_needed', label: 'Action needed', read: { stage: 'drafted', history: [decision(9001, 'approve', '')], document_version_id: 9101, can_request_communication_review: true, communication: MESSAGE(null), next_action: 'Send the message for review.' } },
  7211: { stations: ['done', 'current', 'todo', 'todo', 'todo'], state: 'waiting', label: 'Waiting for a decision', read: { stage: 'decide', client_decisions: DECIDE, next_action: 'Decide whether to escalate to the client.' } },
  7212: { stations: ['done', 'current', 'todo', 'todo', 'todo'], state: 'waiting', label: 'Waiting for a decision', read: { stage: 'decide', client_decisions: DECIDE, next_action: 'Decide whether to escalate to the client.' } },
  7213: { stations: ['done', 'done', 'done', 'done', 'current'], state: 'action_needed', label: 'Action needed', read: { stage: 'sending', trail: TRAIL('approve'), sending: RECORD(), history: [decision(9001, 'approve', '')], document_version_id: 9101, communication: MESSAGE(), next_action: 'Send the approved note, then record who it went to.' } },
  7214: { stations: ['done', 'done', 'done', 'done', 'current'], state: 'processing', label: 'Processing', read: { stage: 'sending', trail: TRAIL('approve'), sending: RECORD(SENT, [{ id: 9701, text: 'We will sign on Friday.', answered_on: '2026-11-28', by: 'Camala Chelsea', recorded_at: '2026-11-28T10:00:00Z' }]), history: [decision(9001, 'approve', '')], document_version_id: 9101, communication: MESSAGE(), next_action: 'Waiting for the client’s reply.' } },
};

let live = {};
export const resetEscalationLive = () => {
  live = {};
};
const current = (id) => live[id] ?? { stations: START[id].stations, state: START[id].state, label: START[id].label, revision: 8, caseRevision: 41, read: { ...BASE, ...START[id].read } };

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
    tracking_url: `/api/v1/work/${id}/tracking`,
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

const STATION_LABELS = [
  ['problem', 'The problem', 'Tola', true],
  ['decide', 'Decide to escalate', 'the project’s PM or a PMO Lead', false],
  ['draft', 'Draft the message', 'the project’s PM', false],
  ['review', 'Review', 'the PMO Lead', false],
  ['send', 'Send and confirm', 'the project’s PM', false],
];
/** The tracking read's stations as the server walks them (apps/workflows/line_stations.py): the problem, decide, draft, review, send. */
function tracking(id) {
  const c = current(id);
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4102/tracking'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  const stations = STATION_LABELS.map(([key, label, role, agent], i) => ({ key, label, role, agent, status: c.stations[i] }));
  const now = stations.find((s) => s.status === 'current')?.key ?? null;
  const r = c.read;
  const mine = (now === 'decide' && r.client_decisions.length > 0) || (now === 'draft' && r.can_request_communication_review) || (now === 'review' && r.review_verdicts.length > 0) || (now === 'send' && r.sending?.can_record_sent === true);
  const next = now === null ? { text: 'Done. Nothing more is needed on this line.', for_you: false, target: null, button: null } : mine ? { text: r.next_action, for_you: true, target: 'escalation', button: 'Go to the station' } : { text: r.next_action, for_you: false, target: null, button: null };
  return { ...template, work_id: id, line: { stations, current_station: now, closed: false, next_step: next } };
}

const int = (v) => Number.isInteger(v) && v >= 1;
const refused = (field) => [400, { code: 'bad_request', message: 'We could not read that request.', fields: [{ name: field, message: 'This field is missing or not accepted.' }] }];
const invalid = (field, message) => [422, { code: 'invalid', message, fields: [{ name: field, message }] }];
const KEYS = {
  decide_client_action: ['action', 'expected_revision', 'case_revision', 'request_id', 'role', 'verdict', 'note', 'delegated'],
  request_communication_review: ['action', 'expected_revision', 'case_revision', 'version_id'],
  recover_delivery: ['action', 'expected_revision', 'case_revision', 'job_id', 'operation', 'reason'],
  check_original_delivery: ['action', 'expected_revision', 'case_revision'],
  write_again: ['action', 'expected_revision', 'case_revision', 'reason'],
  record_sent: ['action', 'expected_revision', 'case_revision', 'sent_to', 'how', 'sent_on', 'operation_key'],
  record_answer: ['action', 'expected_revision', 'case_revision', 'answer', 'answered_on'],
  review: ['kind', 'expected_revision', 'case_revision', 'version_id', 'verdict', 'note'],
};
const text = (v) => typeof v === 'string' && v.trim() !== '' && v.length <= 4000;

/** A problem with the body (a field name), or null: the contract's exact keys and types. */
function problem(kind, b) {
  // `where` is the one optional field of record_sent
  const keys = Object.keys(b).filter((k) => !(kind === 'record_sent' && k === 'where'));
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
  if (kind === 'write_again') return text(b.reason) ? null : 'reason';
  if (kind === 'record_sent') return text(b.sent_to) && ['email', 'portal', 'by_hand', 'whatsapp', 'other'].includes(b.how) && /^\d{4}-\d{2}-\d{2}$/.test(b.sent_on) ? null : 'sent_to';
  if (kind === 'record_answer') return text(b.answer) && /^\d{4}-\d{2}-\d{2}$/.test(b.answered_on) ? null : 'answer';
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
    after.stations = body.verdict === 'approve' ? ['done', 'done', 'current', 'todo', 'todo'] : body.verdict === 'reject' ? ['done', 'done', 'skipped', 'skipped', 'skipped'] : c.stations;
  } else if (kind === 'request_communication_review') {
    if (body.version_id !== r.document_version_id) return invalid('version_id', 'Send the exact current message.');
    after.read = { ...r, can_request_communication_review: false, review_verdicts: ['approve', 'return'], next_action: 'Review the message.' };
    after.stations = ['done', 'done', 'done', 'current', 'todo'];
  } else if (kind === 'review') {
    if (body.version_id !== r.document_version_id) return invalid('version_id', 'Review the exact current message.');
    if (body.verdict === 'return' && body.note.trim() === '') return invalid('note', 'A note is needed to return.');
    // approving releases the message; a delivery shows only once a receipt is recorded
    after.read = { ...r, review_verdicts: [], next_action: body.verdict === 'approve' ? 'The message is on its way.' : 'The author reworks the message.' };
    after.state = body.verdict === 'approve' ? 'processing' : 'action_needed';
    after.label = body.verdict === 'approve' ? 'Processing' : 'Action needed';
    after.stations = body.verdict === 'approve' ? ['done', 'done', 'done', 'done', 'current'] : ['done', 'done', 'current', 'todo', 'todo'];
    after.read.trail = TRAIL(body.verdict);
    after.read.history = [...r.history];
  } else if (kind === 'recover_delivery') {
    const job = r.jobs.find((j) => j.id === body.job_id);
    if (!job || !job.operations.includes(body.operation)) return invalid('operation', 'That job cannot be changed that way.');
    after.read = { ...r, jobs: [] };
  } else if (kind === 'record_sent') {
    if (!r.sending?.can_record_sent) return [403, BODIES[403]];
    after.read = { ...r, sending: RECORD({ to: body.sent_to, how: body.how, where: body.where ?? null, sent_on: body.sent_on, by: 'Camala Chelsea', recorded_at: NOW }), next_action: 'Waiting for the client’s reply.' };
  } else if (kind === 'record_answer') {
    if (!r.sending?.can_record_answer) return [403, BODIES[403]];
    after.read = { ...r, sending: { ...r.sending, answers: [...r.sending.answers, { id: 9800 + after.revision, text: body.answer, answered_on: body.answered_on, by: 'Camala Chelsea', recorded_at: NOW }] } };
  } else if (kind === 'write_again') {
    if (!r.rework?.can_write_again) return [403, BODIES[403]];
    after.read = { ...r, rework: { ...r.rework, asked: true } };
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
  if (part === '/tracking') return [200, tracking(id)];
  return [200, escalation(id)];
}
