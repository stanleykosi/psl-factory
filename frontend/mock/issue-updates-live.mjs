// F-111B: the issue page's writes (SCR-30 part 2) in the live shapes of contract 1.26.0: GET /work/{id}, GET and POST
// /work/{id}/issue-followup (respond), GET /projects/{case}/issues, GET /projects/{case}/issues/{id} and .../messages, and POST
// .../team-replies, .../assignment and .../messages. Work ids 7901 to 7913 only (the spec named 5111 to 5119; 51xx is part 1's); the
// issue id is the work id plus 100 and the project is 00000000-0000-4000-8000-00000000<work id> (or P-<work id>). Every other id falls
// through. Sample data; no business rules: the writes change the sample so the page's re-read shows it.
// 7901 internal owner with a response task (update form); 7902 team owner, no task (reply form); 7903 no owner (Set an owner);
// 7904 no message yet; 7905 draft not reviewed; 7906 draft approved, not sent; 7907 sent, no receipt; 7908 delivered; 7909 forbidden
// (every flag false); 7912 resolved by its owner (Close is current); 7913 closed (all done); 7910 team owner with a response task (update form with the reply fields).
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): a status number answers every route here with it; w403, w403csrf,
// w409, w422, w429, w503, w500 answer only the writes; wdrop (the write ran, the answer is lost) and wdrop0 (nothing ran).
import { workLive } from './work-live.mjs';

export const ISSUE_UPDATES_PATH = /^\/api\/v1\/(?:work\/(79(?:0[1-9]|1[0-4]))(\/issue-followup|\/tracking)?|projects\/(?:00000000-0000-4000-8000-00000000|P-)(79(?:0[1-9]|1[0-4]))\/issues(?:\/(\d+)(?:\/(messages|team-replies|assignment))?)?)$/;

const NOW = '2026-11-27T09:00:00Z';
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
  w403: [403, { code: 'forbidden', message: 'Only the PMO Lead can do this.' }],
  w403csrf: [403, CSRF_FAILED],
  w409: [409, BODIES[409]],
  w422: [422, BODIES[422]],
  w429: [429, BODIES[429]],
  w503: [503, BODIES[503]],
  w500: [500, { code: 'server_error', message: 'Something broke.' }],
};
const ROLES = ['HR', 'PM', 'Head of PMO', 'CEO', 'PMO Lead', 'Product', 'Product Owner', 'Engineering', 'Engineering Lead', 'Security Manager', 'Client', 'QA', 'PMO', 'CTO', 'Security Lead', 'Finance', 'BaaS', 'Data', 'Legal', 'Support', 'Reconciliation', 'Process User', 'Automation Team'];
const OWNERS = [{ id: 4, name: 'Ada Okafor' }, { id: 5, name: 'Tunde Bello' }];
const PROOFS = [{ id: 41, version: 1, kind: 'document' }, { id: 42, version: 2, kind: 'support_message' }, { id: 43, version: 1, kind: 'project_artifact' }, { id: 44, version: 1, kind: 'resolution' }];
const EVIDENCE = [{ id: 51, version: 1, kind: 'document' }, { id: 52, version: 1, kind: 'issue_delivery_source' }];
const ASSIGNMENT = { teams: [{ key: 'engineering', label: 'Engineering' }, { key: 'vendor-support', label: 'Vendor support' }], recorder_roles: ['PM', 'Engineering Lead'] };
const MILESTONE = { id: 31, name: 'Go-live', url: '/api/v1/projects/x/milestones/31' };

const draft = (patch) => ({ draft_id: 70, version: 1, kind: 'request', body: 'Please update this issue.', status: 'Review needed', review_id: null, verdict: null, dispatch_id: null, receipt: null, finding: '', ...patch });
const RECEIPT = { id: 9, delivered: true, delivered_at: '2026-11-26T09:01:00Z', recorded_at: '2026-11-26T09:02:00Z', source_evidence_id: null, reference: 'R-9' };

const START = {
  7901: { title: 'Login fails on older Android phones', team: { mode: 'internal', status: 'acknowledged', assignment_id: 7, label: 'Ada Okafor', can_record: false }, task: { id: 88, revision: 3 }, can: true, messages: [] },
  7902: { title: 'Slow reports on the finance dashboard', team: { mode: 'team', status: 'asked', assignment_id: 7, label: 'Engineering', can_record: true }, task: null, can: true, messages: [] },
  7903: { title: 'Export fails for large projects', team: { mode: 'team', status: 'unassigned', assignment_id: null, label: 'No owner', can_record: false, finding: 'This issue has no owner.' }, task: null, can: true, status: 'Open', next: 'Choose an owner for this issue.', messages: [] },
  7904: { title: 'Duplicate invoices on retry', team: { mode: 'team', status: 'asked', assignment_id: 7, label: 'Engineering', can_record: false }, task: null, can: true, messages: [] },
  7905: { title: 'Wrong currency on receipts', team: { mode: 'team', status: 'asked', assignment_id: 7, label: 'Engineering', can_record: false }, task: null, can: true, messages: [draft({ draft_id: 71 })] },
  7906: { title: 'Statement totals do not match', team: { mode: 'team', status: 'asked', assignment_id: 7, label: 'Engineering', can_record: false }, task: null, can: true, messages: [draft({ draft_id: 72, status: 'Wording approved', review_id: 3, verdict: 'approve' })] },
  7907: { title: 'Alerts arrive twice', team: { mode: 'team', status: 'asked', assignment_id: 7, label: 'Engineering', can_record: false }, task: null, can: true, messages: [draft({ draft_id: 73, status: 'Sent', review_id: 3, verdict: 'approve', dispatch_id: 8 })] },
  7908: { title: 'Timeouts on the supplier portal', team: { mode: 'team', status: 'asked', assignment_id: 7, label: 'Engineering', can_record: false }, task: null, can: true, messages: [draft({ draft_id: 74, status: 'Delivered', review_id: 3, verdict: 'approve', dispatch_id: 8, receipt: RECEIPT })] },
  7909: { title: 'Menu hidden on small screens', team: { mode: 'team', status: 'asked', assignment_id: 7, label: 'Engineering', can_record: false }, task: null, can: false, messages: [] },
  7912: { title: 'Totals wrong after a fix', team: { mode: 'internal', status: 'acknowledged', assignment_id: 7, label: 'Ada Okafor', can_record: false }, task: null, can: true, status: 'Resolved', next: 'Check the issue is resolved.', messages: [] },
  // 7914: the owner acknowledged and the update was checked: no open task, the owner may report again (API 1.109.0 `can_report`)
  7914: { title: 'Reports time out on Mondays', team: { mode: 'internal', status: 'acknowledged', assignment_id: 7, label: 'Ada Okafor', can_record: false }, task: null, report: true, acknowledged: true, can: true, messages: [] },
  7913: { title: 'Old export bug', team: { mode: 'internal', status: 'acknowledged', assignment_id: 7, label: 'Ada Okafor', can_record: false }, task: null, can: true, status: 'Closed', next: 'The issue is closed.', messages: [] },
  7911: { title: 'Export fails for large projects (lists served)', assignment: true, team: { mode: 'team', status: 'unassigned', assignment_id: null, label: 'No owner', can_record: false, finding: 'This issue has no owner.' }, task: null, can: true, status: 'Open', next: 'Choose an owner for this issue.', messages: [] },
  7910: { title: 'Search ignores accents', team: { mode: 'team', status: 'asked', assignment_id: 7, label: 'Engineering', can_record: true }, task: { id: 89, revision: 1 }, can: true, messages: [] },
};

const fresh = (id) => {
  const s = START[id];
  return {
    revision: 3,
    caseRevision: 57,
    issue: { id: id + 100, state_id: 900 + (id % 100), reference: `ISS-0${id - 7000}`, title: s.title, kind: 'defect', status: s.status ?? 'In Progress', severity: 'High', owner_id: 4, next_action: s.next ?? 'Wait for the owner to update the issue.', opened_at: '2026-11-20T08:30:00Z', age_days: 7, acknowledged_at: s.acknowledged ? '2026-11-20T09:00:00Z' : null, resolved_at: null },
    team: { finding: '', can_resolve: false, ...s.team },
    task: s.task,
    can: s.can,
    report: s.report === true,
    assignment: s.assignment === true,
    timeline: [{ kind: 'state', id: 1, status: s.status ?? 'In Progress', at: '2026-11-20T08:30:00Z' }],
    messages: s.messages,
    next: s.next ?? 'Wait for the owner to update the issue.',
  };
};

let live = {};
let nextId = 800;
export const resetIssueUpdates = () => {
  live = {};
  nextId = 800;
};
const current = (id) => (live[id] ??= fresh(id));
const bump = (s) => {
  s.revision += 1;
  s.caseRevision += 1;
  s.issue.age_days = s.issue.age_days;
};

const work = (id, s) => ({
  id, case_id: caseOf(id), title: s.issue.title, line: 'pmo-issues/v1', state: 'waiting', status_label: 'Waiting', owner: s.team.assignment_id === null ? null : s.team.label, sample: false,
  updated_at: `${NOW.slice(0, 17)}${String(s.revision).padStart(2, '0')}Z`, django_url: `/work/${id}/`, api_url: `/api/v1/work/${id}`, reference: null, started_at: '2026-11-20T09:00:00Z', verified_at: null,
  queue_output_url: null, exception_code: null, exception_next_step: null, exception_started_at: null, action_kind: null, station: null, agent: null,
  tracking_url: `/api/v1/work/${id}/tracking`, proofs_url: null, revision: s.revision, case_revision: s.caseRevision, next_step: s.next, blocker: s.team.assignment_id === null ? 'No owner yet. The project’s PM sets the owner.' : '', tasks: [], screens: [], actions: [],
  progress: null, aggregate: null, panels: [{ key: 'issue-followup', url: `/api/v1/work/${id}/issue-followup`, contract_path: null }], output_url: null,
  information: [], available_control: [],
});

/** The tracking read's stations, from the issue as the server walks it (apps/workflows/line_stations.py): The issue, Owner acknowledges and reports, Close. */
function tracking(id, s) {
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4102/tracking'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  // the issue's own status walks the line: an acknowledgement or progress update keeps it with the owner; only Resolved moves it to Close, and only Closed finishes it
  const resolved = ['Resolved', 'Closed'].includes(s.issue.status);
  const stations = [['investigate', 'The issue', 'Tola', true, true], ['owner', 'Owner acknowledges and reports', 'the issue’s owner', false, resolved], ['close', 'Close', 'the project’s PM', false, s.issue.status === 'Closed']];
  let current = null;
  const rows = stations.map(([key, label, role, agent, done]) => {
    let status;
    if (current === null && !done) {
      current = key;
      status = 'current';
    } else status = current === null ? 'done' : 'todo';
    return { key, label, role, agent, status };
  });
  const next = { text: s.next, for_you: s.can || s.task !== null, target: null, button: null };
  return { ...template, work_id: id, line: { stations: rows, current_station: current, closed: false, next_step: next } };
}

const followup = (id, s) => ({
  expected_revision: s.revision, case_revision: s.caseRevision, issue: s.issue, team: s.team, source_id: 700 + s.issue.id, can_request_update: s.can, can_report: s.report === true,
  blocked_milestone: MILESTONE, blocked_planned_milestone: null, response_task: s.task, next_action: s.next, finding: '',
  ...(s.assignment ? { assignment: ASSIGNMENT } : {}),
});
const detail = (id, s) => ({
  case_revision: s.caseRevision, issue: s.issue, team: s.team, blocked_milestone: MILESTONE, blocked_planned_milestone: null, history: [],
  messages_url: `/api/v1/projects/${caseOf(id)}/issues/${s.issue.id}/messages`, timeline: s.timeline,
  acknowledgement: { status: 'Not acknowledged', at: null, basis: null, reply_id: null },
});
const messages = (s) => ({ case_revision: s.caseRevision, state_id: s.issue.state_id, items: s.messages, evidence: EVIDENCE, timing: null });

const int = (v) => Number.isInteger(v) && v >= 1;
const text = (v, max) => typeof v === 'string' && v.trim() !== '' && v.length <= max;
const refused = (field) => [400, { code: 'bad_request', message: 'We could not read that request.', fields: [{ name: field, message: 'This field is missing or not accepted.' }] }];
const invalid = (field, message) => [422, { code: 'invalid', message, fields: [{ name: field, message }] }];
const sameKeys = (b, keys) => Object.keys(b).length === keys.length && keys.every((k) => k in b);
const REPLY_KEYS = ['assignment_id', 'operation_key', 'party', 'channel', 'responded_at', 'source_ref'];
const CHANNELS = ['email', 'whatsapp', 'ticket', 'meeting', 'phone', 'document'];
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const when = (v) => v === null || (typeof v === 'string' && !Number.isNaN(Date.parse(v)));

/** The body of an update or a reply, checked; a field name, or null. */
function replyProblem(r) {
  if (!r || typeof r !== 'object' || !sameKeys(r, REPLY_KEYS)) return 'team_reply';
  if (!int(r.assignment_id)) return 'assignment_id';
  if (!UUID.test(r.operation_key ?? '')) return 'operation_key';
  if (!text(r.party, 160)) return 'party';
  if (!CHANNELS.includes(r.channel)) return 'channel';
  if (!when(r.responded_at)) return 'responded_at';
  return text(r.source_ref, 240) ? null : 'source_ref';
}
const OPERATIONS = ['acknowledge', 'start', 'progress', 'resolve'];

const MESSAGE_KEYS = {
  prepare: ['case_revision', 'state_id', 'kind', 'operation_key'],
  edit: ['case_revision', 'state_id', 'kind', 'operation_key', 'draft_id', 'body', 'evidence_id', 'reason'],
  review: ['case_revision', 'draft_id', 'role', 'verdict', 'evidence_id', 'reason'],
  release: ['case_revision', 'review_id', 'role', 'channel', 'not_before'],
  begin_manual: ['case_revision', 'dispatch_id'],
  attest: ['case_revision', 'dispatch_id', 'role', 'source_evidence_id', 'reference', 'delivered', 'delivered_at', 'checked'],
  lookup: ['case_revision', 'dispatch_id', 'role'],
  cancel: ['case_revision', 'dispatch_id', 'role', 'reason'],
};

function recorded(s, operation, note, nextAction) {
  s.issue = { ...s.issue, status: 'In Progress', acknowledged_at: s.issue.acknowledged_at ?? NOW, next_action: nextAction };
  s.next = nextAction;
  s.team = { ...s.team, status: operation === 'acknowledge' ? 'acknowledged' : operation };
  s.timeline = [...s.timeline, { kind: 'acknowledgement', id: s.timeline.length + 1, status: 'known', at: NOW }];
}

function respond(s, b) {
  // evidence_id is optional (API 1.106.0): an internal owner's update is its own record; an external team still names its proof.
  // API 1.109.0: with no open task the named owner reports again (task_id and task_revision null); `resolve` carries the fix's proof as fix_id.
  const keys = ['action', 'expected_revision', 'case_revision', 'task_id', 'task_revision', 'operation', 'note', 'next_action', 'team_reply', ...('evidence_id' in b ? ['evidence_id'] : []), ...('fix_id' in b ? ['fix_id'] : [])];
  if (!sameKeys(b, keys)) return refused(Object.keys(b).find((k) => !keys.includes(k)) ?? keys.find((k) => !(k in b)));
  const again = !s.task && s.report === true;
  if ((!s.task && !again) || (s.team.mode === 'team' && !s.team.can_record)) return [403, BODIES[403]];
  if (b.expected_revision !== s.revision || b.case_revision !== s.caseRevision) return [409, BODIES[409]];
  if (again ? b.task_id !== null || b.task_revision !== null : b.task_id !== s.task.id || b.task_revision !== s.task.revision) return [409, BODIES[409]];
  if (!OPERATIONS.includes(b.operation)) return refused('operation');
  if (b.operation === 'resolve' && !PROOFS.some((p) => p.id === b.fix_id && p.kind === 'resolution')) return invalid('fix_id', 'Choose the proof of the fix.');
  if (s.team.mode === 'team' ? !PROOFS.some((p) => p.id === b.evidence_id) : 'evidence_id' in b && !PROOFS.some((p) => p.id === b.evidence_id)) return invalid('evidence_id', 'Choose a proof from the list.');
  if (!text(b.note, 4000)) return refused('note');
  if (!text(b.next_action, 1000)) return refused('next_action');
  if (s.team.mode === 'team') {
    const bad = replyProblem(b.team_reply);
    if (bad) return refused(bad);
    if (b.team_reply.assignment_id !== s.team.assignment_id) return invalid('assignment_id', 'That is not this issue’s owner.');
  } else if (b.team_reply !== null) return refused('team_reply');
  return { effect: () => { recorded(s, b.operation, b.note, b.next_action); if (b.operation === 'resolve') { s.issue = { ...s.issue, status: 'Resolved', resolved_at: NOW }; s.report = false; } if (s.task) s.task = { ...s.task, revision: s.task.revision + 1 }; }, status: 200 };
}

function reply(s, b) {
  const keys = ['case_revision', 'state_id', 'assignment_id', 'operation_key', 'party', 'channel', 'responded_at', 'source_ref', 'operation', 'evidence_id', 'note', 'next_action', 'fix_id', 'root_cause_id', 'resolution_role'];
  if (!sameKeys(b, keys)) return refused(Object.keys(b).find((k) => !keys.includes(k)) ?? keys.find((k) => !(k in b)));
  if (!s.team.can_record) return [403, BODIES[403]];
  if (s.task) return invalid('assignment_id', 'This reply goes through the update.');
  if (b.case_revision !== s.caseRevision || b.state_id !== s.issue.state_id) return [409, BODIES[409]];
  if (b.assignment_id !== s.team.assignment_id) return invalid('assignment_id', 'That is not this issue’s owner.');
  const bad = replyProblem({ assignment_id: b.assignment_id, operation_key: b.operation_key, party: b.party, channel: b.channel, responded_at: b.responded_at, source_ref: b.source_ref });
  if (bad) return refused(bad);
  if (!OPERATIONS.includes(b.operation)) return refused('operation');
  if (!PROOFS.some((p) => p.id === b.evidence_id)) return invalid('evidence_id', 'Choose a proof from the list.');
  if (!text(b.note, 4000)) return refused('note');
  if (!text(b.next_action, 1000)) return refused('next_action');
  if (b.fix_id !== null || b.root_cause_id !== null || b.resolution_role !== null) return refused('fix_id');
  return { effect: () => recorded(s, b.operation, b.note, b.next_action), status: 201, answer: () => ({ issue_id: s.issue.id, state_id: s.issue.state_id, case_revision: s.caseRevision }) };
}

function assign(s, b, id) {
  // evidence_id is optional (API 1.102.0): an internal owner is set from the issue's own record; an external team still names its proof
  const keys = ['case_revision', 'state_id', 'mode', 'team_key', 'recorder_id', 'recorder_role', 'reason', 'work_id', 'source_id', ...('evidence_id' in b ? ['evidence_id'] : [])];
  if (!sameKeys(b, keys)) return refused(Object.keys(b).find((k) => !keys.includes(k)) ?? keys.find((k) => !(k in b)));
  if (b.mode === 'team' && !('evidence_id' in b)) return invalid('evidence_id', 'An external team assignment needs its source proof.');
  if (!s.can && s.team.assignment_id !== null) return [403, BODIES[403]];
  if (b.case_revision !== s.caseRevision || b.state_id !== s.issue.state_id) return [409, BODIES[409]];
  if (b.mode === 'team') {
    if (!s.assignment || !ASSIGNMENT.teams.some((t) => t.key === b.team_key) || !ASSIGNMENT.recorder_roles.includes(b.recorder_role)) return invalid('team_key', 'Choose a currently configured team.');
  } else if (b.mode !== 'internal' || b.team_key !== '' || b.recorder_role !== '') return refused('mode');
  const owner = OWNERS.find((o) => o.id === b.recorder_id);
  if (!owner) return invalid('recorder_id', 'Choose a person from the list.');
  if ('evidence_id' in b && !PROOFS.some((p) => p.id === b.evidence_id)) return invalid('evidence_id', 'Choose a proof from the list.');
  if (!text(b.reason, 2000)) return refused('reason');
  if (b.work_id !== id || b.source_id !== 700 + s.issue.id) return invalid('work_id', 'That is not this issue’s follow-up.');
  return {
    effect: () => {
      s.team = { ...s.team, mode: b.mode, status: 'assigned', assignment_id: 11, label: b.mode === 'team' ? ASSIGNMENT.teams.find((t) => t.key === b.team_key).label : owner.name, can_record: b.mode === 'team', finding: '' };
      s.task = { id: 9100 + id, revision: 1 };
      s.issue = { ...s.issue, owner_id: owner.id, next_action: 'Wait for the owner to update the issue.' };
      s.next = 'Wait for the owner to update the issue.';
    },
    status: 201,
    answer: () => ({ id: 11, case_revision: s.caseRevision }),
  };
}

function message(s, b) {
  const keys = MESSAGE_KEYS[b.action];
  if (!keys) return refused('action');
  const fields = ['action', ...keys];
  if (!sameKeys(b, fields)) return refused(Object.keys(b).find((k) => !fields.includes(k)) ?? fields.find((k) => !(k in b)));
  if (!s.can) return [403, BODIES[403]];
  if (b.case_revision !== s.caseRevision) return [409, BODIES[409]];
  const cur = s.messages[0];
  const role = b.role === undefined || ROLES.includes(b.role) ? null : 'role';
  if (role) return invalid(role, 'Choose a role from the list.');
  const goodProof = (id) => EVIDENCE.some((e) => e.id === id);
  const set = (patch) => () => {
    s.messages = [{ ...s.messages[0], ...patch }, ...s.messages.slice(1)];
  };
  switch (b.action) {
    case 'prepare':
      if (!UUID.test(b.operation_key) || !['request', 'reminder'].includes(b.kind)) return refused('kind');
      if (cur && !cur.receipt) return invalid('kind', 'A draft is already open.');
      return { effect: () => s.messages.unshift(draft({ draft_id: nextId++, kind: b.kind, body: b.kind === 'request' ? 'Please update this issue.' : 'A reminder: please update this issue.' })), status: 201 };
    case 'edit':
      if (!cur || cur.draft_id !== b.draft_id) return [404, BODIES[404]];
      if (!UUID.test(b.operation_key) || !text(b.body, 3000) || !text(b.reason, 2000)) return refused('body');
      if (!goodProof(b.evidence_id)) return invalid('evidence_id', 'Choose a proof from the list.');
      return { effect: () => s.messages.splice(0, 1, draft({ draft_id: nextId++, version: cur.version + 1, kind: b.kind, body: b.body })), status: 201 };
    case 'review':
      if (!cur || cur.draft_id !== b.draft_id) return [404, BODIES[404]];
      if (!['approve', 'return', 'reject'].includes(b.verdict)) return refused('verdict');
      if (!goodProof(b.evidence_id)) return invalid('evidence_id', 'Choose a proof from the list.');
      if (!text(b.reason, 2000)) return refused('reason');
      if (b.role === 'PM') return [403, { code: 'forbidden', message: 'You wrote this draft, so someone else must review it.' }];
      return { effect: set({ review_id: 3, verdict: b.verdict, status: { approve: 'Wording approved', return: 'Returned for changes', reject: 'Rejected' }[b.verdict] }), status: 201 };
    case 'release':
      if (!cur || cur.review_id !== b.review_id || cur.verdict !== 'approve' || cur.dispatch_id !== null) return invalid('review_id', 'This message cannot be sent.');
      if (!['email', 'whatsapp', 'ticket'].includes(b.channel) || b.not_before !== null) return refused('channel');
      return { effect: set({ dispatch_id: 8, status: 'Sent' }), status: 201 };
    case 'begin_manual':
      if (!cur || cur.dispatch_id !== b.dispatch_id) return [404, BODIES[404]];
      return { effect: set({ status: 'Recording by hand' }), status: 201 };
    case 'attest':
      if (!cur || cur.dispatch_id !== b.dispatch_id) return [404, BODIES[404]];
      if (!goodProof(b.source_evidence_id) || !text(b.reference, 160) || typeof b.delivered !== 'boolean' || typeof b.checked !== 'boolean' || !when(b.delivered_at)) return refused('reference');
      return { effect: set({ status: b.delivered ? 'Delivered' : 'Delivery not confirmed', receipt: { ...RECEIPT, id: 10, delivered: b.delivered, reference: b.reference } }), status: 201 };
    case 'lookup':
      if (!cur || cur.dispatch_id !== b.dispatch_id) return [404, BODIES[404]];
      return { effect: set({ status: 'Delivered', receipt: RECEIPT }), status: 201 };
    default:
      if (!cur || cur.dispatch_id !== b.dispatch_id) return [404, BODIES[404]];
      if (!text(b.reason, 2000)) return refused('reason');
      return { effect: set({ dispatch_id: null, status: 'Send cancelled' }), status: 201 };
  }
}

function write(id, kind, scenario, csrfOk, rawBytes) {
  if (!csrfOk) return [403, CSRF_FAILED];
  const s = current(id);
  let body;
  try {
    body = JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return [400, BODIES[400]];
  }
  const result = kind === 'respond' ? respond(s, body) : kind === 'reply' ? reply(s, body) : kind === 'assign' ? assign(s, body, id) : message(s, body);
  if (Array.isArray(result)) return result;
  if (scenario === 'wdrop0') return ['drop'];
  if (SCENARIO[scenario]) return SCENARIO[scenario];
  result.effect();
  bump(s);
  if (scenario === 'wdrop') return ['drop'];
  if (result.answer) return [result.status, result.answer()];
  if (kind === 'respond') return [200, { work_id: id, state: 'waiting', revision: s.revision }];
  return [201, { id: s.messages[0]?.draft_id ?? null, case_revision: s.caseRevision }];
}

/** One issue read or write. `scenario` is the cookie or header value. */
export function issueUpdatesLive({ method, url, scenario, csrfOk, persona, rawBytes }) {
  const found = ISSUE_UPDATES_PATH.exec(url.pathname);
  const status = Number(scenario);
  if (BODIES[status]) return [status, BODIES[status]];
  const id = Number(found[1] ?? found[3]);
  if (persona === 'none') return [404, BODIES[404]];
  const s = current(id);
  const issueId = found[4] === undefined ? null : Number(found[4]);
  if (issueId !== null && issueId !== s.issue.id) return [404, BODIES[404]];
  const part = found[5];
  if (method === 'post') {
    if (found[1] && found[2]) return write(id, 'respond', scenario, csrfOk, rawBytes);
    if (part === 'team-replies') return write(id, 'reply', scenario, csrfOk, rawBytes);
    if (part === 'assignment') return write(id, 'assign', scenario, csrfOk, rawBytes);
    if (part === 'messages') return write(id, 'message', scenario, csrfOk, rawBytes);
    return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  }
  if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (found[1]) return [200, found[2] === '/tracking' ? tracking(id, s) : found[2] ? followup(id, s) : work(id, s)];
  if (issueId === null) return [200, { case_revision: s.caseRevision, issues: [s.issue], next_before: null, owners: OWNERS, proofs: PROOFS }];
  if (part === 'messages') return [200, messages(s)];
  if (part) return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  return [200, detail(id, s)];
}
