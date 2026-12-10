// 10 Dec 2026 (L10 stations): the weekly client report on the station boards, in the live shapes of contract 1.102.0: for work ids 6301 to 6305
// GET /work/{id}, /tracking, /weekly-report and POST /reviews, /weekly-report, /weekly-report/sent. Every other id falls through. Sample data.
// 6301 the PMO Lead's review is the reader's turn (all three verdicts, the PM changed one section from Tola's update); 6302 the sources changed
// since Tola drafted and the PM may review them (the work is stuck on the review); 6303 the PM's update: editable, the review is under way;
// 6304 approved, sending is not set up so the PM records the send; 6305 sent and verified.
import { workLive } from './work-live.mjs';

export const WEEKLY_STATIONS_PATH = /^\/api\/v1\/work\/(630[1-5])(\/tracking|\/weekly-report|\/reviews|\/weekly-report\/sent)?$/;

const NOW = '2026-12-11T09:00:00Z';
const BODIES = {
  403: { code: 'forbidden', message: 'Your role does not allow this.' },
  404: { code: 'not_found', message: 'This record is unavailable.' },
  409: { code: 'stale_version', message: 'Someone changed this since you opened it.' },
  422: { code: 'invalid', message: 'The request was not accepted.', fields: [{ name: 'note', message: 'A note is needed to return or refuse.' }] },
};
const caseOf = (id) => `00000000-0000-4000-8000-0000000063${String(id).slice(2)}`;
const SECTIONS = [
  ['executive_summary', 'Driver app login screens finished on 9 December. Dispatch dashboard wireframes move to 14 December.'],
  ['status', 'Driver app login screens finished on 9 December. One issue closed (build server certificate).'],
  ['risks', 'Sign-off of the driver app screens is five days late, and three emails have had no reply.'],
  ['timeline', 'Dispatch dashboard wireframes move from 11 to 14 December while we wait for sign-off.'],
  ['next_steps', 'Start the dispatch dashboard build on 14 December if the screens are signed off.'],
];
const PARTS = (over = {}) => Object.fromEntries(['status', 'risks', 'timeline', 'next_steps'].map((k) => [k, { text: over[k] ?? SECTIONS.find(([key]) => key === k)[1], evidence_ids: [11, 12] }]));
const PREVIEW = (over = {}) => ({ id: 9301, title: 'Weekly update · Harbourline Fleet Tracker', number: 2, sections: SECTIONS.map(([key, text]) => ({ key, text: over[key] ?? text })) });
const week = () => ({
  meetings: { count: 1, items: [{ id: 1, label: 'Steering call held; 3 decisions and 6 actions recorded', at: '2026-12-08T10:00:00Z', evidence_id: 21 }] },
  actions: { count: 0, items: [] },
  milestones: { count: 2, items: [{ id: 2, label: 'Driver app login screens: finished', at: '2026-12-09T10:00:00Z', evidence_id: 22 }, { id: 3, label: 'Dispatch dashboard wireframes: moved to 14 Dec', at: '2026-12-08T09:00:00Z', evidence_id: null }] },
  issues: { count: 2, items: [{ id: 4, label: 'Opened: API access for the dispatch system not yet granted', at: '2026-12-02T10:00:00Z', evidence_id: null }, { id: 5, label: 'Closed: build server certificate renewed', at: '2026-12-10T10:00:00Z', evidence_id: 23 }] },
  changes: { count: 1, items: [{ id: 6, label: 'CR-001 still waiting for Harbourline’s decision', at: null, evidence_id: null }] },
});
const SELECTION = { template_id: 3, content_id: 9, start_at: '2026-12-06T23:00:00+00:00', end_at: '2026-12-11T23:00:00+00:00' };
const NONE = { mode: 'record', can_record_sent: false, record_reason: null, sent: null, can_record_answer: false, answers: [] };

const START = {
  6301: { state: 'action_needed', stations: ['done', 'done', 'current', 'todo'], revision: 7, caseRevision: 12, report: { document_version_id: 9301, preview: PREVIEW(), review_verdicts: ['approve', 'return', 'reject'], can_correct: false, editable_parts: null, source_checks: { token: 'checked', details: ['Timeline · The release date is agreed in the plan.'] }, changes: { by: 'Camala Chelsea', at: '2026-12-11T08:40:00Z', reason: 'The client has gone quiet through a third email.', items: [{ section: 'risks', was: 'Sign-off of the driver app screens is five days late. We are following up with the client.', now: 'Sign-off of the driver app screens is five days late, and three emails have had no reply.' }] }, next_action: 'Review the report, then approve, return or refuse it.' } },
  6302: { state: 'action_needed', stations: ['done', 'done', 'current', 'todo'], revision: 7, caseRevision: 12, blocker: 'Selected native report inventory changed; explicitly review the current source snapshot', report: { document_version_id: 9301, preview: PREVIEW(), review_verdicts: [], can_correct: true, editable_parts: PARTS(), sources_changed: true, next_action: 'Changed since Tola drafted: Issue ISS-001, Action ACT-3. Refresh the report; it goes back to the PMO Lead.' } },
  6303: { state: 'waiting', stations: ['done', 'done', 'current', 'todo'], revision: 7, caseRevision: 12, report: { document_version_id: 9301, preview: PREVIEW(), review_verdicts: [], can_correct: true, editable_parts: PARTS(), next_action: 'Waiting for the PMO Lead to review the report.' } },
  6304: { state: 'action_needed', stations: ['done', 'done', 'done', 'current'], revision: 8, caseRevision: 13, report: { document_version_id: 9301, preview: PREVIEW(), review_verdicts: [], can_correct: false, editable_parts: null, deck_url: '/api/v1/work/6304/weekly-report/deck/9301', sending: { ...NONE, can_record_sent: true }, next_action: 'Record that the report was sent to the client.' } },
  6305: { state: 'verified', stations: ['done', 'done', 'done', 'done'], revision: 9, caseRevision: 14, report: { document_version_id: 9301, preview: PREVIEW(), review_verdicts: [], can_correct: false, editable_parts: null, deck_url: '/api/v1/work/6305/weekly-report/deck/9301', sending: { ...NONE, can_record_sent: false, can_record_answer: true, sent: { to: 'Adaora Nwosu', how: 'Email', where: null, sent_on: '2026-12-11', by: 'Camala Chelsea', recorded_at: NOW } }, next_action: 'Nothing more to do.' } },
};

let live = {};
export const resetWeeklyStationsLive = () => {
  live = {};
};
const current = (id) => live[id] ?? { ...START[id] };
const readbackOf = (id) => {
  const c = current(id);
  const r = c.report;
  return {
    expected_revision: c.revision,
    case_revision: c.caseRevision,
    selection: SELECTION,
    editable_parts: null,
    draft: null,
    return_review_id: null,
    return_note: null,
    review_notes: [],
    recipients: [],
    evidence: [],
    activity_sources: [],
    citations: ['Project records for 2026-12-07 through the reporting cutoff 2026-12-11.'],
    final_checks: [],
    template_options: [],
    source_checks: null,
    sources_changed: false,
    changes: null,
    week: week(),
    collected_at: '2026-12-11T07:30:00Z',
    sending: NONE,
    deck_url: null,
    ...r,
  };
};
const STATIONS = [['week', 'The week', 'Tola', true], ['update', 'The update', 'Tola', true], ['review', 'PMO Lead review', 'the PMO Lead', false], ['publish', 'Send to the client', 'the configured publisher', false]];
function tracking(id) {
  const c = current(id);
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4102/tracking'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  const stations = STATIONS.map(([key, label, role, agent], i) => ({ key, label, role, agent, status: c.stations[i] }));
  const now = stations.find((s) => s.status === 'current')?.key ?? null;
  const mine = now === 'review' && c.report.review_verdicts.length > 0;
  const next = now === null ? { text: 'Done. Nothing more is needed on this line.', for_you: false, target: null, button: null } : mine ? { text: 'Review the report, then approve, return or refuse it.', for_you: true, target: 'weekly-report', button: 'Go to the review' } : { text: c.report.next_action, for_you: false, target: null, button: null };
  return { ...template, work_id: id, line: { stations, current_station: now, closed: false, next_step: next } };
}
const item = (id) => {
  const c = current(id);
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4101'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  return {
    ...template,
    id,
    case_id: caseOf(id),
    title: 'Weekly report',
    line: 'pmo-weekly-report/v1',
    state: c.state,
    status_label: c.state === 'verified' ? 'Verified' : 'Action needed',
    reference: 'WR-2026-50',
    output_url: null,
    tracking_url: `/api/v1/work/${id}/tracking`,
    agent: null,
    verified_at: c.state === 'verified' ? NOW : null,
    updated_at: `${NOW.slice(0, 17)}${String(c.revision).padStart(2, '0')}Z`,
    api_url: `/api/v1/work/${id}`,
    revision: c.revision,
    case_revision: c.caseRevision,
    actions: [],
    available_control: [],
    current_activity: null,
    blocker: c.blocker ?? null,
    tasks: [],
    next_step: c.report.next_action,
    panels: [{ key: 'weekly-report', url: `/api/v1/work/${id}/weekly-report`, contract_path: '/api/v1/work/{work_id}/weekly-report' }],
  };
};
const parse = (rawBytes) => {
  try {
    return JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return null;
  }
};
const invalid = (name, message) => [422, { code: 'invalid', message, fields: [{ name, message }] }];

function write(id, route, csrfOk, rawBytes) {
  if (!csrfOk) return [403, BODIES[403]];
  const c = current(id);
  const body = parse(rawBytes);
  if (!body) return [400, { code: 'bad_request', message: 'We could not read that request.' }];
  const r = c.report;
  if (body.expected_revision !== c.revision || body.case_revision !== c.caseRevision) return [409, BODIES[409]];
  if (route === '/reviews') {
    if (body.version_id !== r.document_version_id) return invalid('version_id', 'Decide the exact current report.');
    if (!r.review_verdicts.includes(body.verdict)) return [403, BODIES[403]];
    if (String(body.note).trim() === '') return invalid('note', 'A note is needed.');
    const approve = body.verdict === 'approve';
    live[id] = { ...c, state: 'processing', revision: c.revision + 1, caseRevision: c.caseRevision + 1, stations: approve ? ['done', 'done', 'done', 'current'] : ['done', 'current', 'todo', 'todo'], report: { ...r, review_verdicts: [], deck_url: approve ? `/api/v1/work/${id}/weekly-report/deck/9301` : null, sending: approve ? { ...NONE, can_record_sent: true } : NONE, next_action: approve ? 'Record that the report was sent to the client.' : 'The report was sent back.' } };
    return [200, { work_id: id, state: 'processing', revision: c.revision + 1, review_id: 9600 + c.revision }];
  }
  if (route === '/weekly-report/sent') {
    if (!r.sending?.can_record_sent) return [403, BODIES[403]];
    live[id] = { ...c, state: 'verified', revision: c.revision + 1, stations: ['done', 'done', 'done', 'done'], report: { ...r, sending: { ...NONE, can_record_answer: true, sent: { to: body.sent_to, how: body.how, where: body.where ?? null, sent_on: body.sent_on, by: 'Camala Chelsea', recorded_at: NOW } } } };
    return [200, { work_id: id, state: 'verified', revision: c.revision + 1 }];
  }
  if (!r.can_correct) return [403, BODIES[403]];
  if (String(body.reason).trim() === '') return invalid('reason', 'Say why the report changed.');
  const sections = Object.fromEntries(Object.entries(body.parts ?? {}).map(([k, v]) => [k, v.text]));
  live[id] = { ...c, state: 'processing', revision: c.revision + 1, caseRevision: c.caseRevision + 1, blocker: null, stations: ['done', 'current', 'todo', 'todo'], report: { ...r, sources_changed: false, preview: null, document_version_id: null, review_verdicts: [], editable_parts: PARTS(sections), next_action: 'Tola is assembling the report.' } };
  return [200, { work_id: id, state: 'processing', revision: c.revision + 1 }];
}

/** One weekly report read or write. */
export function weeklyStationsLive({ method, url, scenario, csrfOk, persona, rawBytes }) {
  const found = WEEKLY_STATIONS_PATH.exec(url.pathname);
  const status = Number(scenario);
  if (BODIES[status]) return [status, BODIES[status]];
  if (persona === 'none') return [404, BODIES[404]];
  const id = Number(found[1]);
  const part = found[2] ?? '';
  if (method === 'post') return part ? write(id, part, csrfOk, rawBytes) : [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (part === '') return [200, item(id)];
  if (part === '/tracking') return [200, tracking(id)];
  if (part === '/weekly-report') return [200, readbackOf(id)];
  return [404, BODIES[404]];
}
