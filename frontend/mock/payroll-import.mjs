// F-108: restricted payroll inputs on the live shapes of contract 1.24: requests, inputs, template, start choices, working rows,
// reports, questions and name checks (project 9201, 9202, 9203), and GET /work/{id}/payroll-operations for work 9201 and 9202. Ids 9200 to 9299 only;
// every other id falls through. Sample data, fictional names, no business rules.
// Who may read what (cookie psl_mock_persona): hr and hr_lead are admitted payroll operators; finance_lead reads the report and the questions
// only (403 on everything private); every other persona answers 403 on payroll; "none" cannot see the project (404 on everything).
// 9201 the full set; 9202 the match run's counts answer 200 while its rows answer 403; 9203 name checks not configured; 9204 a workspace the
// person cannot see (404 on everything).
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): a status number answers every route here with it; w403, w403csrf, w409,
// w422, w429, w503, w500 answer only the writes; wdrop (the write ran, the answer is lost) and wdrop0 (nothing ran).
import { parseMultipart } from './received-bids.mjs';

export const PAYROLL_IMPORT_PATH = /^\/api\/v1\/(?:projects\/(?:00000000-0000-4000-8000-0000000092|P-92)(\d\d)\/(?:payroll\/.+|hr-disclosures\/.+)|work\/92(\d\d)\/payroll-operations)$/;
export const isPayrollImportStart = (raw) => {
  try {
    const b = JSON.parse(raw || '{}');
    return b.line === 'finance-payroll/v1' && /^00000000-0000-4000-8000-0000000092\d\d$/.test(String(b.case_id));
  } catch {
    return false;
  }
};

const NOW = '2026-11-28T09:00:00Z';
const BODIES = {
  400: { code: 'bad_request', message: 'We could not read that request.' },
  401: { code: 'not_signed_in', message: 'Sign in to continue.' },
  403: { code: 'forbidden', message: 'Your role does not allow this.' },
  404: { code: 'not_found', message: 'This record is unavailable.' },
  409: { code: 'stale_version', message: 'Someone changed this since you opened it.' },
  413: { code: 'too_large', message: 'That is too large.' },
  415: { code: 'unsupported', message: 'That file type is not accepted.' },
  429: { code: 'rate_limited', message: 'Too many requests.' },
  503: { code: 'unavailable', message: 'A dependency is unavailable.' },
};
const CSRF_FAILED = { code: 'csrf_failed', message: 'Your session check failed. Reload and try again.' };
const SCENARIO = {
  w403: [403, { code: 'forbidden', message: 'Only the payroll operator can do this.' }],
  w403csrf: [403, CSRF_FAILED],
  w409: [409, BODIES[409]],
  w422: [422, { code: 'invalid', message: 'The request was not accepted.', fields: [{ name: 'reference', message: 'That reference is not accepted.' }] }],
  w429: [429, BODIES[429]],
  w503: [503, BODIES[503]],
  w500: [500, { code: 'server_error', message: 'Something broke.' }],
};

const PROVIDERS = ['Payroll provider', 'HR system'];
const OPERATORS = ['hr', 'hr_lead'];
const READERS = [...OPERATORS, 'finance_lead'];
const request = (id, reference) => ({ id, reference, version: 1, period: '2026-10', currency: 'NGN', providers: PROVIDERS });
const input = (id, provider, version, accepted, status, codes, replaces = null, findings = []) => ({ id, provider, version, accepted, status, codes, created_at: NOW, replaces_input_id: replaces, findings });
const OPTIONS = PROVIDERS.map((provider) => ({ provider, formats: provider === 'HR system' ? ['csv', 'xlsx'] : ['csv', 'json'], templates: [{ format: 'csv', sheet: 'Inputs', download_url: '/x' }] }));
const ROWS = [
  { position: 1, employee: 'Ada Example', component: 'Basic', amount: '1200000.00', bu: 'Delivery', codes: [], findings: [], ready: true, row_ref: 'r-1', data_row: 2, quarantined: false, has_source_amount: true, source_amount: '1200000.00', source_currency: 'NGN', sources: [{ input_id: 11, row_ref: 'r-1', provider: 'Payroll provider', data_row: 2 }] },
  { position: 2, employee: 'Bola Sample', component: 'Basic', amount: null, bu: 'Design', codes: ['amount_missing'], findings: ['The amount is missing.'], ready: false, row_ref: 'r-2', data_row: 3, quarantined: false, has_source_amount: false, source_amount: null, source_currency: null, sources: [{ input_id: 12, row_ref: 'r-2', provider: 'HR system', data_row: 3 }] },
  { position: 3, employee: 'Chidi Test', component: 'Allowance', amount: null, bu: null, codes: ['row_quarantined'], findings: ['The row was held back.'], ready: false, row_ref: null, data_row: 4, quarantined: true, has_source_amount: true, source_amount: '300000.00', source_currency: 'NGN', sources: [{ input_id: 12, row_ref: 'r-3', provider: 'HR system', data_row: 4 }] },
];
const REPORTS = {
  501: { id: 501, version: 1, period: '2026-10', entity: 'PSL', currency: 'NGN', by_business_unit: { Delivery: '31200000.00', Design: '12900000.00' }, eligible_total: '44100000.00', receipt_id: null, can_acknowledge: true, revision: 3 },
  502: { id: 502, version: 1, period: '2026-10', entity: 'PSL', currency: 'NGN', by_business_unit: { Delivery: '31200000.00' }, eligible_total: '31200000.00', receipt_id: 7, can_acknowledge: false, revision: 3 },
};
const NEEDS = [{ id: 12, version: 1, kind: 'payroll_need' }, { id: 13, version: 2, kind: 'payroll_need' }];
const TOPICS = [{ value: 'report_coverage', label: 'Is the coverage complete?' }];
const REPLIES = [{ value: 'staff_basis_confirmed', label: 'The staff basis is confirmed' }];
const OPS = {
  9201: { expected_revision: 8, case_revision: 41, request_id: 1, selected: { input_ids: [11, 12], hr_snapshot_id: 303 }, stage: 'match', finding: 'The match is held.', publication_id: 501, working: [{ id: 401, kind: 'combine', status: 'complete', codes: [], counts: { total: 140, held: 2, conflict: 0, matched: null, unmatched: null } }, { id: 402, kind: 'match', status: 'held', codes: [], counts: { total: 139, held: 2, conflict: 1, matched: 136, unmatched: 2 } }], hr_receipt: null },
  9202: { expected_revision: 8, case_revision: 41, request_id: 1, selected: { input_ids: [11, 12], hr_snapshot_id: null }, stage: 'match', finding: 'The match is held.', publication_id: null, working: [{ id: 402, kind: 'match', status: 'held', codes: [], counts: { total: 139, held: 2, conflict: 1, matched: 136, unmatched: 2 } }], hr_receipt: null },
};

let state;
export const resetPayrollImport = () => {
  state = {
    revision: 3,
    requests: [request(1, 'PAY-0010')],
    inputs: [input(11, 'Payroll provider', 1, true, 'complete', []), input(12, 'HR system', 1, true, 'held', ['row_held'])],
    reports: structuredClone(REPORTS),
    questions: [
      { id: 21, head: 1, question: 'Is the coverage complete?', period: '2026-10', publication: 501, state: 'recorded', can_cancel: true, can_send: true, can_answer: false, can_receive: false, reply: null, owner_name: null },
      { id: 22, head: 2, question: 'Which basis was used?', period: '2026-10', publication: 501, state: 'answered', can_cancel: false, can_send: false, can_answer: false, can_receive: true, reply: 'The staff basis is confirmed', owner_name: null },
    ],
    nextId: 30,
    comparisons: {},
  };
};
resetPayrollImport();

const int = (v) => Number.isInteger(v) && v >= 1;
const bad = (field) => [400, { code: 'bad_request', message: 'We could not read that request.', fields: [{ name: field, message: 'This field is missing or not accepted.' }] }];
const body = (rawBytes) => {
  try {
    return JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return null;
  }
};
const exact = (b, keys) => b && Object.keys(b).length === keys.length && keys.every((k) => k in b);

/** The persona's access to a private (operator) route, or a reply. */
function gate(persona, caseNo, need) {
  if (persona === 'none') return [404, BODIES[404]];
  if (need === 'private' && !OPERATORS.includes(persona)) return [403, BODIES[403]];
  if (need === 'report' && !READERS.includes(persona)) return [403, BODIES[403]];
  return null;
}

function templateFile(provider, format) {
  return ['file', `${provider.toLowerCase().replace(/\s+/g, '-')}-template.${format}`];
}

function upload(rawBytes, contentType, scenario) {
  const form = parseMultipart(rawBytes, contentType);
  if (!form) return [415, BODIES[415]];
  const f = form.fields;
  const file = form.files.file;
  if (!file || !PROVIDERS.includes(f.provider) || !f.operation_key) return bad('file');
  if (Number(f.revision) !== state.revision) return [409, BODIES[409]];
  if (scenario === 'wdrop0') return ['drop'];
  const refused = /bad/i.test(file.filename);
  const taken = state.inputs.filter((i) => i.provider === f.provider).length;
  const made = refused
    ? input(state.nextId++, f.provider, taken + 1, false, 'held', ['sheet_missing'], f.replaces_input_id ? Number(f.replaces_input_id) : null, [{ code: 'sheet_missing', message: 'The sheet Inputs was not found in the file.' }])
    : input(state.nextId++, f.provider, taken + 1, true, 'complete', [], f.replaces_input_id ? Number(f.replaces_input_id) : null);
  if (!refused) state.inputs = [...state.inputs, made];
  state.revision += 1;
  if (scenario === 'wdrop') return ['drop'];
  return [201, { revision: state.revision, input: made }];
}

function write(path, caseNo, scenario, csrfOk, rawBytes, contentType) {
  if (!csrfOk) return [403, CSRF_FAILED];
  if (SCENARIO[scenario]) return SCENARIO[scenario];
  let m;
  if (path === 'payroll/requests') {
    const b = body(rawBytes);
    if (!exact(b, ['revision', 'reference', 'metadata', 'evidence_id']) || !int(b.evidence_id) || (caseNo !== 2 && !NEEDS.some((n) => n.id === b.evidence_id)) || !exact(b.metadata, ['entity', 'period', 'currency', 'providers', 'purpose']) || b.metadata.providers.length !== 2) return bad('metadata');
    if (scenario === 'wdrop0') return ['drop'];
    if (b.revision !== state.revision) return [409, BODIES[409]];
    if (state.requests.some((r) => r.reference === b.reference)) return [422, { code: 'invalid', message: 'That reference is in use.', fields: [{ name: 'reference', message: 'That reference is in use.' }] }];
    const made = { id: state.nextId++, reference: b.reference, version: 1, period: b.metadata.period, currency: b.metadata.currency, providers: b.metadata.providers };
    state.requests = [...state.requests, made];
    state.revision += 1;
    if (scenario === 'wdrop') return ['drop'];
    return [201, { revision: state.revision, request: made }];
  }
  if ((m = /^payroll\/requests\/(\d+)\/inputs$/.exec(path))) return upload(rawBytes, contentType, scenario);
  if (path === 'payroll/name-attestations') {
    const b = body(rawBytes);
    if (!exact(b, ['revision', 'side', 'record_id', 'row_key', 'name', 'source_reference'])) return bad('name');
    if (b.revision !== state.revision) return [409, BODIES[409]];
    state.revision += 1;
    return [201, { attestation_id: state.nextId++, revision: state.revision }];
  }
  if (path === 'payroll/name-checks') {
    const b = body(rawBytes);
    if (!exact(b, ['revision', 'run_id', 'input_id', 'row_key'])) return bad('row_key');
    if (b.revision !== state.revision) return [409, BODIES[409]];
    const id = state.nextId++;
    state.comparisons[id] = b.row_key === 'r-2' ? 'different' : 'same';
    state.revision += 1;
    return [201, { id, result: state.comparisons[id] }];
  }
  if ((m = /^payroll\/name-checks\/(\d+)$/.exec(path))) {
    const b = body(rawBytes);
    if (!exact(b, ['revision'])) return bad('revision');
    if (b.revision !== state.revision) return [409, BODIES[409]];
    state.revision += 1;
    return [200, { followup_id: state.nextId++, request_id: 1, revision: state.revision }];
  }
  if ((m = /^payroll\/reports\/(\d+)$/.exec(path))) {
    const b = body(rawBytes);
    const report = state.reports[m[1]];
    if (!exact(b, ['revision']) || !report) return report ? bad('revision') : [404, BODIES[404]];
    if (b.revision !== state.revision) return [409, BODIES[409]];
    if (scenario === 'wdrop0') return ['drop'];
    state.reports[m[1]] = { ...report, receipt_id: 8, can_acknowledge: false };
    state.revision += 1;
    if (scenario === 'wdrop') return ['drop'];
    return [200, { receipt_id: 8, revision: state.revision }];
  }
  if (path === 'payroll/questions') {
    const b = body(rawBytes);
    if (!exact(b, ['revision', 'report_id', 'topic', 'operation_key']) || !TOPICS.some((t) => t.value === b.topic)) return bad('topic');
    if (b.revision !== state.revision) return [409, BODIES[409]];
    const id = state.nextId++;
    state.questions = [...state.questions, { id, head: id, question: TOPICS[0].label, period: '2026-10', publication: b.report_id, state: 'recorded', can_cancel: true, can_send: true, can_answer: false, can_receive: false, reply: null, owner_name: null }];
    state.revision += 1;
    return [201, { question_id: id, revision: state.revision }];
  }
  if ((m = /^payroll\/questions\/(\d+)$/.exec(path))) {
    const b = body(rawBytes);
    const q = state.questions.find((x) => x.id === Number(m[1]));
    if (!q || !b || !['dispatched', 'received', 'cancelled', 'answered'].includes(b.action)) return q ? bad('action') : [404, BODIES[404]];
    if (b.revision !== state.revision) return [409, BODIES[409]];
    const next = { dispatched: { state: 'dispatched', can_send: false, can_cancel: true, can_answer: true }, received: { state: 'received', can_receive: false }, cancelled: { state: 'cancelled', can_cancel: false, can_send: false }, answered: { state: 'answered', reply: 'The staff basis is confirmed', can_answer: false, can_receive: true } }[b.action];
    Object.assign(q, next);
    state.revision += 1;
    return [200, { revision: state.revision, head: q.head, state: q.state }];
  }
  return [404, BODIES[404]];
}

function read(path, caseNo, url, persona) {
  let m;
  // API 1.27: `needs` lists the recorded payroll needs a request may cite; project 9202 leaves it absent (the typed number stays)
  if (path === 'payroll/requests') return [200, { revision: state.revision, items: state.requests, next_page: null, ...(caseNo === 2 ? {} : { needs: NEEDS }) }];
  if ((m = /^payroll\/requests\/(\d+)\/inputs$/.exec(path))) {
    const r = state.requests.find((x) => x.id === Number(m[1]));
    if (!r) return [404, BODIES[404]];
    return [200, { revision: state.revision, request: r, provider_options: OPTIONS, inputs: r.id === 1 ? state.inputs : [], next_page: null }];
  }
  if ((m = /^payroll\/requests\/(\d+)\/template$/.exec(path))) {
    const provider = url.searchParams.get('provider') ?? '';
    const format = url.searchParams.get('format') ?? '';
    const option = OPTIONS.find((o) => o.provider === provider);
    return option && option.formats.includes(format) ? templateFile(provider, format) : [422, { code: 'invalid', message: 'No template for that.' }];
  }
  if ((m = /^payroll\/requests\/(\d+)\/start-choices$/.exec(path))) {
    const r = state.requests.find((x) => x.id === Number(m[1]));
    if (!r) return [404, BODIES[404]];
    return [200, { case_revision: 41, request: r, inputs: state.inputs.filter((i) => i.accepted).map((i) => ({ id: i.id, provider: i.provider, version: i.version })), hr_snapshots: [{ id: 303, captured_at: NOW, period: '2026-10' }] }];
  }
  if ((m = /^payroll\/(input|run)\/(\d+)\/working-rows$/.exec(path))) {
    if (caseNo === 2 && m[1] === 'run') return [403, BODIES[403]];
    const status = url.searchParams.get('status') ?? 'all';
    const id = Number(m[2]);
    const scoped = m[1] === 'input' ? ROWS.filter((r) => r.sources.some((s) => s.input_id === id)) : ROWS;
    const rows = status === 'held' ? scoped.filter((r) => !r.ready) : status === 'ready' ? scoped.filter((r) => r.ready) : scoped;
    return [200, { record_id: id, request_id: 1, currency: 'NGN', period: '2026-10', status, rows, total: scoped.length, ready: scoped.filter((r) => r.ready).length, held: scoped.filter((r) => !r.ready).length, next_page: null }];
  }
  if ((m = /^payroll\/reports\/(\d+)$/.exec(path))) return state.reports[m[1]] ? [200, state.reports[m[1]]] : [404, BODIES[404]];
  if (path === 'payroll/questions') {
    return [200, { revision: state.revision, can_ask: persona === 'finance_lead', items: state.questions, deferred_questions: [], report_check_deferred: false, next_page: null, topics: TOPICS, reply_options: REPLIES }];
  }
  if (path === 'payroll/name-checks') return [200, { revision: state.revision, configured: caseNo !== 3, can_compare: true, can_route_difference: true, attestation_sides: ['payroll', 'hr'] }];
  return [404, BODIES[404]];
}

/** One payroll read or write. `scenario` is the cookie or header value. */
export function payrollImportLive({ method, url, scenario, csrfOk, persona, rawBytes, contentType }) {
  const status = Number(scenario);
  if (BODIES[status]) return [status, BODIES[status]];
  const found = PAYROLL_IMPORT_PATH.exec(url.pathname);
  if (!found) {
    // POST /work for a payroll run
    if (!csrfOk) return [403, CSRF_FAILED];
    const b = body(rawBytes);
    if (SCENARIO[scenario]) return SCENARIO[scenario];
    if (!b || !exact(b, ['line', 'case_id', 'case_revision', 'idempotency_key', 'intake', 'reference']) || !exact(b.intake, ['request_id', 'inputs']) || !exact(b.intake.inputs, ['input_ids', 'hr_snapshot_id'])) return bad('intake');
    if (b.case_revision !== 41) return [409, BODIES[409]];
    return [200, { work_id: 9201, state: 'action_needed', revision: 1, background: false }];
  }
  const caseNo = Number(found[1] ?? 1);
  const work = found[2] !== undefined;
  const path = work ? 'ops' : url.pathname.replace(/^.*?\/(payroll\/.*|hr-disclosures\/.*)$/, '$1');
  const isReport = /^payroll\/(reports|questions)/.test(path);
  if (caseNo === 4 && !work) return [404, BODIES[404]];
  const denied = gate(persona, caseNo, work ? 'private' : isReport ? 'report' : 'private');
  if (denied) return denied;
  if (work) {
    const ops = OPS[9200 + Number(found[2])];
    return method === 'get' && ops ? [200, ops] : [404, BODIES[404]];
  }
  if (method === 'get') return read(path, caseNo, url, persona);
  if (method !== 'post') return [405, { code: 'method_not_allowed', message: 'Not allowed.' }];
  return write(path, caseNo, scenario, csrfOk, rawBytes, contentType);
}
