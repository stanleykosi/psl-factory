// F-105: management accounts (SCR-53) in the live shapes of contract 1.26.x: GET and POST /projects/{case}/accounting-intake,
// POST .../accounting-intake/{receipt}, GET .../accounting-mappings/{id}, GET /work/{id}, GET and POST /work/{id}/accounting, POST
// /work/{id}/accounting/corrected-extract, and the finance-accounts/v1 branch of POST /work. Integer ids 7401 to 7410 and 7499, cases
// 7450 to 7453 only; every other id falls through. Sample data; no business rules. The server turns a project's UUID into its P-nnnn
// form before routing, so the project routes are matched in both forms.
// Cases: 7450 the intake list (9001 held with two findings, 9002 units, 9003 accepted, 9004 legacy findings as text; case revision 7);
// 7451 every submit and unit confirmation answers 409; 7452 every submit answers 422 on period; 7453 no submissions.
// Work: 7401 processing (mapping 61), 7402 owner needed, 7403 setup needed, 7404 returned (head 77, decision 88), 7405 processing with
// recheck and reassess offered, 7410 the work a line start makes, 7499 not yours (404 everywhere).
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): a status number answers every route here with it; w403, w403csrf,
// w409, w413, w422, w429, w503, w500 answer only the writes; wdrop (the write ran, the answer is lost) and wdrop0 (nothing ran).
import { workLive } from './work-live.mjs';

export const ACCOUNTS_PATH = /^\/api\/v1\/(?:work\/(74\d\d)(\/accounting|\/accounting\/corrected-extract)?|projects\/(?:00000000-0000-4000-8000-00000000|P-)(74\d\d)\/(accounting-intake|accounting-intake\/files|accounting-intake\/(\d+)|accounting-mappings\/(\d+)))$/;

const NOW = '2026-11-29T09:00:00Z';
const caseOf = (id) => `00000000-0000-4000-8000-00000000${id}`;
const BODIES = {
  400: { code: 'bad_request', message: 'We could not read that request.' },
  401: { code: 'not_signed_in', message: 'Sign in to continue.' },
  403: { code: 'forbidden', message: 'Your role does not allow this.' },
  404: { code: 'not_found', message: 'This record is unavailable.' },
  409: { code: 'stale_version', message: 'Someone changed this since you opened it.' },
  422: { code: 'invalid', message: 'The request was not accepted.', fields: [{ name: 'period', message: 'Period must be YYYY-MM' }] },
  429: { code: 'rate_limited', message: 'Too many requests.' },
  503: { code: 'unavailable', message: 'A dependency is unavailable.' },
};
const CSRF_FAILED = { code: 'csrf_failed', message: 'Your session check failed. Reload and try again.' };
const SCENARIO = {
  w403: [403, { code: 'forbidden', message: 'Only the Finance Lead can do this.' }],
  w403csrf: [403, CSRF_FAILED],
  w409: [409, BODIES[409]],
  w422: [422, BODIES[422]],
  w413: [413, { code: 'too_large', message: 'That is too large.' }],
  w429: [429, BODIES[429]],
  w503: [503, BODIES[503]],
  w500: [500, { code: 'server_error', message: 'Something broke.' }],
};

const sub = (id, patch) => ({ id, case_revision: 7, status: 'accepted', findings: [], finding_details: [], batch_id: null, source_id: null, work_id: null, can_confirm_units: false, successor_id: null, ...patch });
const SUBMISSIONS = () => [
  sub(9001, {
    status: 'held',
    findings: ['Row period 2026-09 differs from declared 2026-10', 'Currency USD, declared NGN'],
    finding_details: [
      { code: 'period_mismatch', message: 'Row period 2026-09 differs from declared 2026-10', field: null, line: 88 },
      { code: 'currency_mismatch', message: 'Currency USD, declared NGN', field: 'currency', line: 212 },
    ],
  }),
  sub(9002, { status: 'held', can_confirm_units: true, findings: ['The amounts have no stated unit'], finding_details: [{ code: 'unit_missing', message: 'The amounts have no stated unit', field: null, line: null }] }),
  sub(9003, { status: 'accepted', source_id: 501 }),
  sub(9004, { status: 'held', findings: ['Control total did not match'] }),
];
const EXTRACTS = [
  { id: 301, version: 1, kind: 'trial_balance' },
  { id: 302, version: 2, kind: 'source_document' },
];

// the intake of each case, what the writes changed, and the keys already answered; reset with the mock
let intakes = {};
let answered = new Map();
let works = {};
let started = new Map();
let log = [];
export const resetAccountsLive = () => {
  intakes = {};
  answered = new Map();
  works = {};
  started = new Map();
  log = [];
};
export const accountsLog = () => log;
const nextId = (book) => Math.max(9004, ...book.submissions.map((x) => x.id)) + 1;
const intakeOf = (no) => (intakes[no] ??= { revision: 7, submissions: no === 7450 ? SUBMISSIONS() : [], recorded: [] });

const MAP_ROWS_1 = [
  { account: '4100 Service revenue', amount: '1250000.00', source_line: 12, source_evidence_id: 301, report_line: 'Revenue', unit: null, origin: 'source' },
  { account: '4105 Rent income', amount: null, source_line: 13, source_evidence_id: 301, report_line: null, unit: null, origin: 'source' },
  { account: '5200 Salaries', amount: '-800000.00', source_line: 14, source_evidence_id: 301, report_line: 'Staff costs', unit: null, origin: 'source' },
];
const MAP_ROWS_2 = [{ account: '6100 Office costs', amount: '45000.00', source_line: 15, source_evidence_id: 301, report_line: 'Admin', unit: null, origin: 'source' }];
const mapping = (after) => ({
  id: 61,
  source_id: 501,
  entity: 'PSL Ltd',
  period: '2026-10',
  currency: 'NGN',
  unit: 'major_currency',
  status: 'current',
  findings: [],
  finding_details: [],
  rows: after === null ? MAP_ROWS_1 : MAP_ROWS_2,
  has_more_rows: after === null,
  ledger_posted: false,
});

const WORKS = {
  7401: { state: 'processing', label: 'Processing', mapping_id: 61, finding: 'Investigating October’s accounts', next_action: 'Chidi is reading the mapped rows.' },
  7402: { state: 'owner_needed', label: 'Owner needed', finding: 'No one holds Finance review rights for this entity.', next_action: 'Give a person Finance review rights.' },
  7403: { state: 'setup_needed', label: 'Setup needed', finding: 'The calculation can’t run until its settings are set.', next_action: 'Set the missing Finance rules.', setup_missing: ['Statement contract', 'BU metrics for allocation'] },
  7404: {
    state: 'action_needed',
    label: 'Action needed',
    finding: 'The source was returned.',
    next_action: 'Upload a corrected extract.',
    correction: { work: 7404, head: 77, decision: 88, source: 501, batch: 12, status_reason: 'Account 4105 includes October rent twice', entity: 'PSL Ltd', period: '2026-10', currency: 'NGN', accounting_basis: 'IFRS' },
  },
  7405: { state: 'processing', label: 'Processing', finding: 'Reviewers can be rechecked.', next_action: 'Recheck reviewers or reassess.', can_recheck_reviewers: true, can_reassess: true, source_id: 501, predecessor_id: 7401 },
  7410: { state: 'processing', label: 'Processing', finding: 'The accounts have just started.', next_action: 'Chidi is reading the source.', source_id: 501 },
};
const current = (id) => ({ revision: 3, ...WORKS[id], ...works[id] });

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
    reference: 'MA-0007',
    output_url: null,
    tracking_url: null,
    agent: null,
    verified_at: null,
    updated_at: `${NOW.slice(0, 17)}${String(c.revision).padStart(2, '0')}Z`,
    django_url: `/work/${id}/`,
    api_url: `/api/v1/work/${id}`,
    revision: c.revision,
    case_revision: 7,
    actions: [],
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
    next_action: c.next_action,
    finding: c.finding,
    source_id: c.source_id ?? null,
    mapping_id: c.mapping_id ?? null,
    allocation_id: null,
    formula_id: null,
    report_version_id: null,
    publication: null,
    tasks: [],
    calculated_at: null,
    review_stations: [],
    delivery_jobs: [],
    can_reassess: c.can_reassess ?? false,
    can_recheck_reviewers: c.can_recheck_reviewers ?? false,
    can_reconcile: false,
    sources: c.source_id ? [c.source_id] : [],
    setup_missing: c.setup_missing ?? [],
    correction: c.correction ?? null,
    predecessor_id: c.predecessor_id ?? null,
    successor_id: null,
    review_evidence: [],
  };
};

const int = (v) => Number.isInteger(v) && v >= 1;
const text = (v, max) => typeof v === 'string' && v.trim() !== '' && v.length <= max;
const refused = (field) => [400, { code: 'bad_request', message: 'We could not read that request.', fields: [{ name: field, message: 'This field is missing or not accepted.' }] }];
const exact = (b, keys) => {
  const have = Object.keys(b);
  return have.length === keys.length && keys.every((k) => k in b) ? null : (have.find((k) => !keys.includes(k)) ?? keys.find((k) => !(k in b)));
};
const COMPLETE = ['complete', 'partial', 'unknown'];

function parse(rawBytes) {
  try {
    return JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return null;
  }
}

/** A problem with a submit body (a field name), or null: the contract's exact keys and types. */
function submitProblem(b) {
  const bad = exact(b, ['case_revision', 'idempotency_key', 'reference', 'evidence_id', 'context']);
  if (bad) return bad;
  if (!int(b.case_revision)) return 'case_revision';
  if (!text(b.idempotency_key, 100)) return 'idempotency_key';
  if (!text(b.reference, 160)) return 'reference';
  if (!int(b.evidence_id)) return 'evidence_id';
  const c = b.context;
  if (typeof c !== 'object' || c === null) return 'context';
  const inner = exact(c, ['entity', 'period', 'currency', 'accounting_basis', 'extracted_at', 'completeness', 'control_total', 'source_evidence_id']);
  if (inner) return inner;
  if (!text(c.entity, 200)) return 'entity';
  if (!/^\d{4}-\d{2}$/.test(c.period)) return 'period';
  if (!/^[A-Z]{3}$/.test(c.currency)) return 'currency';
  if (!text(c.accounting_basis, 200)) return 'accounting_basis';
  if (typeof c.extracted_at !== 'string' || Number.isNaN(Date.parse(c.extracted_at))) return 'extracted_at';
  if (!COMPLETE.includes(c.completeness)) return 'completeness';
  if (!(c.control_total === null || (typeof c.control_total === 'string' && c.control_total.trim() !== ''))) return 'control_total';
  return int(c.source_evidence_id) ? null : 'source_evidence_id';
}

function writeScenario(scenario, csrfOk) {
  if (!csrfOk) return [403, CSRF_FAILED];
  return SCENARIO[scenario] ?? null;
}

// API 1.27: POST .../accounting-intake/files turns an uploaded CSV into the evidence a submission cites (the same file gives the same evidence)
function fileWrite(no, scenario, csrfOk, rawBytes) {
  const early = writeScenario(scenario, csrfOk);
  if (early) return early;
  const body = parse(rawBytes);
  if (body === null || typeof body !== 'object') return [400, BODIES[400]];
  if (exact(body, ['case_revision', 'upload_id'])) return refused(exact(body, ['case_revision', 'upload_id']));
  if (!int(body.case_revision) || !int(body.upload_id)) return refused('upload_id');
  if (no === 7451) return [409, BODIES[409]];
  const book = intakeOf(no);
  log.push({ route: 'file', case: no, body });
  if (scenario === 'wdrop0') return ['drop'];
  const evidence = 600 + body.upload_id;
  if (!book.recorded.some((e) => e.id === evidence)) {
    if (body.case_revision !== book.revision) return [409, BODIES[409]];
    book.recorded.push({ id: evidence, version: 1, kind: 'financial_input' });
    book.revision += 1;
  }
  if (scenario === 'wdrop') return ['drop'];
  return [201, { evidence_id: evidence, case_revision: book.revision }];
}

function intakeWrite(no, receipt, scenario, csrfOk, rawBytes) {
  const early = writeScenario(scenario, csrfOk);
  if (early) return early;
  const body = parse(rawBytes);
  if (body === null || typeof body !== 'object') return [400, BODIES[400]];
  if (no === 7451) return [409, BODIES[409]];
  const book = intakeOf(no);
  if (receipt === undefined) {
    const bad = submitProblem(body);
    if (bad) return refused(bad);
    log.push({ route: 'submit', case: no, body });
    if (no === 7452) return [422, BODIES[422]];
    const seen = answered.get(`${no}:${body.idempotency_key}`);
    if (seen) return [201, book.submissions.find((s) => s.id === seen)];
    if (body.case_revision !== book.revision) return [409, BODIES[409]];
    if (scenario === 'wdrop0') return ['drop'];
    const made = sub(nextId(book), { case_revision: book.revision + 1, source_id: 502 + book.submissions.length });
    book.submissions.push(made);
    book.revision += 1;
    answered.set(`${no}:${body.idempotency_key}`, made.id);
    if (scenario === 'wdrop') return ['drop'];
    return [201, made];
  }
  const target = book.submissions.find((s) => s.id === Number(receipt));
  if (!target) return [404, BODIES[404]];
  if (body.action !== 'confirm_units') return refused('action');
  const bad = exact(body, ['action', 'case_revision', 'unit', 'evidence_id', 'note']);
  if (bad) return refused(bad);
  if (!int(body.case_revision)) return refused('case_revision');
  if (!['major_currency', 'thousands_currency', 'millions_currency'].includes(body.unit)) return refused('unit');
  if (!int(body.evidence_id)) return refused('evidence_id');
  if (!text(body.note, 4000)) return refused('note');
  log.push({ route: 'confirm_units', case: no, receipt: target.id, body });
  if (body.case_revision !== book.revision || target.successor_id !== null || !target.can_confirm_units) return [409, BODIES[409]];
  if (scenario === 'wdrop0') return ['drop'];
  const made = sub(nextId(book), { case_revision: book.revision + 1, source_id: 502 + book.submissions.length });
  book.submissions.push(made);
  book.revision += 1;
  target.successor_id = made.id;
  target.can_confirm_units = false;
  if (scenario === 'wdrop') return ['drop'];
  return [200, made];
}

/** The finance-accounts/v1 branch of POST /work for this mock's cases (7450 to 7453); the server hands every other line and case to start-live.mjs (F-141). */
export const isAccountsStart = (raw) => {
  try {
    const b = JSON.parse(raw || '{}');
    return b.line === 'finance-accounts/v1' && /745\d$/.test(String(b.case_id));
  } catch {
    return false;
  }
};
export function accountsStart({ raw, scenario, csrfOk, persona }) {
  const early = writeScenario(scenario, csrfOk);
  if (early) return early;
  if (persona === 'none') return [404, BODIES[404]];
  const b = parse(Buffer.from(raw));
  if (b === null) return [400, BODIES[400]];
  const bad = exact(b, ['line', 'case_id', 'case_revision', 'idempotency_key', 'intake', 'reference']);
  if (bad) return refused(bad);
  if (!int(b.case_revision) || !text(b.reference, 160) || !text(b.idempotency_key, 100)) return refused('reference');
  if (exact(b.intake ?? {}, ['source_id', 'adjustment_ids']) || !int(b.intake.source_id) || !Array.isArray(b.intake.adjustment_ids) || b.intake.adjustment_ids.length > 0) return refused('intake');
  log.push({ route: 'start', body: b });
  const no = Number(/(\d{4})$/.exec(b.case_id)?.[1]);
  const book = intakeOf(no);
  const seen = started.get(b.idempotency_key);
  if (seen) return [200, { work_id: seen, state: 'processing', revision: 1, background: false }];
  if (b.case_revision !== book.revision) return [409, BODIES[409]];
  if (scenario === 'wdrop0') return ['drop'];
  const target = book.submissions.find((s) => s.source_id === b.intake.source_id);
  if (!target) return [404, BODIES[404]];
  target.work_id = 7410;
  started.set(b.idempotency_key, 7410);
  if (scenario === 'wdrop') return ['drop'];
  return [200, { work_id: 7410, state: 'processing', revision: 1, background: false }];
}

function workWrite(id, kind, scenario, csrfOk, rawBytes, contentType, parseMultipart) {
  const early = writeScenario(scenario, csrfOk);
  if (early) return early;
  const c = current(id);
  if (kind === 'corrected') {
    const form = parseMultipart(rawBytes, contentType);
    if (!form) return [400, BODIES[400]];
    const f = form.fields;
    for (const k of ['case_revision', 'head_id', 'decision_id', 'source_evidence_id', 'idempotency_key', 'reference', 'extracted_at', 'completeness']) if (!(k in f)) return refused(k);
    if (!form.files.file) return refused('file');
    if (!c.correction || Number(f.head_id) !== c.correction.head || Number(f.decision_id) !== c.correction.decision) return [409, BODIES[409]];
    if (!COMPLETE.includes(f.completeness)) return refused('completeness');
    log.push({ route: 'corrected', work: id, fields: f, file: form.files.file.filename, contentType });
    if (scenario === 'wdrop0') return ['drop'];
    const book = intakeOf(id);
    const made = sub(nextId(book), { case_revision: 8, source_id: 520 });
    book.submissions.push(made);
    works[id] = { ...c, state: 'processing', label: 'Processing', correction: null, revision: c.revision + 1, finding: 'The corrected extract is being read.' };
    if (scenario === 'wdrop') return ['drop'];
    return [201, made];
  }
  const body = parse(rawBytes);
  if (body === null) return [400, BODIES[400]];
  if (body.expected_revision !== c.revision) return [409, BODIES[409]];
  if (body.action === 'recheck_reviewers') {
    if (exact(body, ['action', 'expected_revision']) || !c.can_recheck_reviewers) return refused('action');
  } else if (body.action === 'reassess') {
    if (exact(body, ['action', 'expected_revision', 'case_revision', 'source_id', 'adjustment_ids', 'reason']) || !c.can_reassess) return refused('action');
    if (!text(body.reason, 2000)) return [422, { code: 'invalid', message: 'A reason is needed.', fields: [{ name: 'reason', message: 'A reason is needed.' }] }];
  } else return refused('action');
  log.push({ route: body.action, work: id, body });
  if (scenario === 'wdrop0') return ['drop'];
  works[id] = { ...c, revision: c.revision + 1 };
  if (scenario === 'wdrop') return ['drop'];
  return [200, { work_id: id, state: works[id].state, revision: works[id].revision }];
}

/** One accounts read or write. `scenario` is the cookie or header value. */
export function accountsLive({ method, url, scenario, csrfOk, persona, rawBytes, contentType, parseMultipart }) {
  const found = ACCOUNTS_PATH.exec(url.pathname);
  const status = Number(scenario);
  if (BODIES[status]) return [status, BODIES[status]];
  if (persona === 'none') return [404, BODIES[404]];
  if (found[1] !== undefined) {
    const id = Number(found[1]);
    if (id === 7499 || !WORKS[id]) return [404, BODIES[404]];
    if (method === 'post') return found[2] ? workWrite(id, found[2] === '/accounting' ? 'command' : 'corrected', scenario, csrfOk, rawBytes, contentType, parseMultipart) : [405, { code: 'method_not_allowed', message: 'Read only.' }];
    if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
    return [200, found[2] ? accounting(id) : item(id)];
  }
  const no = Number(found[3]);
  if (found[6] !== undefined) {
    if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
    if (Number(found[6]) !== 61) return [404, BODIES[404]];
    const after = url.searchParams.get('after_row');
    return [200, mapping(after === null ? null : Number(after))];
  }
  if (method === 'post') return found[4] === 'accounting-intake/files' ? fileWrite(no, scenario, csrfOk, rawBytes) : intakeWrite(no, found[5], scenario, csrfOk, rawBytes);
  if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  const book = intakeOf(no);
  return [200, { case_revision: book.revision, sources: no === 7450 ? [{ id: 501, version: 1, kind: 'trial_balance' }] : [], extracts: [...EXTRACTS, ...book.recorded], submissions: book.submissions }];
}
