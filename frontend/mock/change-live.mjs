// F-112: the change request (SCR-31, part 1) in the live shapes of contract 1.26.x: GET|POST /work/{id}/change (assess, decide, authorize)
// and GET|POST /projects/{case_id}/ordinary-changes (capture). Integer ids 4901 to 4912, 4999 and (F-112B) 7701 to 7711 only; every other id falls through.
// (The spec named 4201 to 4208; those are taken, so the fixtures are 4901 to 4912 in the same order.) Sample data; no business rules.
// 4901 Normal, impact, 3 of 4 recorded, Security open; 4902 deciding (Client and Engineering Lead rows open); 4903 a Client rejection;
// 4904 all approved, can authorise with two choices; 4905 read only for the caller; 4906 authorised; 4907 at the notice step; 4908 no
// proof recorded; 4909 conflict (the first decision answers 409 and someone else has decided); 4910 a stage outside the eight codes (and no listed change has its version, so no reference);
// 4911 two deciders only; 4912 no assessment recorded yet; 4999 not found.
// F-112B (ids 7701 to 7711, steps 2 to 5): 7701 notice under review (queued job); 7702 notice delivered (receipt 501); 7703 a failed job that can
// be retried; 7704 execution with three proofs; 7705 execution with none; 7706 go-live note under review; 7707 go-live note delivered (receipt 502);
// 7708 can close (receipts 501 and 502); 7709 cannot close; 7710 closed (closure 77, can restart); 7711 closed, no restart; 7799 not found.
// F-142 (ids 14201 to 14203; GET and POST /work/{id}/staff-records): 14201 deciding, the Engineering Lead and Client steps; the person may record
// the Engineering Lead (approve or return) and the Client step is held (no Project Manager assigned); 14202 the person may not record (only Tunde Bello);
// 14203 an Engineering Lead decision already recorded (history).
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): a status number answers every route with it; w403, w403csrf, w409,
// w422, w429, w503, w500 answer the writes; wdrop (the write ran, the answer is lost) and wdrop0 (the answer is lost, nothing ran).
import { idOf } from './projects.mjs';
import { workLive } from './work-live.mjs';

export const CHANGE_PATH = /^\/api\/v1\/(?:work\/(49(?:0[1-9]|1[0-3]|99)|77\d\d|142\d\d)(\/change|\/staff-records|\/tracking)?|projects\/([^/]+)\/ordinary-changes)$/;

const NOW = '2026-11-26T09:00:00Z';
const caseOf = (id) => `00000000-0000-4000-8000-00000000${id}`;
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
  w403: [403, { code: 'forbidden', message: 'Only the assigned people can record this.' }],
  w403csrf: [403, CSRF_FAILED],
  w409: [409, BODIES[409]],
  w422: [422, BODIES[422]],
  w429: [429, BODIES[429]],
  w503: [503, BODIES[503]],
  w500: [500, { code: 'server_error', message: 'Something broke.' }],
};

const EVIDENCE = [{ id: 7901, version: 1, kind: 'security_assessment' }, { id: 7902, version: 2, kind: 'meeting_minutes' }];
const row = (team, recorded, summary = null, effort = null, id = null) => ({ team, status: recorded ? 'Recorded' : 'Missing', assessment_id: recorded ? id : null, summary, effort, cost_impact: recorded ? team === 'Engineering' : null, timeline_impact: recorded ? false : null, client_facing: recorded ? null : null, recorded_by: recorded ? 'Ada Okafor' : null, recorded_at: recorded ? NOW : null });
const IMPACT_3 = [row('Engineering', true, '4 person-days · no impact on go-live', '4', 801), row('QA', true, '1 day of regression testing', '1', 802), row('Infra', true, 'Not needed for this change', null, 803), row('Security', false)];
const IMPACT_4 = IMPACT_3.map((r) => (r.team === 'Security' ? row('Security', true, 'Uses the existing SMS provider.', '0.5', 804) : r));
const decider = (role, status, verdicts = []) => ({ role, status, verdicts });
const FIVE_APPROVED = [decider('Product', 'Approved'), decider('Engineering', 'Approved'), decider('Client', 'Approved'), decider('Engineering Lead', 'Approved'), decider('Security Manager', 'Approved')];

const change = (patch = {}) => ({
  expected_revision: 6,
  case_revision: 41,
  change_id: 301,
  change_version_id: 1,
  category: 'Normal',
  stage: 'impact',
  finding: '',
  next_action: 'Record the Security assessment.',
  authorization_id: null,
  authorization_choices: [],
  impact: IMPACT_3,
  assessors: [],
  decisions: [],
  documents: [],
  evidence: EVIDENCE,
  can_close: false,
  closure_id: null,
  can_restart: false,
  can_authorize: false,
  commercial_required: false,
  repricing_note: null,
  logged_by: 'Logged by Ada Okafor · PMO Lead',
  deployment_authorized: false,
  jobs: [],
  ...patch,
});

const DOC = (id, purpose, verdicts = [], receipt_ids = []) => ({ id, purpose, verdicts, receipt_ids });
const THREE = ['approve', 'return', 'reject'];
const PROOFS_3 = [...EVIDENCE, { id: 7903, version: 1, kind: 'signature' }];
const later = (patch) => change({ impact: IMPACT_4, decisions: FIVE_APPROVED, authorization_id: 7001, evidence: PROOFS_3, ...patch });

const CHANNELS = ['email', 'meeting', 'phone', 'document'];
const stepOf = (role, patch = {}) => ({
  key: `change:${role}`, for_role: role, label: `${role} decision`, status: 'Waiting', can_record: true, recorders: ['Amara Eze'], held_reason: null,
  url: '', action: 'record_change_decision', verdicts: ['approve', 'return'], channels: CHANNELS, ...patch,
});
const HELD_CLIENT = stepOf('Client', { can_record: false, held_reason: 'No Project Manager with change decision access is assigned to this project, so no one may record these decisions yet. Ask the process owner to assign one.', verdicts: [] });
const staffChange = (version, steps, records = [], rows) =>
  change({ change_version_id: version, stage: 'authorization', impact: IMPACT_4, next_action: 'Record the Engineering Lead and Client decisions.', decisions: rows ?? [decider('Product', 'Approved'), decider('Engineering', 'Approved')], staff: { steps, records } });

const START = {
  14201: staffChange(41, [stepOf('Engineering Lead'), HELD_CLIENT]),
  14202: staffChange(42, [stepOf('Engineering Lead', { can_record: false, recorders: ['Tunde Bello'], verdicts: [] })]),
  14203: staffChange(43, [stepOf('Engineering Lead', { status: 'Approved', can_record: false, recorders: ['Amara Eze'], verdicts: [] })], [
    { id: 61, for_role: 'Engineering Lead', outcome: 'approve', reported_by: 'Kemi Adeyemi', reported_at: '2026-12-01T09:30:00Z', received_via: 'email', evidence_id: 7901, recorded_by: 'Tunde Bello', recorded_at: '2026-12-01T10:00:00Z', label: 'Recorded by Tunde Bello for Engineering Lead' },
  ]),
  7701: later({ change_version_id: 21, stage: 'notice', documents: [DOC(8101, 'notice', THREE)], jobs: [{ id: 9101, status: 'queued', can_retry: false }], next_action: 'Review the change notice.' }),
  7702: later({ change_version_id: 22, stage: 'notice', documents: [DOC(8102, 'notice', [], [501])], jobs: [{ id: 9102, status: 'delivered', can_retry: false }], next_action: 'The change notice has a receipt.' }),
  7703: later({ change_version_id: 23, stage: 'notice', documents: [DOC(8103, 'notice', [], [])], jobs: [{ id: 9103, status: 'failed', can_retry: true }], next_action: 'The notice job failed.' }),
  7704: later({ change_version_id: 24, stage: 'execution', documents: [DOC(8104, 'notice', [], [501])], next_action: 'Record the execution evidence.' }),
  7705: later({ change_version_id: 25, stage: 'execution', evidence: [], documents: [DOC(8105, 'notice', [], [501])], next_action: 'Record the execution evidence.' }),
  7706: later({ change_version_id: 26, stage: 'go_live', documents: [DOC(8106, 'notice', [], [501]), DOC(8206, 'go_live', THREE)], next_action: 'Review the go-live note.' }),
  7707: later({ change_version_id: 27, stage: 'go_live', documents: [DOC(8107, 'notice', [], [501]), DOC(8207, 'go_live', [], [502])], jobs: [{ id: 9107, status: 'delivered', can_retry: false }], next_action: 'The go-live note has a receipt.' }),
  7708: later({ change_version_id: 28, stage: 'signatures', can_close: true, documents: [DOC(8108, 'notice', [], [501]), DOC(8208, 'go_live', [], [502])], next_action: 'Record the PM and client signatures.' }),
  7709: later({ change_version_id: 29, stage: 'signatures', can_close: false, documents: [DOC(8109, 'notice', [], [501]), DOC(8209, 'go_live', [], [502])], next_action: 'Waiting for the signatures.' }),
  7710: later({ change_version_id: 30, stage: 'complete', closure_id: 77, can_restart: true, documents: [DOC(8110, 'notice', [], [501]), DOC(8210, 'go_live', [], [502])], next_action: 'The change is closed.' }),
  7711: later({ change_version_id: 31, stage: 'complete', closure_id: 77, can_restart: false, documents: [DOC(8111, 'notice', [], [501]), DOC(8211, 'go_live', [], [502])], next_action: 'The change is closed.' }),
  4901: change({ assessors: ['Security'], decisions: [decider('Product', 'Not yet'), decider('Client', 'Not yet'), decider('Engineering Lead', 'Not yet')] }),
  4902: change({
    change_version_id: 2,
    stage: 'authorization',
    impact: IMPACT_4,
    next_action: 'Record the Client and Engineering Lead decisions.',
    decisions: [decider('Product', 'Approved'), decider('Engineering', 'Approved'), decider('Client', 'Waiting', ['approve', 'return', 'reject']), decider('Engineering Lead', 'Waiting', ['approve']), decider('Security Manager', 'Waiting')],
  }),
  4903: change({ change_version_id: 3, stage: 'authorization', impact: IMPACT_4, finding: 'The client did not approve this change.', next_action: 'Log a new change if it is still needed.', decisions: [decider('Product', 'Approved'), decider('Client', 'Rejected')] }),
  4904: change({ change_version_id: 4, stage: 'authorization', impact: IMPACT_4, next_action: 'Record the authorisation.', decisions: FIVE_APPROVED, can_authorize: true, authorization_choices: [11, 12] }),
  4905: change({ change_version_id: 5, decisions: [decider('Product', 'Waiting'), decider('Client', 'Waiting')], next_action: 'Waiting for the assessments.' }),
  4906: change({ change_version_id: 6, stage: 'notice', impact: IMPACT_4, decisions: FIVE_APPROVED, authorization_id: 7001, next_action: 'The change notice is the next step.' }),
  4913: change({ change_version_id: 13, stage: 'authorization', impact: IMPACT_4, next_action: 'Record the authorisation.', decisions: FIVE_APPROVED, can_authorize: true, commercial_required: true }),
  4907: change({ change_version_id: 7, stage: 'notice', impact: IMPACT_4, decisions: [decider('Product', 'Approved'), decider('Engineering', 'Approved')], next_action: 'The change notice is the next step.', can_authorize: false }),
  4908: change({ change_version_id: 8, assessors: ['Security'], evidence: [], decisions: [decider('Product', 'Waiting', ['approve', 'return', 'reject'])] }),
  4909: change({ change_version_id: 9, stage: 'authorization', impact: IMPACT_4, next_action: 'Record the Product decision.', decisions: [decider('Product', 'Waiting', ['approve', 'return'])], conflictOnce: true }),
  4910: change({ change_version_id: 10, stage: 'review_pending', impact: IMPACT_4, decisions: [], next_action: 'Waiting.' }),
  4911: change({ change_version_id: 11, stage: 'authorization', impact: IMPACT_4, decisions: [decider('Product', 'Waiting', ['approve']), decider('Engineering', 'Waiting', ['approve'])], next_action: 'Record the Product and Engineering decisions.' }),
  4912: change({ change_version_id: 12, stage: 'source', impact: [], assessors: ['Engineering', 'QA', 'Infra', 'Security'], next_action: 'Record the four assessments.' }),
};

// per work id: the change as the writes left it; reset with the mock
let live = {};
let nextRecord = 900;
// per case (P-nnnn): the changes logged here and the case revision
let logged = {};
export const resetChangeLive = () => {
  live = {};
  logged = {};
  nextRecord = 900;
};
const current = (id) => live[id] ?? START[id];
const strip = (c) => Object.fromEntries(Object.entries(c).filter(([k]) => !['conflictOnce', 'recordedKinds', 'closedKeys', 'staff'].includes(k)));

const item = (id) => {
  const c = current(id);
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4101'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  return {
    ...template,
    id,
    case_id: caseOf(id),
    title: 'Add SMS appointment reminders',
    line: 'pmo-change/v1',
    state: 'action_needed',
    status_label: 'Action needed',
    reference: 'CHG-0031',
    output_url: null,
    tracking_url: `/api/v1/work/${id}/tracking`,
    agent: null,
    verified_at: null,
    updated_at: NOW,
    django_url: `/work/${id}/`,
    api_url: `/api/v1/work/${id}`,
    revision: c.expected_revision,
    case_revision: c.case_revision,
    panels: [{ key: 'change', url: `/api/v1/work/${id}/change`, contract_path: '/api/v1/work/{work_id}/change' }],
  };
};

/** The tracking read's stations, from the change as the server walks it (apps/workflows/line_stations.py): seven stations, the logged change always done. */
const ORDER = ['impact', 'authorization', 'notice', 'execution', 'go_live', 'signatures', 'complete'];
function tracking(id) {
  const c = current(id);
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4102/tracking'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  const at = ORDER.indexOf(c.stage);
  const decided = at > 1 || (at === 1 && c.decisions.length > 0 && c.decisions.every((d) => /^approve/i.test(d.status)));
  const done = { change: true, impact: at > 0, decide: decided, authorize: at > 1, notice: at > 2, execution: at > 4, close: false };
  let current_station = null;
  const stations = [['change', 'The change', 'the project’s PM'], ['impact', 'Impact', 'Engineering, QA, Infra and Security (recorded by the PM)'], ['decide', 'Decide', 'the deciders'], ['authorize', 'Authorise', 'the change authoriser'], ['notice', 'Change notice', 'the PMO Lead'], ['execution', 'Execution and evidence', 'the PM with Engineering and QA'], ['close', 'Close with signatures', 'the PM']].map(([key, label, role]) => {
    let status;
    if (current_station === null && done[key] !== true) {
      current_station = key;
      status = 'current';
    } else status = current_station === null ? 'done' : 'todo';
    return { key, label, role, agent: false, status };
  });
  if (c.closure_id !== null) {
    current_station = null;
    for (const st of stations) st.status = 'done';
  }
  const next = current_station === null ? { text: 'Done. Nothing more is needed on this line.', for_you: false, target: null, button: null } : { text: c.next_action, for_you: true, target: null, button: null };
  return { ...template, work_id: id, line: { stations, current_station, closed: false, next_step: next } };
}

const int = (v) => Number.isInteger(v) && v >= 1;
const text = (v, max) => typeof v === 'string' && v.trim() !== '' && v.length <= max;
const TEAM = ['Engineering', 'QA', 'Infra', 'Security'];
const ROLE = ['Product', 'Engineering', 'Client', 'Engineering Lead', 'Security Manager'];
const NULL_BOOL = (v) => v === null || typeof v === 'boolean';
const OUTPUTS = ['discipline', 'timeline', 'cost_resource', 'risk', 'dependency'];
const KEYS = {
  assess: ['action', 'expected_revision', 'case_revision', 'change_version_id', 'contributor', 'cost_impact', 'timeline_impact', 'client_facing', 'evidence', 'note', 'production_impact', 'scope_items', 'outputs', 'effort_person_days', 'proof_upload'],
  decide: ['action', 'expected_revision', 'case_revision', 'change_version_id', 'role', 'verdict', 'evidence', 'note'],
  authorize: ['action', 'expected_revision', 'case_revision', 'change_version_id', 'commercial'],
  document_review: ['action', 'expected_revision', 'case_revision', 'change_version_id', 'version_id', 'verdict', 'note'],
  execution: ['action', 'expected_revision', 'case_revision', 'change_version_id', 'kind', 'evidence', 'note', 'scope_items', 'dossier_id', 'candidate_id'],
  close: ['action', 'expected_revision', 'case_revision', 'change_version_id', 'receipt_id', 'pm_signature_id', 'client_signature_id', 'note', 'operation_key', 'mode', 'pm_signature', 'client_signature'],
  operate_delivery: ['action', 'expected_revision', 'case_revision', 'change_version_id', 'job_id', 'operation', 'reason'],
  restart: ['action', 'expected_revision', 'case_revision', 'change_version_id', 'reason'],
};
const KINDS = ['plan_updated', 'implemented', 'testing_validated', 'documentation_updated'];
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const SIGNED_AT = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$/;
const signature = (v) => v && typeof v === 'object' && ['source_system', 'source_reference', 'decision_id', 'decision_version', 'signer_reference'].every((k) => text(v[k], 4000)) && typeof v.signed_at === 'string' && SIGNED_AT.test(v.signed_at) && Object.keys(v).length === 6;

/** A problem with the body (a field name), or null. The contract's exact keys and types; every key is required. */
function problem(body) {
  const allowed = KEYS[body.action];
  if (!allowed) return 'action';
  if (Object.keys(body).length !== allowed.length || !allowed.every((k) => k in body)) return Object.keys(body).find((k) => !allowed.includes(k)) ?? allowed.find((k) => !(k in body));
  for (const k of ['expected_revision', 'case_revision', 'change_version_id']) if (!int(body[k])) return k;
  if (body.action === 'assess') {
    if (!TEAM.includes(body.contributor)) return 'contributor';
    for (const k of ['cost_impact', 'timeline_impact', 'client_facing', 'production_impact']) if (!NULL_BOOL(body[k])) return k;
    if (!int(body.evidence)) return 'evidence';
    if (!text(body.note, 4000)) return 'note';
    const s = body.scope_items;
    if (s !== null && !(Array.isArray(s) && s.length <= 100 && s.every((x) => text(x, 240)))) return 'scope_items';
    const o = body.outputs;
    if (o !== null && !(o && typeof o === 'object' && Object.keys(o).length === 5 && OUTPUTS.every((k) => k in o && (o[k] === null || text(o[k], 4000))))) return 'outputs';
    if (body.effort_person_days !== null && !(typeof body.effort_person_days === 'string' && body.effort_person_days.length <= 32)) return 'effort_person_days';
    if (body.proof_upload !== null && !int(body.proof_upload)) return 'proof_upload';
  } else if (body.action === 'document_review') {
    if (!int(body.version_id)) return 'version_id';
    if (!['approve', 'return', 'reject'].includes(body.verdict)) return 'verdict';
    if (!text(body.note, 4000)) return 'note';
  } else if (body.action === 'execution') {
    if (!KINDS.includes(body.kind)) return 'kind';
    if (!int(body.evidence)) return 'evidence';
    if (!text(body.note, 4000)) return 'note';
    const s = body.scope_items;
    if (s !== null && !(Array.isArray(s) && s.length <= 100 && s.every((x) => text(x, 240)))) return 'scope_items';
    for (const k of ['dossier_id', 'candidate_id']) if (body[k] !== null && !int(body[k])) return k;
  } else if (body.action === 'close') {
    for (const k of ['receipt_id', 'pm_signature_id']) if (!int(body[k])) return k;
    if (body.client_signature_id !== null && !int(body.client_signature_id)) return 'client_signature_id';
    if (!text(body.note, 4000)) return 'note';
    if (typeof body.operation_key !== 'string' || !UUID.test(body.operation_key)) return 'operation_key';
    if (!['signed', 'owner_applicability'].includes(body.mode)) return 'mode';
    if (!signature(body.pm_signature)) return 'pm_signature';
    if (body.client_signature !== null && !signature(body.client_signature)) return 'client_signature';
  } else if (body.action === 'operate_delivery') {
    if (!int(body.job_id)) return 'job_id';
    if (!['cancel', 'retry'].includes(body.operation)) return 'operation';
    if (!text(body.reason, 4000)) return 'reason';
  } else if (body.action === 'restart') {
    if (!text(body.reason, 2000)) return 'reason';
  } else if (body.action === 'decide') {
    if (!ROLE.includes(body.role)) return 'role';
    if (!['approve', 'return', 'reject'].includes(body.verdict)) return 'verdict';
    if (!int(body.evidence)) return 'evidence';
    if (!text(body.note, 4000)) return 'note';
  } else if (body.commercial !== null && !int(body.commercial)) return 'commercial';
  return null;
}

const refused = (field) => [400, { code: 'bad_request', message: 'We could not read that request.', fields: [{ name: field, message: 'This field is missing or not accepted.' }] }];
const invalid = (field, message) => [422, { code: 'invalid', message, fields: [{ name: field, message }] }];

function write(id, scenario, csrfOk, rawBytes) {
  const c = current(id);
  if (!c) return [404, BODIES[404]];
  if (!csrfOk) return [403, CSRF_FAILED];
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
  if (c.conflictOnce && body.action === 'decide') {
    // someone else decided: the revisions move on, the row has no verdicts, and the next read shows it
    live[id] = { ...c, conflictOnce: false, expected_revision: c.expected_revision + 1, case_revision: c.case_revision + 1, decisions: c.decisions.map((d) => ({ ...d, status: 'Approved', verdicts: [] })), next_action: 'Record the authorisation.' };
    return [409, BODIES[409]];
  }
  if (body.expected_revision !== c.expected_revision || body.case_revision !== c.case_revision || body.change_version_id !== c.change_version_id || scenario === 'w409') return [409, BODIES[409]];
  const next = { ...c };
  if (body.action === 'assess') {
    if (!c.assessors.includes(body.contributor)) return invalid('contributor', 'This team’s assessment isn’t open to you.');
    if (!c.evidence.some((e) => e.id === body.evidence)) return invalid('evidence', 'Choose a listed proof.');
    nextRecord += 1;
    const rows = TEAM.map((team) => (team === body.contributor ? row(team, true, body.note, body.effort_person_days, nextRecord) : (c.impact.find((r) => r.team === team) ?? row(team, false))));
    next.impact = rows;
    next.assessors = c.assessors.filter((t) => t !== body.contributor);
    if (rows.every((r) => r.assessment_id !== null) && c.stage !== 'authorization') next.stage = 'authorization';
  } else if (body.action === 'decide') {
    const d = c.decisions.find((x) => x.role === body.role);
    if (!d || !d.verdicts.includes(body.verdict)) return invalid('verdict', 'This decision isn’t open to you.');
    if (!c.evidence.some((e) => e.id === body.evidence)) return invalid('evidence', 'Choose a listed proof.');
    const status = { approve: 'Approved', return: 'Returned', reject: 'Rejected' }[body.verdict];
    // a rejection closes the change: no other decision stays open
    next.decisions = c.decisions.map((x) => (x.role === body.role ? { ...x, status, verdicts: [] } : body.verdict === 'reject' ? { ...x, verdicts: [] } : x));
    if (next.decisions.every((x) => x.status === 'Approved')) {
      next.can_authorize = true;
      next.authorization_choices = [11, 12];
    }
  } else if (body.action === 'document_review') {
    const doc = c.documents.find((d) => d.id === body.version_id);
    if (!doc || !doc.verdicts.includes(body.verdict)) return invalid('verdict', 'This review isn’t open to you.');
    next.documents = c.documents.map((d) => (d === doc ? { ...d, verdicts: [] } : d));
  } else if (body.action === 'execution') {
    if (c.stage !== 'execution') return invalid('kind', 'Execution isn’t the current step.');
    if (!c.evidence.some((e) => e.id === body.evidence)) return invalid('evidence', 'Choose a listed proof.');
    next.recordedKinds = [...new Set([...(c.recordedKinds ?? []), body.kind])];
    if (next.recordedKinds.length === KINDS.length) {
      next.stage = 'go_live';
      next.documents = [...c.documents, DOC(8300 + id, 'go_live', THREE)];
    }
  } else if (body.action === 'close') {
    if ((c.closedKeys ?? []).includes(body.operation_key)) return [201, { work_id: id, state: 'action_needed', revision: c.expected_revision, record_id: 77 }];
    if (!c.can_close || c.closure_id !== null) return invalid('mode', 'The change can’t be closed yet.');
    if (!c.documents.some((d) => d.receipt_ids.includes(body.receipt_id))) return invalid('receipt_id', 'Choose a listed receipt.');
    for (const k of ['pm_signature_id', 'client_signature_id']) if (body[k] !== null && !c.evidence.some((e) => e.id === body[k])) return invalid(k, 'Choose a listed proof.');
    if (body.mode === 'signed' && (body.client_signature_id === null || body.client_signature === null)) return invalid('client_signature_id', 'A client signature is needed.');
    next.closedKeys = [...(c.closedKeys ?? []), body.operation_key];
    next.closure_id = 77;
    next.can_close = false;
    next.can_restart = true;
    next.stage = 'complete';
    next.next_action = 'The change is closed.';
  } else if (body.action === 'operate_delivery') {
    const job = c.jobs.find((j) => j.id === body.job_id);
    if (!job) return invalid('job_id', 'This job isn’t listed.');
    if (body.operation === 'retry' && !job.can_retry) return invalid('operation', 'This job can’t be retried.');
    next.jobs = c.jobs.map((j) => (j === job ? { ...j, status: body.operation === 'retry' ? 'queued' : 'cancelled', can_retry: false } : j));
  } else if (body.action === 'restart') {
    if (!c.can_restart) return invalid('reason', 'The change can’t be restarted.');
    next.stage = 'authorization';
    next.closure_id = null;
    next.can_restart = false;
    next.can_close = false;
    next.next_action = 'Record the decisions again.';
  } else {
    if (!c.can_authorize || c.authorization_id !== null) return invalid('commercial', 'The authorisation isn’t open to you.');
    if (body.commercial !== null && !c.authorization_choices.includes(body.commercial)) return invalid('commercial', 'Choose a listed commercial item.');
    next.authorization_id = 7100 + id - 4900;
    next.can_authorize = false;
    next.stage = 'notice';
    next.next_action = 'The change notice is the next step.';
  }
  next.expected_revision = c.expected_revision + 1;
  next.case_revision = c.case_revision + 1;
  live[id] = next;
  if (scenario === 'wdrop') return ['drop'];
  return [201, { work_id: id, state: 'action_needed', revision: next.expected_revision, record_id: nextRecord + 1 }];
}

// ---- the project's change list: GET and POST /projects/{case_id}/ordinary-changes ----

const CAPTURE = ['action', 'case_revision', 'reference', 'category', 'module', 'description', 'reason', 'evidence_id'];
const caseState = (caseId) => {
  const worked = /^P-49(\d\d)$/.exec(caseId);
  if (!logged[caseId]) {
    const wid = worked ? 4900 + Number(worked[1]) : null;
    const seeded = wid && START[wid] ? [{ id: 301, version_id: wid === 4910 ? 999 : START[wid].change_version_id, reference: 'CR-0031', category: START[wid].category, module: 'Appointments', description: 'Add SMS appointment reminders' }] : [];
    logged[caseId] = { case_revision: 12, records: seeded };
  }
  return logged[caseId];
};
const register = (caseId) => {
  const s = caseState(caseId);
  return { case_revision: s.case_revision, records: s.records, evidence: EVIDENCE, catalogue: [], catalogue_finding: '' };
};
function capture(caseId, scenario, csrfOk, rawBytes) {
  if (!csrfOk) return [403, CSRF_FAILED];
  let body;
  try {
    body = JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return [400, BODIES[400]];
  }
  if (body.action !== 'capture') return refused('action');
  if (Object.keys(body).length !== CAPTURE.length || !CAPTURE.every((k) => k in body)) return refused(Object.keys(body).find((k) => !CAPTURE.includes(k)) ?? CAPTURE.find((k) => !(k in body)));
  if (!int(body.case_revision)) return refused('case_revision');
  if (!text(body.reference, 160)) return refused('reference');
  if (!['Standard', 'Normal'].includes(body.category)) return refused('category');
  if (!text(body.module, 160)) return refused('module');
  for (const k of ['description', 'reason']) if (!text(body[k], 4000)) return refused(k);
  if (!int(body.evidence_id)) return refused('evidence_id');
  if (scenario === 'wdrop0') return ['drop'];
  if (SCENARIO[scenario]) return SCENARIO[scenario];
  const s = caseState(caseId);
  if (body.case_revision !== s.case_revision) return [409, BODIES[409]];
  if (!EVIDENCE.some((e) => e.id === body.evidence_id)) return invalid('evidence_id', 'Choose a listed proof.');
  if (s.records.some((r) => r.reference === body.reference)) return invalid('reference', 'This reference is already used.');
  nextRecord += 1;
  s.records = [{ id: nextRecord, version_id: nextRecord, reference: body.reference, category: body.category, module: body.module, description: body.description }, ...s.records];
  s.case_revision += 1;
  if (scenario === 'wdrop') return ['drop'];
  return [201, { id: nextRecord, case_revision: s.case_revision }];
}

// ---- the steps staff record for roles with no login: GET and POST /work/{id}/staff-records ----

const STAFF_KEYS = ['action', 'expected_revision', 'case_revision', 'change_version_id', 'role', 'verdict', 'reported_by', 'reported_at', 'received_via', 'evidence_id', 'note'];
const staffRead = (id) => {
  const c = current(id);
  const url = `/api/v1/work/${id}/staff-records`;
  return { expected_revision: c.expected_revision, case_revision: c.case_revision, line: 'change', steps: (c.staff?.steps ?? []).map((s) => ({ ...s, url })), records: c.staff?.records ?? [] };
};
function staffWrite(id, scenario, csrfOk, rawBytes) {
  const c = current(id);
  if (!c.staff) return [404, BODIES[404]];
  if (!csrfOk) return [403, CSRF_FAILED];
  let body;
  try {
    body = JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return [400, BODIES[400]];
  }
  if (body.action !== 'record_change_decision') return refused('action');
  if (Object.keys(body).length !== STAFF_KEYS.length || !STAFF_KEYS.every((k) => k in body)) return refused(Object.keys(body).find((k) => !STAFF_KEYS.includes(k)) ?? STAFF_KEYS.find((k) => !(k in body)));
  for (const k of ['expected_revision', 'case_revision', 'change_version_id', 'evidence_id']) if (!int(body[k])) return refused(k);
  if (!['approve', 'return', 'reject'].includes(body.verdict)) return refused('verdict');
  if (!CHANNELS.includes(body.received_via)) return refused('received_via');
  if (!text(body.reported_by, 160)) return refused('reported_by');
  if (!text(body.note, 4000)) return refused('note');
  if (typeof body.reported_at !== 'string' || Number.isNaN(Date.parse(body.reported_at))) return refused('reported_at');
  if (scenario === 'wdrop0') return ['drop'];
  if (SCENARIO[scenario]) return SCENARIO[scenario];
  if (body.expected_revision !== c.expected_revision || body.case_revision !== c.case_revision || body.change_version_id !== c.change_version_id) return [409, BODIES[409]];
  const step = c.staff.steps.find((s) => s.for_role === body.role);
  if (!step || !step.can_record || !step.verdicts.includes(body.verdict)) return invalid('role', 'This decision isn’t open to you.');
  if (!c.evidence.some((e) => e.id === body.evidence_id)) return invalid('evidence_id', 'Choose proof available on this project.');
  nextRecord += 1;
  const record = { id: nextRecord, for_role: body.role, outcome: body.verdict, reported_by: body.reported_by, reported_at: body.reported_at, received_via: body.received_via, evidence_id: body.evidence_id, recorded_by: 'Amara Eze', recorded_at: NOW, label: `Recorded by Amara Eze for ${body.role}` };
  const status = { approve: 'Approved', return: 'Returned', reject: 'Rejected' }[body.verdict];
  live[id] = {
    ...c,
    expected_revision: c.expected_revision + 1,
    case_revision: c.case_revision + 1,
    decisions: [...c.decisions.filter((d) => d.role !== body.role), decider(body.role, status)],
    staff: { steps: c.staff.steps.map((s) => (s === step ? { ...s, status, can_record: false, verdicts: [] } : s)), records: [record, ...c.staff.records] },
  };
  if (scenario === 'wdrop') return ['drop'];
  return [201, { work_id: id, state: 'action_needed', revision: live[id].expected_revision, record_id: nextRecord }];
}

/** One change read or write. `scenario` is the cookie or header value. */
export function changeLive({ method, url, scenario, csrfOk, persona, rawBytes }) {
  const found = CHANGE_PATH.exec(url.pathname);
  const status = Number(scenario);
  if (BODIES[status]) return [status, BODIES[status]];
  if (persona === 'none') return [404, BODIES[404]];
  if (found[3] !== undefined) {
    // a project may be named by its UUID or its P-nnnn id
    const caseId = idOf(decodeURIComponent(found[3]));
    if (method === 'post') return capture(caseId, scenario, csrfOk, rawBytes);
    return method === 'get' ? [200, register(caseId)] : [405, { code: 'method_not_allowed', message: 'Not allowed.' }];
  }
  const id = Number(found[1]);
  if (id === 4999 || !START[id]) return [404, BODIES[404]];
  if (method === 'post') return found[2] === '/staff-records' ? staffWrite(id, scenario, csrfOk, rawBytes) : found[2] ? write(id, scenario, csrfOk, rawBytes) : [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (!found[2]) return [200, item(id)];
  if (found[2] === '/staff-records') return [200, staffRead(id)];
  if (found[2] === '/tracking') return [200, tracking(id)];
  return [200, strip(current(id))];
}
