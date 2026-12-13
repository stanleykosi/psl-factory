// F-97: the engagement and planning panels in the live shapes of contract 1.26.x (GET /work/{id}, GET|POST /work/{id}/engagement,
// GET /work/{id}/planning-owner-requests, and the project's engagement-intake, planning and planning/source-clarifications reads).
// Integer ids 4650 to 4658 only; every other id falls through to work-live.mjs. Sample data; no business rules.
// 4650 engagement open to confirm the PM, 4651 open to record details (and re-check), 4652 open to register, 4653 registered with its
// planning handoff, 4654 held (no step open, a finding), 4655 planning with five departments (changed effort, unknown effort, one waiting)
// and an unassigned owner, 4656 planning whose packet read is not available to the person, 4657 planning with no department asked yet.
// (The server turns a project's UUID into its P-nnnn form before routing, so the project reads are matched in both forms.)
// A scenario that is a status answers every route here with it; 'w409' and 'w422' answer only the engagement write.
import { workLive } from './work-live.mjs';

export const ENGAGEMENT_PATH = /^\/api\/v1\/(?:work\/(46[56][0-9])(\/engagement|\/planning-owner-requests|\/tracking)?|projects\/(?:00000000-0000-4000-8000-00000000|P-)(46[56][0-9])\/(engagement-intake|planning|planning\/source-clarifications))$/;

const NOW = '2026-11-25T09:00:00Z';
const caseOf = (id) => `00000000-0000-4000-8000-00000000${id}`;
const BODIES = {
  400: { code: 'bad_request', message: 'We could not read that request.' },
  401: { code: 'not_signed_in', message: 'Sign in to continue.' },
  403: { code: 'forbidden', message: 'Your role does not allow this.' },
  404: { code: 'not_found', message: 'This record is unavailable.' },
  409: { code: 'stale_revision', message: 'Someone changed this since you opened it.' },
  422: { code: 'invalid', message: 'The request was not accepted.', fields: [{ name: 'evidence_id', message: 'Choose a current source.' }] },
  429: { code: 'rate_limited', message: 'Too many requests.' },
  503: { code: 'unavailable', message: 'A dependency is unavailable.' },
};
const CSRF_FAILED = { code: 'csrf_failed', message: 'Your session check failed. Reload and try again.' };

const ROLES = ['PM', 'PMO Lead', 'Head of PMO'];
const PROOFS = [
  { id: 50, version: 2, kind: 'engagement_source' },
  { id: 47, version: 1, kind: 'product_input' },
  { id: 44, version: 1, kind: 'plan' },
];
const MANAGERS = [
  { id: 31, name: 'Tunde Bello' },
  { id: 32, name: 'Amaka Obi' },
];

const engagement = (id, patch) => ({
  expected_revision: 5,
  case_revision: 89,
  capture: { id: 1, route: 'A', reference: 'PSL-DEMO-KORA', evidence_id: 50, rfp_disposition_id: 1 },
  assignment_id: null,
  registration_id: null,
  planning_work_id: null,
  planning_receipt_id: null,
  planning_packet_id: null,
  finding: '',
  actions: [],
  assignment_automatic: false,
  assignment_roles: ROLES,
  registration_roles: ROLES,
  managers: MANAGERS,
  source_proofs: PROOFS,
  project: { label: 'Kora Logistics · fleet tracker', url: `/api/v1/projects/${caseOf(id)}` },
  planning: { label: 'Project planning', url: `/api/v1/projects/${caseOf(id)}/planning` },
  packet_sources: [
    { key: 'scope', label: 'Engagement source', evidence_id: 50, url: null },
    { key: 'price', label: 'Agreed price', evidence_id: null, url: null },
  ],
  details: null,
  project_contact_id: 12,
  registration_needs: { planned_start: true, brief: true, client_contact: true },
  // 10 Dec 2026 (API 1.97.0): what the L04 station boards show
  project_name: 'Kora Logistics · fleet tracker',
  client_name: 'Kora Logistics',
  contact: { id: 12, name: 'Adaora Nwosu', role: 'Operations Director', client_name: 'Kora Logistics Ltd', email: 'adaora@example.invalid' },
  contract_total: '28600000.00',
  contract_currency: 'NGN',
  billing_stage_count: 3,
  pm: null,
  steps: { details: null, assignment: null, registration: null },
  ...patch,
});
const BY = { at: '2026-12-09T16:20:00Z', by: 'Camala Chelsea' };
const PM = { name: 'Camala Chelsea', role: 'PM' };
const DETAILS = { id: 9, reference: 'PSL-DEMO-KORA', brief: 'Fleet tracking', plan_id: 44, evidence_id: 50, planned_start: '2026-12-01', contact_id: 12 };
const START = {
  4650: engagement(4650, { actions: ['assign'] }),
  4651: engagement(4651, { assignment_id: 2, pm: PM, steps: { details: null, assignment: BY, registration: null }, actions: ['details', 'reassess'] }),
  4652: engagement(4652, { assignment_id: 2, pm: PM, details: DETAILS, steps: { details: BY, assignment: BY, registration: null }, actions: ['register'] }),
  4658: engagement(4658, { assignment_id: 2, assignment_automatic: true, pm: PM, steps: { details: null, assignment: BY, registration: null }, request_source_id: 50, registration_roles: ['PM'], actions: ['details', 'register', 'reassess'] }),
  4660: engagement(4660, { assignment_id: 2, assignment_automatic: true, pm: PM, project_contact_id: null, contact: null, steps: { details: null, assignment: BY, registration: null }, request_source_id: 50, registration_roles: ['PM'], actions: ['details', 'register', 'reassess'] }),
  4653: engagement(4653, { assignment_id: 2, pm: PM, steps: { details: BY, assignment: BY, registration: { at: '2026-12-09T16:41:00Z', by: 'Camala Chelsea' } }, details: DETAILS, registration_id: 3, planning_work_id: 4655, planning_receipt_id: 495, planning_packet_id: 55, project_contact_id: 12 }),
  4654: engagement(4654, { assignment_id: 2, finding: 'The prior identity or planning handoff needs current-source review', managers: [], source_proofs: [], assignment_roles: [], registration_roles: [], planning_work_id: 4655, planning_receipt_id: 495, planning_packet_id: 55 }),
};
const WORKS = {
  4650: ['engagement/v1', 'Engagement for Kora Logistics', 'action_needed', 'Action needed'],
  4651: ['engagement/v1', 'Engagement for Kora Logistics', 'action_needed', 'Action needed'],
  4652: ['engagement/v1', 'Engagement for Kora Logistics', 'action_needed', 'Action needed'],
  4653: ['engagement/v1', 'Engagement for Kora Logistics', 'verified', 'Verified'],
  4654: ['engagement/v1', 'Engagement for Kora Logistics', 'verified', 'Verified'],
  4655: ['planning/v1', 'Planning and delivery handoff', 'action_needed', 'Action needed'],
  4656: ['planning/v1', 'Planning and delivery handoff', 'action_needed', 'Action needed'],
  4657: ['planning/v1', 'Planning and delivery handoff', 'waiting', 'Waiting'],
  4659: ['planning/v1', 'Planning and delivery handoff', 'verified', 'Verified'],
  4658: ['engagement/v1', 'Engagement for Kora Logistics', 'action_needed', 'Action needed'],
  4660: ['engagement/v1', 'Engagement for Kora Logistics', 'action_needed', 'Action needed'],
};

const input = (id, version, party, summary, effort_state, person_days, changed_effort = false) => ({ id, version, source_id: 20 + id, source_party: party, received_at: '2026-11-24T10:30:00Z', summary, effort_state, person_days, changed_effort });
const PLANNING = {
  4655: {
    revision: 89,
    packet_id: 55,
    packet: {
      prd_id: 21,
      scope_id: 24,
      engineering_estimate_id: 22,
      security_estimate_id: 23,
      stakeholders: ['Engineering', 'QA', 'Infra', 'Security'].map((team) => ({ team, contact_id: null, evidence_id: null })),
      questions: [{ key: 'data-residency', detail: 'Where the client data must be stored is not yet settled.', state: 'unresolved', action_id: null, evidence_id: null }],
      source_correlations: [{ key: 'scope_id', source_field: 'scope_id', source_id: 24, document_version: 'v2', target_prd_id: 21, target_scope_id: 24, evidence_id: 24, state: 'conflicting', detail: 'The scope source names a different product than the PRD.', resolution_id: null }],
      collect_department_inputs: true,
    },
    finding: 'Two departments have not been asked yet.',
    can_record_input: false,
    review_roles: ['PMO Lead'],
    effort_reviewed: false,
    departments: [
      { department: 'Engineering', input: input(1, 1, 'Ada Okafor', 'Build the tracker API and the driver app.', 'known', '42.5', true) },
      { department: 'QA', input: input(2, 1, 'Ngozi Adeyemi', 'Test plan agreed; effort not yet sized.', 'unknown', null) },
      { department: 'Security', input: input(3, 1, 'Chinedu Okeke', 'Nothing in this scope needs a security review.', 'not_applicable', null) },
      { department: 'Product', input: null },
      { department: 'Infrastructure', input: input(5, 2, 'Folake Bello', 'Two environments and a pipeline.', 'known', '8.0') },
    ],
    readiness: { evidence_id: 65, delivery_dossiers: [{ id: 7, label: 'Kora delivery dossier, version 1' }], source_ids: [22, 23] },
    // 9 Dec 2026 (Line 5): Tola's baseline proposal from Costing's own records; the PM confirms where each document was signed.
    plan_confirmation: { confirmed: false, can_confirm: true },
    // 10 Dec 2026 (API 1.98.0): the plan the L05 boards draw, from Costing's milestones by week and billing split
    schedule: {
      planned_start: '2027-01-11',
      weeks: 12,
      milestones: [
        { name: 'Designs approved', start_week: 1, end_week: 2 },
        { name: 'App and dashboard working', start_week: 3, end_week: 8 },
        { name: 'Pilot live', start_week: 9, end_week: 9 },
        { name: 'Rollout complete', start_week: 10, end_week: 12 },
      ],
      billing_stages: [
        { name: 'Contract signed', percent: '30', trigger: 'SOW signed', amount: '₦8,580,000' },
        { name: 'Pilot live', percent: '40', trigger: 'Pilot live', amount: '₦11,440,000' },
        { name: 'Full rollout', percent: '30', trigger: 'Go-live / Full rollout', amount: '₦8,580,000' },
      ],
      sow_total: '₦28,600,000',
      initial_stage: 0,
      // 10 Dec 2026 (API 1.104.0): Tola's phases from Costing's modules and team days, each with the billing stage it carries
      tola_phases: [
        { origin: 0, phase: 'Designs approved', milestone: 'Designs approved', weeks: 2, stage: null, why: 'UI/UX and PM/BA hold 40 of the 243 team days.' },
        { origin: 1, phase: 'App and dashboard working', milestone: 'App and dashboard working', weeks: 6, stage: null, why: 'Developer and Senior Developer hold 110 of the 243 team days.' },
        { origin: 2, phase: 'Pilot live', milestone: 'Pilot live', weeks: 1, stage: 1, why: 'No team days are tied to pilot, so Tola allows 1 week (PSL to confirm).' },
        { origin: 3, phase: 'Rollout complete', milestone: 'Rollout complete', weeks: 3, stage: 2, why: 'Rollout is the last phase.' },
      ],
      planned_milestones: [],
      confirmed: null,
      agreed: null,
      handed_at: null,
    },
    baseline: {
      state: 'ready', revision: 3, held: '', can_agree: true, methods: ['email', 'signed_pdf'], signer: 'Dominion Obafemi', signer_named: false, signer_title: 'Operations Director', agreed_on: '2026-12-09',
      steps: [
        { key: 'approved', label: 'Costing and SOW approved', state: 'done', detail: 'The PM, PMO Lead, Finance and CEO approved this exact proposal in Costing.' },
        { key: 'signed', label: 'Client signed the SOW', state: 'done', detail: 'The client’s signed response is recorded.' },
        { key: 'rules', label: 'Who signed for the client', state: 'done', detail: 'Dominion Obafemi, as you recorded on Costing. The company rule: the signer you name, by email or signed PDF.' },
        { key: 'prd', label: 'Product requirements (PRD)', state: 'done', detail: 'The requirements that Costing priced are recorded as the PRD when you confirm.' },
      ],
      sources: [{ label: 'Plan', evidence_id: 125 }, { label: 'Costing', evidence_id: 131 }, { label: 'Statement of work', evidence_id: 129 }, { label: 'Requirements (becomes the PRD)', evidence_id: 128 }],
    },
  },
  4657: { revision: 89, packet_id: 55, packet: null, finding: '', can_record_input: false, review_roles: [], effort_reviewed: false, departments: [], readiness: null },
};
// 4659: the plan confirmed, the baseline agreed and the hand-off recorded (every station past; read only)
PLANNING[4659] = {
  ...PLANNING[4655],
  can_record_input: false,
  plan_confirmation: { confirmed: true, can_confirm: false },
  baseline: { state: 'adopted', revision: 3, held: '', can_agree: false, methods: [], signer: null, signer_named: true, steps: [], sources: [] },
  schedule: { ...PLANNING[4655].schedule, confirmed: { at: '2026-12-09T15:40:00Z', by: 'Camala Chelsea' }, agreed: { at: '2026-12-09T16:02:00Z', by: 'Camala Chelsea', version: 3, signer: 'Funmi Adeyemi', client: 'Ibadan Dairies' }, handed_at: '2026-12-09T16:03:00Z' },
};
let livePlan = {};
const planOf = (id) => livePlan[id] ?? PLANNING[id];
const SOURCES = {
  4655: {
    revision: 89,
    packet_id: 55,
    findings: [{ key: 'product-owner', code: 'owner_missing', detail: 'Nobody is set to receive the Product request.', source_ids: [24] }],
    clarifications: [
      { key: 'Product scope question', action_id: 3, action_version: 1, owner_id: null, owner_status: 'unassigned', status: 'open', response_id: null, approval_granted: false },
      { key: 'Security scan access', action_id: 4, action_version: 1, owner_id: 31, owner_status: 'source_access_held', status: 'open', response_id: null, approval_granted: false },
    ],
    reviewed_costing: { disposition: 'new_costing', proposal: 12, previous: 11 },
    can_assign: false,
  },
  4657: { revision: 89, packet_id: 55, findings: [], clarifications: [], reviewed_costing: null, can_assign: false },
  4659: { revision: 89, packet_id: 55, findings: [], clarifications: [], reviewed_costing: null, can_assign: false },
};
const REQUESTS = {
  4655: { expected_revision: 9, requests: [{ request_id: 77, receipt_id: 501, role: 'Product', reference: 'REQ-0077', kind: 'scope_breakdown', requested_at: '2026-11-23T08:00:00Z', source_received_at: '2026-11-22T15:00:00Z', proofs: [] }] },
  4656: { expected_revision: 9, requests: [] },
  4657: { expected_revision: 9, requests: [] },
  4659: { expected_revision: 9, requests: [] },
};

// what the writes changed: id -> engagement; reset with the mock
let live = {};
export const resetEngagementLive = () => {
  live = {};
  livePlan = {};
};
const current = (id) => live[id] ?? START[id];

const item = (id, e) => {
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4101'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  const [line, title, state, status_label] = WORKS[id];
  const settled = e && e.registration_id !== null && id !== 4653 ? ['verified', 'Verified'] : [state, status_label];
  return {
    ...template,
    id,
    case_id: caseOf(id),
    title,
    line,
    state: settled[0],
    status_label: settled[1],
    reference: 'PSL-DEMO-KORA',
    output_url: null,
    tracking_url: `/api/v1/work/${id}/tracking`,
    agent: null,
    verified_at: null,
    updated_at: NOW,
    django_url: `/work/${id}/`,
    api_url: `/api/v1/work/${id}`,
    revision: e ? e.expected_revision : 9,
    case_revision: e ? e.case_revision : 89,
    panels: line === 'engagement/v1' ? [{ key: 'engagement', url: `/api/v1/work/${id}/engagement`, contract_path: null }] : [{ key: 'planning-owner-requests', url: `/api/v1/work/${id}/planning-owner-requests`, contract_path: null }],
  };
};

/** The tracking read's stations, from the engagement as the server walks it (apps/workflows/line_stations.py): details, assign (skipped when the PM is already named), registered. */
function tracking(id, e) {
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4102/tracking'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  const registered = e.registration_id !== null;
  const done = { details: e.details !== null || registered, assign: e.assignment_automatic ? 'skipped' : e.assignment_id !== null, registered: registered && id === 4653 };
  if (id !== 4653 && registered) done.registered = true;
  let current = null;
  const stations = [['details', 'Project details', 'the project’s PM'], ['assign', 'Assign the PM', 'the engagement assigner'], ['registered', 'Registered', 'the engagement registrar']].map(([key, label, role]) => {
    let status;
    if (done[key] === 'skipped') status = 'skipped';
    else if (current === null && done[key] !== true) {
      current = key;
      status = 'current';
    } else status = current === null ? 'done' : 'todo';
    return { key, label, role, agent: false, status };
  });
  const acts = { details: e.actions.includes('details'), assign: e.actions.includes('assign'), registered: e.actions.includes('register') };
  const mine = current !== null && acts[current];
  const next = current === null ? { text: 'Done. Nothing more is needed on this line.', for_you: false, target: null, button: null } : mine ? { text: 'Check Tola’s project details, then confirm them.', for_you: true, target: 'engagement', button: 'Go to the project details' } : { text: 'Waiting for the project’s PM to confirm the project details.', for_you: false, target: null, button: null };
  return { ...template, work_id: id, line: { stations, current_station: current, closed: false, next_step: next } };
}

/** The planning line's stations as the server walks them (apps/workflows/line_stations.py): plan, baseline, handoff. */
function planningTracking(id) {
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4102/tracking'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  const p = planOf(id) ?? {};
  const handed = Boolean(p.schedule?.handed_at);
  const adopted = p.baseline?.state === 'adopted';
  const done = { plan: p.plan_confirmation?.confirmed === true || handed, baseline: adopted || handed, handoff: handed && adopted };
  let current = null;
  const stations = [['plan', 'Plan', 'the project’s PM'], ['baseline', 'Baseline agreed', 'the project’s PM'], ['handoff', 'Hand off to delivery', 'the factory']].map(([key, label, role]) => {
    let status;
    if (current === null && done[key] !== true) {
      current = key;
      status = 'current';
    } else status = current === null ? 'done' : 'todo';
    return { key, label, role, agent: false, status };
  });
  const acts = { plan: p.plan_confirmation?.can_confirm === true, baseline: p.baseline?.can_agree === true };
  const mine = current !== null && acts[current];
  const next = current === null ? { text: 'Done. Nothing more is needed on this line.', for_you: false, target: null, button: null } : mine ? { text: current === 'plan' ? 'Check Tola’s plan, then confirm it.' : 'Record how the client agreed the baseline.', for_you: true, target: 'planning-owner-requests', button: current === 'plan' ? 'Go to the plan' : 'Go to the baseline' } : { text: 'Waiting for the project’s PM.', for_you: false, target: null, button: null };
  return { ...template, work_id: id, line: { stations, current_station: current, closed: false, next_step: next } };
}

/** The planning writes the L05 stations send (confirm the plan, agree the baseline). The revision must match, as the server's does. */
function planningWrite(id, csrfOk, rawBytes) {
  const p = planOf(id);
  if (!p) return [404, BODIES[404]];
  if (!csrfOk) return [403, CSRF_FAILED];
  let body;
  try {
    body = JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return [400, BODIES[400]];
  }
  if (body.revision !== p.revision) return [409, BODIES[409]];
  if (body.action === 'confirm_plan' && p.plan_confirmation?.can_confirm && body.packet_id === p.packet_id) {
    livePlan[id] = { ...p, revision: p.revision + 1, plan_confirmation: { confirmed: true, can_confirm: false }, schedule: p.schedule && { ...p.schedule, confirmed: { at: '2026-12-10T09:30:00Z', by: 'Camala Chelsea' } } };
    return [200, { revision: p.revision + 1, record_id: p.packet_id }];
  }
  if (body.action === 'save_plan' && p.plan_confirmation?.can_confirm && body.packet_id === p.packet_id && Array.isArray(body.phases) && body.phases.length > 0) {
    const number = (p.schedule?.revision?.number ?? 0) + 1;
    livePlan[id] = { ...p, revision: p.revision + 1, schedule: p.schedule && { ...p.schedule, revision: { number, at: '2026-12-10T09:20:00Z', by: 'Camala Chelsea', phases: body.phases } } };
    return [200, { revision: p.revision + 1, record_id: number }];
  }
  if (body.action === 'agree_baseline' && p.baseline?.can_agree && p.baseline.methods.includes(body.method) && (body.method === 'email' || (body.sow_locator && body.prd_locator && body.sow_locator !== body.prd_locator))) {
    livePlan[id] = { ...p, revision: p.revision + 1, baseline: { ...p.baseline, state: 'adopted', can_agree: false, steps: [] }, schedule: p.schedule && { ...p.schedule, agreed: { at: '2026-12-10T09:40:00Z', by: 'Camala Chelsea', version: 3 } } };
    return [200, { revision: p.revision + 1, record_id: 99 }];
  }
  return [422, BODIES[422]];
}

const BODY_KEYS = {
  assign: ['action', 'expected_revision', 'case_revision', 'key', 'evidence_id', 'role', 'pm_id'],
  details: ['action', 'expected_revision', 'case_revision', 'key', 'evidence_id', 'capture_id', 'reference', 'plan_id', 'checked', 'planned_start', 'contact_id'],
  register: ['action', 'expected_revision', 'case_revision', 'key', 'evidence_id', 'role', 'value', 'plan_id', 'details_id', 'details'],
  reassess: ['action', 'expected_revision', 'case_revision', 'capture_id', 'reason'],
};
const int = (v) => Number.isInteger(v) && v >= 1;

/** A problem with the body, as a 400 field message, or null. Exact keys and types of the contract's four bodies. */
function problem(body) {
  const keys = BODY_KEYS[body.action];
  if (!keys) return 'action';
  const names = Object.keys(body);
  const odd = names.find((k) => !keys.includes(k) && !(body.action === 'details' && (k === 'brief' || k === 'contact'))) ?? keys.find((k) => !(k in body) && !(body.action === 'register' && k === 'details'));
  if (odd) return odd;
  if (!int(body.expected_revision)) return 'expected_revision';
  if (!int(body.case_revision)) return 'case_revision';
  if ('key' in body && !(typeof body.key === 'string' && /^[ -~]{1,100}$/.test(body.key))) return 'key';
  if ('evidence_id' in body && !int(body.evidence_id)) return 'evidence_id';
  if ('role' in body && !ROLES.includes(body.role)) return 'role';
  if (body.action === 'assign' && !int(body.pm_id)) return 'pm_id';
  if (body.action === 'details') {
    if ('brief' in body && (typeof body.brief !== 'string' || body.brief.length > 2000)) return 'brief';
    if (!int(body.capture_id)) return 'capture_id';
    if (typeof body.reference !== 'string' || body.reference.trim() === '' || body.reference.length > 120) return 'reference';
    if (!int(body.plan_id)) return 'plan_id';
    if (body.checked !== true) return 'checked';
    if (body.planned_start !== null && !/^\d{4}-\d{2}-\d{2}$/.test(String(body.planned_start))) return 'planned_start';
    if (body.contact_id !== null && !int(body.contact_id)) return 'contact_id';
    if ('contact' in body && !(body.contact_id === null && typeof body.contact?.email === 'string' && body.contact.email !== '' && typeof body.contact.name === 'string' && typeof body.contact.client_name === 'string')) return 'contact';
  }
  if (body.action === 'register') {
    if (typeof body.value !== 'string' || body.value.trim() === '' || body.value.length > 120) return 'value';
    if (!int(body.plan_id)) return 'plan_id';
    if (body.details_id !== null && !int(body.details_id)) return 'details_id';
    if ('details' in body && (typeof body.details !== 'object' || body.details === null || body.details.checked !== true || !int(body.details.capture_id))) return 'details';
    if (body.details && 'contact' in body.details && !(body.details.contact_id === null && typeof body.details.contact?.email === 'string' && body.details.contact.email !== '')) return 'details';
  }
  if (body.action === 'reassess') {
    if (body.capture_id !== null && !int(body.capture_id)) return 'capture_id';
    if (typeof body.reason !== 'string' || body.reason.trim() === '' || body.reason.length > 2000) return 'reason';
  }
  return null;
}

function write(id, scenario, csrfOk, rawBytes) {
  const e = current(id);
  if (!e) return [404, BODIES[404]];
  if (!csrfOk) return [403, CSRF_FAILED];
  let body;
  try {
    body = JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return [400, BODIES[400]];
  }
  const bad = problem(body);
  if (bad) return [400, { code: 'bad_request', message: 'We could not read that request.', fields: [{ name: bad, message: 'This field is missing or not accepted.' }] }];
  if (scenario === 'w422') return [422, BODIES[422]];
  if (scenario === 'w409' || body.expected_revision !== e.expected_revision || body.case_revision !== e.case_revision || !e.actions.includes(body.action)) {
    live[id] = { ...e, expected_revision: e.expected_revision + 1 };
    return [409, BODIES[409]];
  }
  const next = { ...e, expected_revision: e.expected_revision + 1, case_revision: e.case_revision + 1 };
  if (body.action === 'assign') Object.assign(next, { assignment_id: 2, pm: PM, steps: { ...e.steps, assignment: BY }, actions: ['details', 'reassess'] });
  if (body.action === 'details') Object.assign(next, { details: { ...DETAILS, reference: body.reference, brief: body.brief ?? '', plan_id: body.plan_id, evidence_id: body.evidence_id, planned_start: body.planned_start, contact_id: body.contact_id }, steps: { ...e.steps, details: BY }, actions: ['register', 'reassess'] });
  if (body.action === 'register' && body.details) Object.assign(next, { details: { ...DETAILS, reference: body.details.reference, brief: body.details.brief ?? '', plan_id: body.details.plan_id, evidence_id: body.details.evidence_id, planned_start: body.details.planned_start, contact_id: body.details.contact_id } });
  if (body.action === 'register') Object.assign(next, { registration_id: 3, steps: { ...e.steps, details: e.steps.details ?? BY, registration: BY }, planning_work_id: 4655, planning_receipt_id: 495, planning_packet_id: 55, actions: [] });
  if (body.action === 'reassess') Object.assign(next, { finding: 'Checked again; nothing changed.' });
  live[id] = next;
  return [201, { work_id: id, state: next.registration_id !== null ? 'verified' : 'action_needed', revision: next.expected_revision, record_id: 100 + next.expected_revision }];
}

/** One engagement or planning read or write. `scenario` is the cookie or header value. */
export function engagementLive({ method, url, scenario, csrfOk, persona, rawBytes }) {
  const found = ENGAGEMENT_PATH.exec(url.pathname);
  const status = Number(scenario);
  if (BODIES[status]) return [status, BODIES[status]];
  const id = Number(found[1] ?? found[3]);
  if (persona === 'none') return [404, BODIES[404]];
  const part = found[2] ?? (found[4] ? `/${found[4]}` : '');
  if (method === 'post') return part === '/engagement' ? write(id, scenario, csrfOk, rawBytes) : part === '/planning' ? planningWrite(id, csrfOk, rawBytes) : [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (part === '') return [200, item(id, current(id))];
  if (part === '/tracking') return WORKS[id][0] === 'planning/v1' ? [200, planningTracking(id)] : current(id) ? [200, tracking(id, current(id))] : [404, BODIES[404]];
  if (part === '/engagement') return current(id) ? [200, current(id)] : [404, BODIES[404]];
  if (part === '/engagement-intake') return [200, { revision: 89, capture: START[4650].capture, sources: PROOFS, won_dispositions: [1], won_bids: [{ id: 1, reference: 'AMG-RFP-2026-015', decided_on: '2026-12-07', evidence_id: null }], next_before: null }];
  if (part === '/planning-owner-requests') return REQUESTS[id] ? [200, REQUESTS[id]] : [404, BODIES[404]];
  if (id === 4656) return [404, BODIES[404]];
  if (part === '/planning') return planOf(id) ? [200, planOf(id)] : [404, BODIES[404]];
  return SOURCES[id] ? [200, SOURCES[id]] : [404, BODIES[404]];
}
