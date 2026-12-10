// F-122: the leadership report (SCR-52) in the live shapes of contract 1.24.0: GET and POST /projects/{case}/leadership-report-intake,
// and for work ids 7101 to 7108 GET /work/{id}, /history, /leadership-report and POST /reviews, /leadership-report, /actions.
// Every other id falls through. Sample data; no business rules. Read in the project's numbered form too (P-nnnn).
// 7101 monthly drafting (no sections yet, one project left out); 7102 monthly review (five sections, one unknown, verdicts all three,
// can correct; actions and changes not counted); 7103 Tuesday sent, one recipient without a receipt, reconcile listed; 7104 monthly
// received, every recipient has a receipt, output link; 7105 the item's revision is null (the readback still works); 7106 not yours
// (404); 7107 monthly review that offers only approve; 7108 monthly review that offers nothing and cannot be corrected.
// 10 Dec 2026 (L11 stations): 7109 monthly review on the station page (period and draft done, review is the reader's turn), 7110 delivered
// (every station done, every recipient has a receipt), 7111 the draft is being written (the draft station is current, nothing to read yet), 7112
// the Tuesday update (no review; the review station is skipped). These four serve /tracking, the others do not (they keep the plain page).
// Intake: the project number n picks the answer: n mod 3 is 1 (every project available, one template), 2 (own projects only, no
// template), 0 (every project available, two templates). A start for a project answers 201 with work 7101.
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): a status number answers every route here with it; for the writes
// w403, w403csrf, w409, w422, w429, w503, w500, wdrop (the write ran, the answer is lost), wdrop0 (nothing ran); for the start
// start_stale (409 once), start_uncertain (503 on the first send of a key), start_drop (the answer is lost on the first send of a
// key, the start ran), start_422 (a period field), start_429, start_503, csrf_failed, start_denied, start_missing.
import { workLive } from './work-live.mjs';

export const LEADERSHIP_PATH = /^\/api\/v1\/(?:work\/(71(?:0[1-8]|09|1[0-2]))(\/history|\/leadership-report|\/reviews|\/actions|\/tracking)?|projects\/([^/]+)\/leadership-report-intake)$/;

const NOW = '2026-11-26T09:00:00Z';
const BODIES = {
  400: { code: 'bad_request', message: 'We could not read that request.' },
  401: { code: 'not_signed_in', message: 'Sign in to continue.' },
  403: { code: 'forbidden', message: 'Your role does not allow this.' },
  404: { code: 'not_found', message: 'This record is unavailable.' },
  409: { code: 'stale_version', message: 'Someone changed this since you opened it.' },
  422: { code: 'invalid', message: 'The request was not accepted.', fields: [{ name: 'note', message: 'A note is needed to return or refuse.' }] },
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

const caseOf = (id) => `00000000-0000-4000-8000-0000000071${String(id).slice(2)}`;
const section = (text, evidence = [], coverage = 'supported') => ({ text, evidence_ids: evidence, coverage });
const MONTHLY = () => ({
  delivery_health: section('Delivery was steady across the month; two milestones moved by a week.', [301, 302, 303]),
  risks: section('Two vendor risks stay open.', [304], 'partial'),
  performance: section('', [], 'unknown'),
  escalations: section('Two escalations reached the CTO and one is closed.', [305, 306]),
  critical_incidents: section('No critical incident was recorded.', [], 'not_applicable'),
});
const TUESDAY = () => ({
  progress: section('Most projects are on plan.', [311, 312]),
  risks: section('One dependency may slip.', [313], 'partial'),
  blockers: section('No blocker was reported.', []),
  dependencies: section('The shared environment is needed by two projects.', [314]),
});
const DRAFTED = '2026-11-26T08:15:00Z';
/** The report as it reads: the headline, then each section in the order of the sections given, the way the server's `document` carries it. */
const documentOf = (sections, decision = null, role = 'CEO') => ({
  sections: [
    { key: 'executive_summary', text: 'Monthly executive · 1 Nov to 30 Nov 2026. Selected PMO evidence only.', coverage: null },
    ...Object.entries(sections).map(([key, v]) => ({ key, text: v.text, coverage: v.coverage })),
  ],
  drafted_at: DRAFTED,
  review_role: role,
  decision,
});
const COUNTS = [
  { domain: 'meetings', count: 41 },
  { domain: 'issues', count: 12 },
  { domain: 'milestones', count: 3 },
  { domain: 'escalations', count: 2 },
];
const SELECTION = (kind, audience) => ({
  template_id: 3,
  content_id: null,
  start_at: '2026-10-31T23:00:00+00:00',
  end_at: '2026-11-30T23:00:00+00:00',
  kind,
  audience,
  selections: { meetings: [], actions: [], milestones: [], issues: [], changes: [], escalations: [] },
  scope: { mode: 'all_psl_projects', actor: 5, domains: ['meetings', 'actions', 'milestones', 'issues', 'changes', 'escalations'], register_id: 1 },
});
const coverage = (patch = {}) => ({ scope: 'all_psl_projects', captured_at: NOW, projects: 5, counts: COUNTS, project_register: [], ...patch });
const RECIPIENTS = [
  { name: 'Ifeoma Nwosu', status: 'received', receipt_id: 81, recorded_at: '2026-11-27T09:05:00Z' },
  { name: 'Tunde Bello', status: 'received', receipt_id: 82, recorded_at: '2026-11-27T09:06:00Z' },
];

const START = {
  7101: {
    state: 'processing',
    revision: 4,
    caseRevision: 12,
    activity: { label: 'Drafting the monthly report', watching: true },
    report: { kind: 'monthly_executive', audience: 'management', editable_sections: null, document_version_id: null, review_verdicts: [], can_correct: false, recipients: [], next_action: 'Tola is drafting the report.', coverage: coverage({ project_register: [{ id: '5f1d0000-0000-4000-8000-000000000001', name: 'Kora Logistics', unavailable_domains: ['issues'] }] }) },
  },
  7102: {
    state: 'action_needed',
    revision: 7,
    caseRevision: 12,
    report: { kind: 'monthly_executive', audience: 'management', editable_sections: MONTHLY(), document_version_id: 9001, review_verdicts: ['approve', 'return', 'reject'], can_correct: true, recipients: [], next_action: 'Decide whether this report goes out.', coverage: coverage({ project_register: [{ id: '5f1d0000-0000-4000-8000-000000000001', name: 'Kora Logistics', unavailable_domains: ['issues', 'changes'] }] }) },
  },
  7103: {
    state: 'awaiting_reconciliation',
    stations: ['done', 'done', 'skipped', 'current'],
    revision: 5,
    caseRevision: 9,
    actions: ['reconcile'],
    report: { kind: 'internal_tuesday', audience: 'internal', editable_sections: TUESDAY(), document_version_id: 9003, review_verdicts: [], can_correct: false, recipients: [...RECIPIENTS.slice(0, 1), { name: 'Amaka Eze', status: 'checking', receipt_id: null, recorded_at: null }], next_action: 'Check the last delivery before marking it received.', coverage: coverage({ scope: 'approved_project_scope', projects: 3 }) },
  },
  7104: {
    state: 'verified',
    revision: 9,
    caseRevision: 14,
    output_url: '/api/v1/work/7104/output',
    stations: ['done', 'done', 'done', 'done'],
    report: { kind: 'monthly_executive', audience: 'internal', editable_sections: MONTHLY(), document_version_id: 9004, review_verdicts: [], can_correct: false, recipients: RECIPIENTS, next_action: 'Nothing more to do.', coverage: coverage() },
  },
  7105: {
    state: 'action_needed',
    revision: null,
    caseRevision: null,
    report: { kind: 'monthly_executive', audience: 'management', editable_sections: MONTHLY(), document_version_id: 9005, review_verdicts: ['approve', 'return', 'reject'], can_correct: true, recipients: [], next_action: 'Decide whether this report goes out.', coverage: coverage({ scope: 'selected_records' }) },
    readbackRevision: 3,
    readbackCase: 6,
  },
  7107: {
    state: 'action_needed',
    revision: 6,
    caseRevision: 11,
    report: { kind: 'monthly_executive', audience: 'internal', editable_sections: MONTHLY(), document_version_id: 9007, review_verdicts: ['approve'], can_correct: true, recipients: [], next_action: 'Decide whether this report goes out.', coverage: coverage() },
  },
  7108: {
    state: 'waiting',
    revision: 6,
    caseRevision: 11,
    report: { kind: 'monthly_executive', audience: 'internal', editable_sections: MONTHLY(), document_version_id: 9008, review_verdicts: [], can_correct: false, recipients: [], next_action: 'The report is waiting for its reviewer.', coverage: coverage() },
  },
};

START[7109] = {
  state: 'action_needed',
  revision: 7,
  caseRevision: 12,
  stations: ['done', 'done', 'current', 'todo'],
  report: { kind: 'monthly_executive', audience: 'management', editable_sections: MONTHLY(), document_version_id: 9109, review_verdicts: ['approve', 'return', 'reject'], can_correct: true, recipients: [], next_action: 'Decide whether this report goes out.', document: documentOf(MONTHLY()), coverage: coverage({ project_register: [{ id: '5f1d0000-0000-4000-8000-000000000001', name: 'Kora Logistics', unavailable_domains: ['issues', 'changes'] }, { id: '5f1d0000-0000-4000-8000-000000000002', name: 'Lendora Planning portal', unavailable_domains: [] }] }) },
};
START[7110] = {
  state: 'verified',
  revision: 9,
  caseRevision: 14,
  output_url: '/api/v1/work/7110/output',
  stations: ['done', 'done', 'done', 'done'],
  report: { kind: 'monthly_executive', audience: 'internal', editable_sections: null, document_version_id: 9110, review_verdicts: [], can_correct: false, recipients: RECIPIENTS, next_action: 'Nothing more to do.', document: documentOf(MONTHLY(), { verdict: 'approve', by: 'Ojowa Odunayo', at: '2026-11-26T10:30:00Z' }), coverage: coverage() },
};
START[7111] = {
  state: 'processing',
  revision: 4,
  caseRevision: 12,
  stations: ['done', 'current', 'todo', 'todo'],
  activity: { label: 'Drafting the monthly report', watching: true },
  report: { kind: 'monthly_executive', audience: 'management', editable_sections: null, document_version_id: null, review_verdicts: [], can_correct: false, recipients: [], next_action: 'Tola is drafting the report.', document: null, coverage: coverage() },
};
START[7112] = {
  state: 'processing',
  revision: 6,
  caseRevision: 10,
  stations: ['done', 'done', 'skipped', 'current'],
  report: { kind: 'internal_tuesday', audience: 'internal', editable_sections: null, document_version_id: 9112, review_verdicts: [], can_correct: false, recipients: [], next_action: 'The report is being sent.', document: { ...documentOf(TUESDAY(), null, null) }, coverage: coverage({ scope: 'approved_project_scope', projects: 3 }) },
};

let live = {};
let sentKeys = new Map();
let staleSpent = false;
export const resetLeadershipLive = () => {
  live = {};
  sentKeys = new Map();
  staleSpent = false;
};
const current = (id) => live[id] ?? { ...START[id] };
const readbackOf = (id) => {
  const c = current(id);
  const r = c.report;
  return {
    expected_revision: c.readbackRevision ?? c.revision,
    case_revision: c.readbackCase ?? c.caseRevision,
    kind: r.kind,
    audience: r.audience,
    selection: SELECTION(r.kind, r.audience),
    coverage: r.coverage,
    editable_sections: r.editable_sections,
    document_version_id: r.document_version_id,
    review_verdicts: r.review_verdicts,
    can_correct: r.can_correct,
    recipients: r.recipients,
    next_action: r.next_action,
    // the server's `document`: what the report reads and who decided it (null when the reader cannot read it)
    document: r.document !== undefined ? r.document : r.editable_sections ? documentOf(r.editable_sections, null, r.kind === 'monthly_executive' ? 'CEO' : null) : null,
  };
};
const STATION_LABELS = [['period', 'The period', 'Tola', true], ['draft', 'Draft', 'Tola', true], ['review', 'Review', 'the leadership reviewer', false], ['publish', 'Publish', 'the configured publisher', false]];
/** The tracking read's stations as the server walks them (apps/workflows/line_stations.py): period, draft, review, publish. */
function tracking(id) {
  const c = current(id);
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4102/tracking'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  const marks = c.stations;
  const stations = STATION_LABELS.map(([key, label, role, agent], i) => ({ key, label, role, agent, status: marks[i] }));
  const now = stations.find((s) => s.status === 'current')?.key ?? null;
  const mine = now === 'review' && c.report.review_verdicts.length > 0;
  const next = now === null ? { text: 'Done. Nothing more is needed on this line.', for_you: false, target: null, button: null } : mine ? { text: 'Review the report, then approve, return or refuse it.', for_you: true, target: 'leadership-report', button: 'Go to the review' } : { text: c.report.next_action, for_you: false, target: null, button: null };
  return { ...template, work_id: id, line: { stations, current_station: now, closed: false, next_step: next } };
}
const LABELS = { processing: 'Processing', action_needed: 'Action needed', waiting: 'Waiting', awaiting_reconciliation: 'Awaiting reconciliation', verified: 'Verified' };
const item = (id) => {
  const c = current(id);
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4101'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  return {
    ...template,
    id,
    case_id: caseOf(id),
    title: `${c.report.kind === 'monthly_executive' ? 'Monthly leadership report' : 'Tuesday leadership report'}`,
    line: 'pmo-leadership-report/v1',
    state: c.state,
    status_label: LABELS[c.state],
    reference: 'RPT-2026-11',
    output_url: c.output_url ?? null,
    tracking_url: c.stations ? `/api/v1/work/${id}/tracking` : null,
    agent: null,
    verified_at: c.state === 'verified' ? '2026-11-27T12:00:00Z' : null,
    updated_at: `${NOW.slice(0, 17)}${String(c.revision ?? 0).padStart(2, '0')}Z`,
    django_url: `/work/${id}/`,
    api_url: `/api/v1/work/${id}`,
    revision: c.revision,
    case_revision: c.caseRevision,
    actions: c.actions ?? [],
    available_control: [],
    current_activity: c.activity ?? null,
    tasks: [],
    next_step: c.report.next_action,
    panels: [{ key: 'leadership-report', url: `/api/v1/work/${id}/leadership-report`, contract_path: '/api/v1/work/{work_id}/leadership-report' }],
  };
};

const int = (v) => Number.isInteger(v) && v >= 1;
const invalid = (name, message) => [422, { code: 'invalid', message, fields: [{ name, message }] }];
const parse = (rawBytes) => {
  try {
    return JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return null;
  }
};
const sameKeys = (body, keys) => Object.keys(body).length === keys.length && keys.every((k) => k in body);

function write(id, route, scenario, csrfOk, rawBytes) {
  if (!csrfOk) return [403, CSRF_FAILED];
  const c = current(id);
  const body = parse(rawBytes);
  if (!body) return [400, BODIES[400]];
  if (route === '/actions') {
    if (!sameKeys(body, ['expected_revision', 'action']) || body.action !== 'reconcile' || !(c.actions ?? []).includes('reconcile')) return [409, { code: 'action_unavailable', message: 'That is not available for this item now.' }];
    if (body.expected_revision !== c.revision) return [409, BODIES[409]];
    live[id] = { ...c, revision: c.revision + 1 };
    return [202, { work_id: id, state: c.state, revision: c.revision + 1 }];
  }
  const kind = route === '/reviews' ? 'review' : 'correct';
  const keys = kind === 'review' ? ['kind', 'expected_revision', 'case_revision', 'version_id', 'verdict', 'note'] : ['expected_revision', 'case_revision', 'reason', 'selection', 'sections'];
  if (!sameKeys(body, keys)) return invalid(keys.find((k) => !(k in body)) ?? Object.keys(body).find((k) => !keys.includes(k)), 'This field is missing or not accepted.');
  if (scenario === 'wdrop0') return ['drop'];
  if (SCENARIO[scenario]) {
    if (scenario === 'w409') live[id] = { ...c, revision: c.revision + 2, caseRevision: c.caseRevision + 2 };
    return SCENARIO[scenario];
  }
  const r = c.report;
  const expected = c.readbackRevision ?? c.revision;
  if (!int(body.expected_revision) || !int(body.case_revision)) return invalid('expected_revision', 'This is required.');
  if (body.expected_revision !== expected || body.case_revision !== (c.readbackCase ?? c.caseRevision)) return [409, BODIES[409]];
  if (kind === 'review') {
    if (body.kind !== 'document' || body.version_id !== r.document_version_id) return invalid('version_id', 'Decide the exact current report.');
    if (!r.review_verdicts.includes(body.verdict)) return [403, BODIES[403]];
    if (body.verdict !== 'approve' && String(body.note).trim() === '') return invalid('note', 'A note is needed to return or refuse.');
    const state = body.verdict === 'approve' ? 'processing' : body.verdict === 'return' ? 'processing' : 'action_needed';
    const stations = c.stations && (body.verdict === 'approve' ? ['done', 'done', 'done', 'current'] : ['done', 'current', 'todo', 'todo']);
    live[id] = { ...c, state, revision: c.revision + 1, caseRevision: c.caseRevision + 1, ...(stations ? { stations } : {}), report: { ...r, review_verdicts: [], can_correct: false, next_action: body.verdict === 'approve' ? 'The report is being sent.' : 'The report was sent back.', ...(r.document ? { document: { ...r.document, decision: { verdict: body.verdict, by: 'Ojowa Odunayo', at: NOW } } } : {}) } };
    if (scenario === 'wdrop') return ['drop'];
    return [200, { work_id: id, state, revision: c.revision + 1, review_id: 9600 + c.revision }];
  }
  if (!r.can_correct) return [403, BODIES[403]];
  if (String(body.reason).trim() === '') return invalid('reason', 'Say why the report changed.');
  const keysNow = Object.keys(r.editable_sections);
  if (!sameKeys(body.sections ?? {}, keysNow)) return invalid('sections', 'Send every section.');
  if (body.selection?.scope && ('mode' in body.selection.scope || 'actor' in body.selection.scope || 'configuration' in body.selection.scope)) return invalid('selection.scope', 'Send only the domains.');
  live[id] = { ...c, revision: c.revision + 1, caseRevision: c.caseRevision + 1, ...(c.stations ? { stations: ['done', 'current', 'todo', 'todo'] } : {}), report: { ...r, editable_sections: body.sections, ...(c.stations ? { document: null, document_version_id: null, review_verdicts: [] } : {}) } };
  if (scenario === 'wdrop') return ['drop'];
  return [200, { work_id: id, state: c.state, revision: c.revision + 1 }];
}

// ---- the intake ----

const numberOf = (segment) => {
  const id = decodeURIComponent(segment ?? '');
  const old = /^P-(\d{4})$/.exec(id);
  if (old) return Number(old[1]);
  const uuid = /^00000000-0000-4000-8000-(\d{12})$/.exec(id);
  return uuid ? Number(uuid[1]) : null;
};
const DOMAINS = ['meetings', 'actions', 'milestones', 'issues', 'changes', 'escalations'];
const AWARE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})$/;
const TEMPLATES = { 1: [{ id: 3, name: 'Test template', version: 1 }], 2: [], 0: [{ id: 3, name: 'Test template', version: 1 }, { id: 4, name: 'Board pack', version: 2 }] };

function intakeRead(n, url) {
  const kind = url.searchParams.get('kind');
  if (!['internal_tuesday', 'monthly_executive'].includes(kind)) return [422, { code: 'invalid', message: 'Choose a report.', fields: [{ name: 'kind', message: 'Choose a listed report.' }] }];
  return [
    200,
    {
      revision: n % 2 ? 4 : 7,
      source_domain: null,
      sources: [],
      next_before: null,
      templates: TEMPLATES[n % 3],
      all_projects_available: n % 3 !== 2,
      automatic_project_scope: false,
      setup_actions: [],
      owner_evidence: [],
    },
  ];
}

const START_KEYS = ['action', 'case_revision', 'key', 'reference', 'background', 'selection', 'sections'];
const REQUIRED_START_KEYS = ['action', 'case_revision', 'key', 'selection', 'sections'];
const SELECTION_KEYS = ['template_id', 'start_at', 'end_at', 'kind', 'audience', 'scope'];
function startProblems(body) {
  const fields = [];
  const problem = (name, message) => fields.push({ name, message });
  for (const k of Object.keys(body)) if (!START_KEYS.includes(k)) problem(k, 'This field is not accepted.');
  for (const k of REQUIRED_START_KEYS) if (!(k in body)) problem(k, 'This field is required.');
  if (body.action !== 'start') problem('action', 'Choose a listed action.');
  if (!int(body.case_revision)) problem('case_revision', 'This must be a whole number.');
  if (!(typeof body.key === 'string' && /^[\x20-\x7e]{1,100}$/.test(body.key))) problem('key', 'Use 1 to 100 printable characters.');
  if ('reference' in body && !(typeof body.reference === 'string' && body.reference.trim().length >= 1 && body.reference.length <= 160)) problem('reference', 'Use 1 to 160 characters.');
  if ('background' in body && typeof body.background !== 'boolean') problem('background', 'Send true or false.');
  if (body.sections !== null) problem('sections', 'This must be null.');
  const s = body.selection;
  if (!s || typeof s !== 'object') problem('selection', 'This field is required.');
  else {
    for (const k of Object.keys(s)) if (!SELECTION_KEYS.includes(k)) problem(`selection.${k}`, 'This field is not accepted.');
    if (!(s.template_id === null || int(s.template_id))) problem('selection.template_id', 'Send a number or null.');
    if (!['internal_tuesday', 'monthly_executive'].includes(s.kind)) problem('selection.kind', 'Choose a listed report.');
    if (!['internal', 'management'].includes(s.audience)) problem('selection.audience', 'Choose a listed audience.');
    else if (s.kind === 'internal_tuesday' && s.audience !== 'internal') problem('selection.audience', 'The Tuesday report is internal.');
    for (const k of ['start_at', 'end_at']) if (!AWARE.test(s[k] ?? '') || Number.isNaN(Date.parse(s[k]))) problem(`selection.${k}`, 'Use a date and time with an offset.');
    if (fields.every((f) => !f.name.startsWith('selection.start') && !f.name.startsWith('selection.end')) && Date.parse(s.end_at) <= Date.parse(s.start_at)) problem('selection.end_at', 'The period must end after it starts.');
    const d = s.scope?.domains;
    if (!Array.isArray(d) || d.length === 0 || !d.every((x) => DOMAINS.includes(x))) problem('selection.scope', 'Choose at least one source.');
  }
  return fields;
}

function start(n, scenario, csrfOk, rawBytes) {
  if (scenario === 'csrf_failed' || !csrfOk) return [403, CSRF_FAILED];
  if (scenario === 'start_denied') return [403, BODIES[403]];
  if (scenario === 'start_missing') return [404, BODIES[404]];
  const body = parse(rawBytes);
  if (!body || typeof body !== 'object') return [400, BODIES[400]];
  if (scenario === 'start_429') return [429, BODIES[429]];
  if (scenario === 'start_503') return [503, BODIES[503]];
  const fields = startProblems(body);
  if (scenario === 'start_422') fields.push({ name: 'selection.start_at', message: 'This period is already covered.' });
  if (fields.length > 0) return [422, { code: 'invalid', message: 'Check the form and try again.', fields }];
  const done = sentKeys.get(body.key);
  if (done) return [201, done];
  if (scenario === 'start_uncertain' && !sentKeys.has(`${body.key}#tried`)) {
    sentKeys.set(`${body.key}#tried`, true);
    return [503, BODIES[503]];
  }
  if (scenario === 'start_stale' && !staleSpent) {
    staleSpent = true;
    return [409, BODIES[409]];
  }
  const answer = { work_id: 7101, state: 'processing', revision: 1, background: 'not_requested' };
  sentKeys.set(body.key, answer);
  if (scenario === 'start_drop' && !sentKeys.has(`${body.key}#tried`)) {
    sentKeys.set(`${body.key}#tried`, true);
    return ['drop'];
  }
  return [201, answer];
}

/** One leadership read or write. `scenario` is the cookie or header value. */
export function leadershipLive({ method, url, scenario, csrfOk, persona, rawBytes }) {
  const found = LEADERSHIP_PATH.exec(url.pathname);
  const status = Number(scenario);
  if (BODIES[status]) return [status, BODIES[status]];
  if (persona === 'none') return [404, BODIES[404]];
  if (found[3] !== undefined) {
    const n = numberOf(found[3]);
    if (n === null) return [404, BODIES[404]];
    return method === 'post' ? start(n, scenario, csrfOk, rawBytes) : method === 'get' ? intakeRead(n, url) : [405, { code: 'method_not_allowed', message: 'Not allowed.' }];
  }
  const id = Number(found[1]);
  if (!START[id]) return [404, BODIES[404]];
  const part = found[2] ?? '';
  if (method === 'post') return part === '/reviews' || part === '/leadership-report' || part === '/actions' ? write(id, part, scenario, csrfOk, rawBytes) : [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (part === '') return [200, item(id)];
  if (part === '/history') return [200, { items: [], as_of: NOW, next_before: null }];
  if (part === '/leadership-report') return [200, readbackOf(id)];
  if (part === '/tracking') return current(id).stations ? [200, tracking(id)] : [404, BODIES[404]];
  return [404, BODIES[404]];
}
