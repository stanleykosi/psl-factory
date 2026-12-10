// 10 Dec 2026 (L08 Minutes stations): the minutes work page in the live shapes of contract 1.102.x: the work item, its tracking read (five
// stations: the meeting, decisions and actions, draft minutes, PMO Lead review, send), the minutes read, the project's people for the
// meeting form (including its client contacts) and the writes (confirm, send for review, decide, record the send, record the answer).
// Sample data (Harbourline Fleet Tracker). Work ids 5601 to 5608:
// 5601 the PM at Decisions & actions, Tola's suggestions ready (3 decisions, 6 actions: a client owner, one with no owner);
// 5602 Tola is still reading the notes (the meeting station is current; the PM may type); 5603 the draft is ready and the PM sends it for review;
// 5604 the PMO Lead's turn to review; 5605 approved, sending is not set up and the PM records the send; 5606 sent and verified with the client's
// answer; 5607 internal minutes, filed (no review, no send); 5608 returned by the PMO Lead, the PM confirms again.
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): a status number answers every route here with it; w409 and w422 answer the writes.
import { workLive } from './work-live.mjs';

export const MINUTES_PATH = /^\/api\/v1\/(?:work\/(560[1-9])(\/history|\/minutes|\/tracking|\/minutes\/confirmation|\/minutes\/review-request|\/minutes\/sent|\/minutes\/client-answer|\/reviews)?|projects\/(00000000-0000-4000-8000-00000000560[1-9])\/meetings\/options)$/;

const NOW = '2026-12-10T09:00:00Z';
const BODIES = {
  403: { code: 'forbidden', message: 'Your role does not allow this.' },
  404: { code: 'not_found', message: 'This record is unavailable.' },
  409: { code: 'stale_version', message: 'Someone changed this since you opened it.' },
  422: { code: 'invalid', message: 'The request was not accepted.', fields: [{ name: 'minutes', message: 'Check the minutes and try again.' }] },
};
const CSRF_FAILED = { code: 'csrf_failed', message: 'Your session check failed. Reload and try again.' };
const caseOf = (id) => `00000000-0000-4000-8000-00000000${id}`;

const KEYS = [['meeting', 'The meeting', 'Tola', true], ['actions', 'Decisions & actions', 'the person who records meetings', false], ['draft', 'Draft minutes', 'Tola', true], ['review', 'PMO Lead review', 'the PMO Lead', false], ['send', 'Send', 'the configured publisher', false]];
const NOTES = { source: 'upload', filename: 'steering-call-8-dec-transcript.txt', added_by: 'Camala Chelsea', added_at: '2026-12-09T08:40:00Z' };
const PEOPLE = { participants: [{ id: 11, label: 'Camala Chelsea' }, { id: 12, label: 'Kosisochukwu Eze' }], owners: [{ id: 11, label: 'Camala Chelsea' }, { id: 12, label: 'Kosisochukwu Eze' }, { id: 13, label: 'UI/UX Designer' }, { id: 14, label: 'Infrastructure Engineer' }] };
const CONTACTS = [{ key: 'person:1b2c3d00-0000-4000-8000-000000000001', name: 'Adaora Nwosu', role: 'Operations Director' }, { key: 'person:1b2c3d00-0000-4000-8000-000000000002', name: 'Emeka Obi', role: 'Fleet Manager' }];

const s = (n, kind, quote, title, extra = {}) => ({ key: `k${n}`, kind, quote, evidence_id: 7, proposed_title: title, proposed_owner_id: null, proposed_client_owner: null, proposed_due_on: null, ...extra });
const SUGGESTIONS = [
  s(1, 'decision', 'So the pilot stays in April, with full rollout in May.', 'The pilot stays in April 2027, with full rollout in May 2027.'),
  s(2, 'decision', 'Driver app first, then the dispatch dashboard.', 'The driver app is built first and the dispatch dashboard second.'),
  s(3, 'decision', 'Drivers will use their own phones, so no tablets.', 'Drivers use their own Android phones during the pilot, so no tablets are bought.'),
  s(4, 'action', 'We will send the updated screens to Adaora for sign-off by Friday.', 'Send the updated driver app screens to Adaora Nwosu for sign-off.', { proposed_owner_id: 13, proposed_due_on: '2026-12-11' }),
  s(5, 'action', 'I’ll turn the plan round by tomorrow, before Friday’s call.', 'Update the plan with the revised dashboard dates.', { proposed_owner_id: 11, proposed_due_on: '2026-12-11' }),
  s(6, 'action', 'I can get you the tracker list by the sixteenth.', 'Send the list of tracker device numbers for the 42 pilot vehicles.', { proposed_client_owner: 'Emeka Obi', proposed_due_on: '2026-12-16' }),
  s(7, 'action', 'Give me until the eighteenth to confirm the depot.', 'Confirm which depot hosts the April pilot.', { proposed_client_owner: 'Adaora Nwosu', proposed_due_on: '2026-12-18' }),
  s(8, 'action', 'Infrastructure will book the April pilot slot.', 'Book the April pilot slot for the Infrastructure Engineer.', { proposed_owner_id: 14, proposed_due_on: '2026-12-14' }),
  s(9, 'action', 'Someone needs to own the dispatch system access.', 'Name who is responsible for the dispatch system access.', { proposed_due_on: '2026-12-18' }),
];
const PREVIEW = [
  { heading: 'executive_summary', text: 'Purpose: Steering call\nThe steering call confirmed the April pilot and the order of the build.' },
  { heading: 'participants', text: 'Camala Chelsea, Kosisochukwu Eze, Adaora Nwosu (client), Emeka Obi (client)' },
  { heading: 'decisions', text: 'The pilot stays in April 2027, with full rollout in May 2027.\nThe driver app is built first and the dispatch dashboard second.\nDrivers use their own Android phones during the pilot, so no tablets are bought.' },
  { heading: 'actions', text: 'ACT-001: Send the updated driver app screens to Adaora Nwosu for sign-off.\nACT-002: Send the list of tracker device numbers for the 42 pilot vehicles.' },
];
const MEETING = {
  kind: 'status',
  held_at: '2026-12-08T10:00:00Z',
  purpose: 'Steering call',
  summary: 'The steering call confirmed the April pilot and the order of the build.',
  attendees: [{ name: 'Camala Chelsea', side: 'psl', role: null }, { name: 'Kosisochukwu Eze', side: 'psl', role: null }, { name: 'Adaora Nwosu', side: 'client', role: 'Operations Director' }, { name: 'Emeka Obi', side: 'client', role: 'Fleet Manager' }],
  decisions: SUGGESTIONS.filter((x) => x.kind === 'decision').map((x) => x.proposed_title),
};
const ACTIONS = [
  { id: 1, reference: 'ACT-001', description: 'Send the updated driver app screens to Adaora Nwosu for sign-off.', owner: 'UI/UX Designer', due_at: '2026-12-11T16:00:00Z', status: 'open' },
  { id: 2, reference: 'ACT-002', description: 'Send the list of tracker device numbers for the 42 pilot vehicles.', owner: 'Emeka Obi (client)', due_at: '2026-12-16T16:00:00Z', status: 'open' },
  { id: 3, reference: 'ACT-003', description: 'Run the access review with Seyi Okafor.', owner: 'Seyi Okafor (client)', due_at: '2026-12-18T16:00:00Z', status: 'open' },
];
const APPROVED = { id: 4, version_id: 21, verdict: 'approve', note: 'Reviewed.', by: 'Kosisochukwu Eze', at: '2026-12-09T10:30:00Z' };
const RETURNED = { id: 5, version_id: 20, verdict: 'return', note: 'Add the budget decision.', by: 'Kosisochukwu Eze', at: '2026-12-09T10:30:00Z' };
const DOC = (can) => ({ version_id: 21, audience: 'client', can_request_review: can, preview: PREVIEW });

/** Per work id: the state, the five stations' marks and what the minutes read holds. */
const START = {
  5601: { state: 'action_needed', revision: 5, caseRevision: 9, stations: ['done', 'current', 'todo', 'todo', 'todo'], mine: true, read: { stage: 'confirmation', can_confirm: true, suggestions: SUGGESTIONS, tola: { state: 'ready', message: null, summary: 'The steering call confirmed the April pilot and the order of the build.', purpose: 'Steering call', held_at: '2026-12-08T10:00' }, next_step: 'Confirm the meeting’s decisions and actions.' } },
  5602: { state: 'processing', revision: 3, caseRevision: 9, stations: ['current', 'todo', 'todo', 'todo', 'todo'], read: { stage: 'confirmation', can_confirm: true, extraction_id: null, tola: { state: 'reading', message: 'Tola is reading the notes. You can type the minutes now if you prefer.', summary: null, purpose: null, held_at: null }, next_step: 'Tola is reading the notes.' } },
  5603: { state: 'action_needed', revision: 8, caseRevision: 12, stations: ['done', 'done', 'current', 'todo', 'todo'], mine: true, read: { stage: 'publication', can_confirm: false, meeting: MEETING, actions: ACTIONS, document: DOC(true), review: { can_review: false, verdicts: [], reviewers: ['PMO Lead'], history: [] }, next_step: 'Send the draft minutes to the PMO Lead for review.' } },
  5604: { state: 'action_needed', revision: 9, caseRevision: 13, stations: ['done', 'done', 'done', 'current', 'todo'], mine: true, read: { stage: 'publication', can_confirm: false, meeting: MEETING, actions: ACTIONS, document: DOC(false), review: { can_review: true, verdicts: ['approve', 'return'], reviewers: ['PMO Lead'], history: [] }, next_step: 'Review the minutes, then approve or return them.' } },
  5605: { state: 'action_needed', revision: 10, caseRevision: 14, stations: ['done', 'done', 'done', 'done', 'current'], mine: true, read: { stage: 'publication', can_confirm: false, meeting: MEETING, actions: ACTIONS, document: DOC(false), review: { can_review: false, verdicts: [], reviewers: ['PMO Lead'], history: [APPROVED] }, sending: { mode: 'record', can_record_sent: true, record_reason: null, sent: null, can_record_answer: false, answers: [] }, next_step: 'Record that the minutes were sent to the client.' } },
  5606: { state: 'verified', revision: 12, caseRevision: 16, stations: ['done', 'done', 'done', 'done', 'done'], read: { stage: 'complete', can_confirm: false, meeting: MEETING, actions: ACTIONS, document: DOC(false), review: { can_review: false, verdicts: [], reviewers: ['PMO Lead'], history: [APPROVED] }, sending: { mode: 'record', can_record_sent: false, record_reason: 'The send of these minutes is already recorded.', sent: { to: 'Adaora Nwosu', how: 'Email', where: null, sent_on: '2026-12-09', by: 'Camala Chelsea', recorded_at: '2026-12-09T11:00:00Z' }, can_record_answer: true, answers: [{ id: 1, text: 'All fine. Thank you.', answered_on: '2026-12-10', by: 'Camala Chelsea', recorded_at: '2026-12-10T08:00:00Z' }] }, next_step: '' } },
  5607: { state: 'verified', revision: 8, caseRevision: 12, stations: ['done', 'done', 'done', 'skipped', 'skipped'], audience: 'internal', read: { stage: 'complete', can_confirm: false, audience: 'internal', meeting: MEETING, actions: ACTIONS, document: { ...DOC(false), audience: 'internal' }, next_step: '' } },
  5608: { state: 'action_needed', revision: 11, caseRevision: 15, stations: ['done', 'current', 'todo', 'todo', 'todo'], mine: true, read: { stage: 'confirmation', can_confirm: true, suggestions: [], tola: { state: 'unavailable', message: 'Tola could not read these notes just now. Type the summary, decisions and actions from the notes.', summary: null, purpose: null, held_at: null }, returned: { by: 'Kosisochukwu Eze', note: 'Add the budget decision.', at: '2026-12-09T10:30:00Z' }, review: { can_review: false, verdicts: [], reviewers: ['PMO Lead'], history: [RETURNED] }, earlier: { kind: 'status', occurred_at: '2026-12-08T10:00:00Z', purpose: 'Steering call', summary: 'The steering call confirmed the April pilot.', participant_ids: [11], client_attendee_keys: [CONTACTS[0].key], decisions: ['The pilot stays in April 2027.'] }, next_step: 'Confirm the meeting’s decisions and actions.' } },
  // 10 Dec 2026: approved and filed for a person with access at PSL, attendance never recorded: the PM has not yet recorded a send to the client
  5609: { state: 'verified', revision: 13, caseRevision: 17, stations: ['done', 'done', 'done', 'done', 'done'], read: { stage: 'complete', can_confirm: false, meeting: { ...MEETING, attendees: [] }, actions: ACTIONS, document: DOC(false), review: { can_review: false, verdicts: [], reviewers: ['PMO Lead'], history: [APPROVED] }, delivery: { job_id: 1, state: 'confirmed', recipients: [{ name: 'Camala Chelsea', status: 'delivered', receipt_id: 4, recorded_at: '2026-12-10T12:47:00Z' }] }, sending: { mode: 'factory', can_record_sent: true, record_reason: null, sent: null, can_record_answer: false, answers: [] }, next_step: '' } },
};

let live = {};
export const resetMinutesLive = () => {
  live = {};
};
const current = (id) => live[id] ?? START[id];

const readbackOf = (id) => {
  const c = current(id);
  return {
    expected_revision: c.revision,
    case_revision: c.caseRevision,
    source_head_id: 1,
    notes_evidence_id: 7,
    predecessor_id: null,
    extraction_id: c.read.suggestions?.length ? 3 : null,
    confirmed_meeting_version_id: null,
    suggestions: [],
    delivery: null,
    audience: c.audience ?? 'client',
    actions: [],
    earlier: null,
    returned: null,
    meeting: null,
    notes: NOTES,
    tola: { state: 'ready', message: null, summary: null, purpose: null, held_at: null },
    can_confirm: false,
    stage: 'confirmation',
    document: null,
    reference: 'MTG-004',
    review: { can_review: false, verdicts: [], reviewers: ['PMO Lead'], history: [] },
    sending: { mode: 'record', can_record_sent: false, record_reason: null, sent: null, can_record_answer: false, answers: [] },
    ...c.read,
  };
};

function tracking(id) {
  const c = current(id);
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4102/tracking'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  const stations = KEYS.map(([key, label, role, agent], i) => ({ key, label, role, agent, status: c.stations[i] }));
  const now = stations.find((x) => x.status === 'current')?.key ?? null;
  const text = c.read.next_step || 'Done. Nothing more is needed on this line.';
  const next = now === null ? { text: 'Done. Nothing more is needed on this line.', for_you: false, target: null, button: null } : { text, for_you: c.mine === true, target: c.mine ? 'minutes' : null, button: c.mine ? 'Go to the minutes' : null };
  return { ...template, work_id: id, line: { stations, current_station: now, closed: false, next_step: next } };
}

const LABELS = { processing: 'Processing', action_needed: 'Action needed', waiting: 'Waiting', verified: 'Verified' };
function item(id) {
  const c = current(id);
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4101'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  return {
    ...template,
    id,
    case_id: caseOf(id),
    title: 'Steering call, 8 Dec 2026',
    line: 'pmo-minutes/v1',
    state: c.state,
    status_label: LABELS[c.state],
    reference: 'MTG-004',
    output_url: null,
    tracking_url: `/api/v1/work/${id}/tracking`,
    agent: null,
    verified_at: c.state === 'verified' ? '2026-12-10T08:30:00Z' : null,
    updated_at: `${NOW.slice(0, 17)}${String(c.revision).padStart(2, '0')}Z`,
    api_url: `/api/v1/work/${id}`,
    revision: c.revision,
    case_revision: c.caseRevision,
    actions: [],
    available_control: [],
    current_activity: null,
    tasks: [],
    next_step: c.read.next_step,
    panels: [{ key: 'minutes', url: `/api/v1/work/${id}/minutes`, contract_path: '/api/v1/work/{work_id}/minutes' }],
  };
}

const parse = (rawBytes) => {
  try {
    return JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return null;
  }
};
const invalid = (name, message) => [422, { code: 'invalid', message, fields: [{ name, message }] }];

function write(id, route, scenario, csrfOk, rawBytes) {
  if (!csrfOk) return [403, CSRF_FAILED];
  const c = current(id);
  const body = parse(rawBytes);
  if (!body || typeof body !== 'object') return [400, { code: 'bad_request', message: 'We could not read that request.' }];
  if (scenario === 'w409') return [409, BODIES[409]];
  if (scenario === 'w422') return [422, BODIES[422]];
  if (body.expected_revision !== c.revision || body.case_revision !== c.caseRevision) return [409, BODIES[409]];
  const step = (patch, read = {}) => {
    live[id] = { ...c, ...patch, revision: c.revision + 1, caseRevision: c.caseRevision + 1, read: { ...c.read, ...read } };
    return [200, { work_id: id, state: live[id].state, revision: live[id].revision }];
  };
  if (route === '/minutes/confirmation') {
    if (!c.read.can_confirm) return [403, BODIES[403]];
    const m = body.minutes ?? {};
    if (!m.summary || !m.purpose || !m.occurred_at) return invalid('minutes', 'Say what the meeting was about.');
    const keys = m.client_attendee_keys ?? [];
    if (!keys.every((k) => CONTACTS.some((x) => x.key === k))) return invalid('minutes', 'Choose client attendees from the project’s client contacts.');
    const attendees = [...(m.participant_ids ?? []).map((pid) => ({ name: PEOPLE.participants.find((p) => p.id === pid)?.label ?? 'Someone', side: 'psl', role: null })), ...keys.map((k) => ({ ...CONTACTS.find((x) => x.key === k), side: 'client' })).map((x) => ({ name: x.name, side: 'client', role: x.role }))];
    return step({ state: 'processing', stations: ['done', 'done', 'current', 'todo', 'todo'] }, { stage: 'draft', can_confirm: false, meeting: { ...MEETING, attendees, decisions: (m.decisions ?? []).map((d) => d.text) }, next_step: 'Tola is drafting the minutes.' });
  }
  if (route === '/minutes/review-request') {
    if (!c.read.document?.can_request_review) return [403, BODIES[403]];
    return step({ state: 'waiting', stations: ['done', 'done', 'done', 'current', 'todo'], mine: false }, { document: DOC(false), next_step: 'Waiting for the PMO Lead to review the minutes.' });
  }
  if (route === '/reviews') {
    if (!c.read.review?.can_review || !c.read.review.verdicts.includes(body.verdict)) return [403, BODIES[403]];
    if (body.verdict === 'return' && String(body.note).trim() === '') return invalid('note', 'A note is needed to return.');
    const approve = body.verdict === 'approve';
    return step(
      { state: 'waiting', stations: approve ? ['done', 'done', 'done', 'done', 'current'] : ['done', 'current', 'todo', 'todo', 'todo'], mine: false },
      { review: { can_review: false, verdicts: [], reviewers: ['PMO Lead'], history: [{ ...(approve ? APPROVED : RETURNED), note: body.note || 'Approved', at: NOW }] }, next_step: approve ? 'Waiting for the project’s PM to record that the minutes were sent.' : 'The minutes were sent back.' },
    );
  }
  if (route === '/minutes/sent') {
    if (!c.read.sending?.can_record_sent) return [403, BODIES[403]];
    if (String(body.sent_to ?? '').trim() === '') return invalid('sent_to', 'Say who it was sent to.');
    return step({ state: 'verified', stations: ['done', 'done', 'done', 'done', 'done'], mine: false }, { stage: 'complete', sending: { ...c.read.sending, can_record_sent: false, sent: { to: body.sent_to, how: body.how, where: body.where ?? null, sent_on: body.sent_on, by: 'Camala Chelsea', recorded_at: NOW }, can_record_answer: true }, next_step: '' });
  }
  if (route === '/minutes/client-answer') {
    if (!c.read.sending?.can_record_answer) return [403, BODIES[403]];
    return step({}, { sending: { ...c.read.sending, answers: [...c.read.sending.answers, { id: 9, text: body.answer, answered_on: body.answered_on, by: 'Camala Chelsea', recorded_at: NOW }] } });
  }
  return [404, BODIES[404]];
}

/** One minutes read or write. `scenario` is the cookie or header value. */
export function minutesLive({ method, url, scenario, csrfOk, persona, rawBytes }) {
  const found = MINUTES_PATH.exec(url.pathname);
  const status = Number(scenario);
  if (BODIES[status]) return [status, BODIES[status]];
  if (persona === 'none') return [404, BODIES[404]];
  if (found[3] !== undefined) {
    return [200, { revision: 9, ...PEOPLE, proofs: [], more_participants: false, more_owners: false, more_proofs: false, client_contacts: CONTACTS }];
  }
  const id = Number(found[1]);
  const route = found[2];
  if (method === 'post') return write(id, route, scenario, csrfOk, rawBytes);
  if (route === '/minutes') return [200, readbackOf(id)];
  if (route === '/tracking') return [200, tracking(id)];
  return [200, item(id)];
}
