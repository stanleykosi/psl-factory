// 6 Dec 2026 ("Yes, all lines"): work items whose tracking read carries the line's own stations and the reader's next step (API 1.65.0,
// GET /work/{id}/tracking `line`). Integer ids 4730 to 4749 only; every other id falls through. Sample data; no business rules. Reads only.
// A panel's url may point at another mock id's read (the weekly report and the change request), so the page draws a real panel to jump to.
// 4730 minutes at Confirm decisions & actions, the reader's turn; 4731 weekly report at PMO Lead review, the reader's turn (button to the
// review); 4732 change request at Decide the change, waiting for the deciders; 4733 escalation not escalated (later stations not on this
// path, done); 4734 issue follow-up at Investigate, Tola at work; 4735 RFP response at Record the outcome, waiting for the PM.
import { workLive } from './work-live.mjs';

export const LINE_STATIONS_PATH = /^\/api\/v1\/work\/(47[34]\d)(\/tracking|\/minutes)?$/;

const NOW = '2026-12-06T09:00:00Z';
const BODY_404 = { code: 'not_found', message: 'This record is unavailable.' };
const BODY_409 = { code: 'stale_revision', message: 'Someone changed this since you opened it.' };

// [key, label, role, agent] per line, in order: the line boards' steps (apps/workflows/line_stations.py)
const LINES = {
  'pmo-minutes/v1': [['suggest', 'Suggest decisions & actions', 'Tola', true], ['confirm', 'Confirm decisions & actions', 'the person who records meetings'], ['draft', 'Draft the minutes', 'Tola', true], ['review', 'Review for the client', 'the PMO Lead'], ['publish', 'Publish', 'the configured publisher'], ['verify', 'Verify', 'the factory']],
  'pmo-weekly-report/v1': [['collect', 'Collect the week’s records', 'the factory'], ['write', 'Write the update', 'the PM'], ['assemble', 'Assemble the report', 'Tola', true], ['review', 'PMO Lead review', 'the PMO Lead'], ['publish', 'Publish to the client', 'the configured publisher'], ['check', 'Check delivery', 'the factory'], ['verify', 'Verify client receipts', 'the factory']],
  'pmo-change/v1': [['impact', 'Assess impact', 'Engineering, QA, Infra and Security (recorded by the PM)'], ['decide', 'Decide the change', 'the deciders'], ['authorize', 'Authorise', 'the change authoriser'], ['notice', 'Change notice', 'Tola', true], ['execution', 'Execution evidence', 'the PM with Engineering and QA'], ['golive', 'Go-live note', 'Tola', true], ['close', 'Close with signatures', 'the PM'], ['verify', 'Verify closure', 'the factory']],
  'pmo-escalation/v1': [['investigate', 'Investigate', 'Tola', true], ['decide', 'Decide whether to escalate', 'the PMO Lead'], ['draft', 'Draft the communication', 'Tola', true], ['review', 'Review the communication', 'the PMO Lead'], ['publish', 'Publish', 'the configured publisher'], ['check', 'Check delivery', 'the factory'], ['verify', 'Verify receipts', 'the factory']],
  'pmo-issues/v1': [['investigate', 'Investigate the issue', 'Tola', true], ['owner', 'Owner acknowledges & reports', 'the issue’s owner'], ['verify', 'Verify the follow-up', 'the factory']],
  'rfp-response/v1': [['investigate', 'Investigate', 'Tola', true], ['prepare', 'Prepare the response', 'Tola', true], ['review', 'Response review', 'the PMO Lead and Engineering Lead'], ['approvals', 'Commercial approvals', 'the PM, PMO Lead and CEO'], ['draft', 'Draft the submission', 'Tola', true], ['docreview', 'Submission review', 'the document reviewer'], ['submit', 'Submit', 'the configured publisher'], ['outcome', 'Record the outcome', 'the PM'], ['handoff', 'Hand off or archive', 'the factory']],
};

/** The line's stations with `current` current, earlier ones done and later ones not yet; `skipped` keys are not on this path. */
const stations = (line, current, skipped = []) => {
  const at = LINES[line].findIndex(([key]) => key === current);
  return LINES[line].map(([key, label, role, agent = false], i) => ({
    key, label, role, agent,
    status: skipped.includes(key) ? 'skipped' : at === -1 || i < at ? 'done' : i === at ? 'current' : 'todo',
  }));
};
const step = (text, for_you = false, target = null, button = null) => ({ text, for_you, target, button });
const panel = (key, url) => ({ key, url, contract_path: null });

const ITEMS = {
  4730: { line: 'pmo-minutes/v1', title: 'Minutes: weekly sync, Lagoon Health', reference: 'MIN-0141', current: 'confirm',
    next: step('Confirm the meeting’s decisions and actions.', true) },
  4740: { line: 'pmo-minutes/v1', title: 'Minutes: weekly sync, Atlas', reference: 'MTG-001', current: 'confirm', panels: [panel('minutes', '/api/v1/work/4740/minutes')],
    next: step('Confirm the meeting’s decisions and actions.', true) },
  4741: { line: 'pmo-minutes/v1', title: 'Minutes: kick-off, Atlas', reference: 'MTG-002', current: 'publish', panels: [panel('minutes', '/api/v1/work/4741/minutes')],
    next: step('Record that the minutes were sent to the client.', true) },
  4731: { line: 'pmo-weekly-report/v1', title: 'Weekly update for Lagoon Health', reference: 'WR-0212', current: 'review', skipped: ['check'],
    panels: [panel('weekly-report', '/api/v1/work/4130/weekly-report')],
    next: step('Review the report, then approve, return or refuse it.', true, 'weekly-report', 'Go to the review') },
  4732: { line: 'pmo-change/v1', title: 'Add SMS appointment reminders', reference: 'CR-0031', current: 'decide',
    panels: [panel('change', '/api/v1/work/4902/change')],
    next: step('Waiting for the deciders to decide the change.') },
  4733: { line: 'pmo-escalation/v1', title: 'Escalation: late test accounts', reference: 'ESC-0017', current: null, skipped: ['draft', 'review', 'publish', 'check', 'verify'],
    state: 'verified', status_label: 'Not escalated', next: step('Done. Nothing more is needed on this line.') },
  4734: { line: 'pmo-issues/v1', title: 'Android login fails after update', reference: 'ISS-0088', current: 'investigate',
    next: step('Tola is investigating the issue. Nothing is needed from you now.') },
  4735: { line: 'rfp-response/v1', title: 'RFP response for Lagoon Health', reference: 'RFP-0042', current: 'outcome',
    next: step('Waiting for the PM to record the client’s decision.') },
};

const item = (id) => {
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4101'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  const it = ITEMS[id];
  return {
    ...template,
    id,
    title: it.title,
    line: it.line,
    state: it.state ?? 'waiting',
    status_label: it.status_label ?? 'Waiting',
    reference: it.reference,
    output_url: null,
    tracking_url: `/api/v1/work/${id}/tracking`,
    agent: 'Tola',
    verified_at: null,
    updated_at: NOW,
    api_url: `/api/v1/work/${id}`,
    revision: 4,
    case_revision: 30,
    next_step: 'Continue eligible work or wait for the current owner',
    blocker: '',
    tasks: [],
    actions: it.state === 'verified' ? [] : ['background'],
    available_control: it.state === 'verified' ? [] : ['cancel'],
    panels: it.panels ?? [],
  };
};

const tracking = (id) => {
  const it = ITEMS[id];
  const list = ['intake', 'execution', 'decision', 'delivery', 'verified'].map((key, i) => ({ key, name: key, position: i + 1, status: 'pending', owner: null }));
  return {
    work_id: id, as_of: NOW, next_step: 'Continue eligible work or wait for the current owner', blocker: '', owner: null,
    station: list[0], stations: list, started_at: '2026-12-01T09:00:00Z', started_by: 'Ada Obi', verified_at: null,
    facts: { drafted: null, reviewed: null, approved: null, sent: null, receipt: null, verified: false },
    line: { stations: stations(it.line, it.current, it.skipped), current_station: it.current, closed: false, next_step: it.next },
    worker_history_url: `/api/v1/work/${id}/history?kind=worker`, decision_history_url: `/api/v1/work/${id}/history?kind=decision`,
    evidence_history_url: `/api/v1/work/${id}/history?kind=evidence`, can_record_delivery_observation: false, delivery_observation_url: null,
    uncertain_effects: [], last_activity: null,
  };
};


// 9 Dec 2026 (line 8): the minutes read in the live shape of contract 1.82.x. 4740 waits for the PM to confirm (returned once by the PMO Lead);
// 4741 is approved and waits for the PM to record that the client got them.
const minutes = (id) => {
  const base = {
    expected_revision: 4, case_revision: 30, source_head_id: 1, notes_evidence_id: 7, predecessor_id: null, extraction_id: 3, confirmed_meeting_version_id: null,
    suggestions: [], delivery: null, audience: 'client', actions: [], earlier: null, returned: null,
    review: { can_review: false, verdicts: [], reviewers: ['PMO Lead'], history: [] },
    sending: { mode: 'record', can_record_sent: false, record_reason: null, sent: null, can_record_answer: false, answers: [] },
  };
  if (id === 4740) {
    return { ...base, stage: 'confirmation', reference: 'MTG-001', can_confirm: true, document: null, next_step: 'Confirm the meeting’s decisions and actions.',
      returned: { by: 'Kosisochukwu Alimba', note: 'Add the budget decision.', at: '2026-12-08T10:15:00Z' },
      review: { ...base.review, history: [{ id: 2, version_id: 3, verdict: 'return', note: 'Add the budget decision.', by: 'Kosisochukwu Alimba', at: '2026-12-08T10:15:00Z' }] },
      earlier: { kind: 'status', occurred_at: '2026-12-08T09:00:00Z', purpose: 'Review delivery plan and dependencies', summary: 'Phase one agreed.', participant_ids: [11, 12], decisions: ['Go ahead with phase one.'] },
      actions: [{ id: 1, reference: 'ACT-001', description: 'Investigate the dependency.', owner: 'Camala Chelsea', due_at: '2026-12-11T16:00:00Z', status: 'open' }] };
  }
  return { ...base, stage: 'sending', reference: 'MTG-002', can_confirm: false, next_step: 'Record that the minutes were sent to the client.',
    document: { version_id: 6, audience: 'client', can_request_review: false, preview: [{ heading: 'executive_summary', text: 'Purpose: Kick-off\nAgreed phase one.' }, { heading: 'decisions', text: 'Go ahead with phase one.' }] },
    review: { can_review: false, verdicts: [], reviewers: ['PMO Lead'], history: [{ id: 3, version_id: 6, verdict: 'approve', note: 'Reviewed.', by: 'Kosisochukwu Alimba', at: '2026-12-09T08:30:00Z' }] },
    sending: { ...base.sending, can_record_sent: true },
    actions: [{ id: 2, reference: 'ACT-002', description: 'Share the plan.', owner: 'Camala Chelsea', due_at: '2026-12-12T16:00:00Z', status: 'open' }] };
};

/** One read of a work item with its line's stations. Writes are not served here. */
export function lineStationsLive({ method, url, persona }) {
  const found = LINE_STATIONS_PATH.exec(url.pathname);
  const id = Number(found[1]);
  if (persona === 'none' || !ITEMS[id]) return [404, BODY_404];
  if (method !== 'get') return [409, BODY_409];
  if (found[2] === '/minutes') return id === 4740 || id === 4741 ? [200, minutes(id)] : [404, BODY_404];
  return found[2] ? [200, tracking(id)] : [200, item(id)];
}
