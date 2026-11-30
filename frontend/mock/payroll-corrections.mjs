// F-109: payroll corrections (SCR-37) in the live shapes of contract 1.24: GET and POST /projects/{case}/hr-disclosures, GET
// hr-disclosures/{contract}, GET hr-disclosures/snapshots/{id}/rows, GET /projects/{case}/department-handoffs, GET
// /work/{id}/department-handoff and POST .../finance-acknowledgement. Case 00000000-0000-4000-8000-000000009300 (P-9300), work id 9301.
// Persona hr_lead is the admitted HR Lead; finance_lead (the default) is the named Finance reader; every other persona answers 403.
// Sample data, fictional values, no business rules.
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): a status number answers every route here with it; empty (no waiting
// correction), noaction (no decide_correction in actions), noproofs, stale (the first decide answers 409), reread_fails (reads after a
// decide answer 500), w403csrf, wdrop (the write ran, the answer is lost), wdrop0 (nothing ran), receipt_null (the acknowledgement
// answers 200 but the handoff keeps no receipt), rows403, unknown (completeness unknown).
export const PAYROLL_CORRECTIONS_PATH = /^\/api\/v1\/(?:projects\/P-9300\/(hr-disclosures(?:\/(?:\d+|snapshots\/\d+\/rows))?|department-handoffs)|work\/9301\/(department-handoff(?:\/finance-acknowledgement)?))$/;

const BODIES = {
  400: { code: 'bad_request', message: 'We could not read that request.' },
  401: { code: 'not_signed_in', message: 'Sign in to continue.' },
  403: { code: 'forbidden', message: 'Your role does not allow this.' },
  404: { code: 'not_found', message: 'This record is unavailable.' },
  409: { code: 'stale_version', message: 'Someone changed this since you opened it.' },
  429: { code: 'rate_limited', message: 'Too many requests.' },
  500: { code: 'server_error', message: 'Something broke.' },
  503: { code: 'unavailable', message: 'A dependency is unavailable.' },
};
const CSRF_FAILED = { code: 'csrf_failed', message: 'Your session check failed. Reload and try again.' };
const FIELDS = ['employee_id', 'bu', 'effective_from', 'role'];
const NOW = '2026-11-30T09:00:00Z';

let st;
export const resetPayrollCorrections = () => {
  st = { revision: 7, decided: new Map(), keys: new Map(), staleDone: false, wrote: false, acked: false, receipt: false };
};
resetPayrollCorrections();

const PENDING = [
  { id: 14, contract_id: 51, snapshot_id: 201, requested_at: '2026-11-10T09:00:00Z' },
  { id: 13, contract_id: 51, snapshot_id: 200, requested_at: '2026-11-08T09:00:00Z' },
];

const list = (scenario) => ({
  revision: st.revision,
  needs: [{ id: 31, reference: 'NEED-31', version: 1, entity: 'PSL-NG', period: '2026-10', purpose: 'Monthly payroll', fields: FIELDS }],
  disclosures: [{ id: 51, need_id: 31, latest_decision: 'approve', created_at: '2026-11-02T10:00:00Z' }],
  actions: scenario === 'noaction' ? [] : ['decide_correction'],
  pending_corrections: scenario === 'empty' ? [] : PENDING.filter((p) => !st.decided.has(p.id)),
  proofs: { need: [], contract: [], authorize: [], receive: [], correction: [], bind: [], draft_policy: [], decide_correction: scenario === 'noproofs' ? [] : [{ id: 301, version: 1, kind: 'evidence' }] },
  next_page: null,
});

const disclosure = () => ({
  revision: st.revision,
  disclosure: { id: 51, need_id: 31, latest_decision: 'approve', created_at: '2026-11-02T10:00:00Z' },
  current_approval_id: 9,
  fields: FIELDS,
  entity: 'PSL-NG',
  period: '2026-10',
  decisions: [{ id: 9, verdict: 'approve', created_at: '2026-11-02T10:00:00Z' }],
  snapshots: [
    { id: 201, status: 'accepted', retain_until: '2027-05-10T09:00:00Z', findings: ['Two staff rows have no start date.'], receipt_id: null },
    { id: 200, status: 'accepted', retain_until: '2027-05-08T09:00:00Z', findings: [], receipt_id: null },
  ],
  corrections: [
    { id: 11, snapshot_id: 199, decision: 'correction_return', successor_id: null },
    { id: 14, snapshot_id: 201, decision: st.decided.get(14) ?? null, successor_id: null },
    { id: 13, snapshot_id: 200, decision: st.decided.get(13) ?? null, successor_id: null },
  ],
  questions: [{ task_id: 5, revision: 2, snapshot_id: 201, owner_id: 4, question: 'Is the start date missing for both staff?', status: 'awaiting_owner', reason: 'Waiting for the owner', can_reply: false, can_cancel: false }],
});

const VERDICT_DECISION = { approve: 'response', return: 'correction_return', reject: 'correction_reject' };
const rowsBody = (page, scenario) => {
  const fields = ['employee_id', 'bu', 'monthly_pay', 'currency'];
  const count = page === 1 ? 25 : 5;
  const rows = Array.from({ length: count }, (_, i) => {
    const n = (page - 1) * 25 + i + 1;
    return { employee_id: `E-${String(n).padStart(3, '0')}`, bu: 'Delivery', monthly_pay: page === 1 && i === 1 ? null : '450000.00', currency: 'NGN' };
  });
  return { snapshot_id: 201, entity: 'PSL-NG', period: '2026-10', as_of: '2026-11-09T09:00:00Z', completeness: scenario === 'unknown' ? 'unknown' : 'partial', total: 30, fields, rows, next_page: page === 1 ? 2 : null };
};

const handoff = () => ({
  work_id: 9301,
  project_id: '00000000-0000-4000-8000-000000009300',
  process: 'hr_export',
  title: 'HR staff export for October',
  status: st.receipt ? 'verified' : 'waiting',
  django_url: '/work/9301/',
  evidence: [],
  receipt: st.receipt ? { verified_at: NOW } : null,
  source_review: null,
  coordinator_retry: null,
  finance_acknowledgement: st.acked ? null : { snapshot_id: 201, revision: 3 },
});

const jsonBody = (rawBytes) => {
  try {
    return JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return null;
  }
};
const exact = (b, keys) => b && !Array.isArray(b) && Object.keys(b).length === keys.length && keys.every((k) => k in b);
const invalid = (name, message) => [422, { code: 'invalid', message, fields: [{ name, message }] }];

function decide(scenario, csrfOk, rawBytes) {
  if (!csrfOk || scenario === 'w403csrf') return [403, CSRF_FAILED];
  const b = jsonBody(rawBytes);
  if (!exact(b, ['action', 'revision', 'request_id', 'verdict', 'successor_id', 'operation_key', 'evidence_id']) || b.action !== 'decide_correction') return [400, BODIES[400]];
  if (typeof b.operation_key !== 'string' || !['approve', 'return', 'reject'].includes(b.verdict)) return [400, BODIES[400]];
  if (scenario === 'wdrop0') return ['drop'];
  if (st.keys.has(b.operation_key)) return [200, st.keys.get(b.operation_key)];
  if (scenario === 'stale' && !st.staleDone) {
    st.staleDone = true;
    st.revision += 1;
    return [409, BODIES[409]];
  }
  if (b.revision !== st.revision) return [409, BODIES[409]];
  const pending = PENDING.find((p) => p.id === b.request_id && !st.decided.has(p.id));
  if (!pending) return invalid('request_id', 'That correction is not waiting for you.');
  if (b.evidence_id !== 301) return invalid('evidence_id', 'That proof is not accepted here.');
  st.decided.set(pending.id, VERDICT_DECISION[b.verdict]);
  st.revision += 1;
  st.wrote = true;
  const answer = { revision: st.revision, record_id: 700 + pending.id, configuration_ids: [] };
  st.keys.set(b.operation_key, answer);
  if (scenario === 'wdrop') return ['drop'];
  return [200, answer];
}

function acknowledge(scenario, csrfOk, rawBytes) {
  if (!csrfOk || scenario === 'w403csrf') return [403, CSRF_FAILED];
  const b = jsonBody(rawBytes);
  if (!exact(b, ['snapshot_id', 'revision'])) return [400, BODIES[400]];
  if (scenario === 'wdrop0') return ['drop'];
  if (st.acked || b.snapshot_id !== 201 || b.revision !== 3) return [409, BODIES[409]];
  st.acked = true;
  st.receipt = scenario !== 'receipt_null';
  if (scenario === 'wdrop') return ['drop'];
  return [200, { receipt_id: 8801 }];
}

/** One payroll-corrections read or write. `scenario` is the cookie or header value. */
export function payrollCorrectionsLive({ method, url, scenario, csrfOk, persona, rawBytes }) {
  const status = Number(scenario);
  if (BODIES[status]) return [status, BODIES[status]];
  const m = PAYROLL_CORRECTIONS_PATH.exec(url.pathname);
  const hr = persona === 'hr_lead';
  const finance = persona === 'finance_lead';
  if (!hr && !finance) return [403, BODIES[403]];
  const route = m[1] ?? m[2];
  // after a recorded decision the reads of the page fail, when asked to
  const later = scenario === 'reread_fails' && st.wrote;
  if (route === 'hr-disclosures') {
    if (method === 'post') return hr ? decide(scenario, csrfOk, rawBytes) : [403, BODIES[403]];
    if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Not allowed.' }];
    if (later) return [500, BODIES[500]];
    const body = list(scenario);
    return [200, hr ? body : { ...body, actions: ['receive'], pending_corrections: [] }];
  }
  if (/^hr-disclosures\/\d+$/.test(route)) {
    if (!hr) return [403, BODIES[403]];
    if (route !== 'hr-disclosures/51') return [404, BODIES[404]];
    return later ? [500, BODIES[500]] : [200, disclosure()];
  }
  if (/^hr-disclosures\/snapshots\/\d+\/rows$/.test(route)) {
    if (!finance || scenario === 'rows403') return [403, BODIES[403]];
    const page = Number(url.searchParams.get('page') ?? '1');
    if (route !== 'hr-disclosures/snapshots/201/rows' || ![1, 2].includes(page)) return [404, BODIES[404]];
    return [200, rowsBody(page, scenario)];
  }
  if (route === 'department-handoffs') {
    if (!finance) return [200, { items: [], next_before: null }];
    return [200, { items: [{ work_id: 9301, project_id: '00000000-0000-4000-8000-000000009300', process: 'hr_export', title: 'HR staff export for October', status: 'waiting', django_url: '/work/9301/' }], next_before: null }];
  }
  if (route === 'department-handoff') return finance ? [200, handoff()] : [403, BODIES[403]];
  return finance && method === 'post' ? acknowledge(scenario, csrfOk, rawBytes) : [403, BODIES[403]];
}
