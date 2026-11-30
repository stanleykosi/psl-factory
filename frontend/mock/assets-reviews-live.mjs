// F-102B: the fixed asset writes in the live shapes of contract 1.26.x: POST /work/{id}/reviews (kinds asset and schedule),
// POST /projects/{case}/asset-registers, POST /projects/{case}/asset-registers/{register_id}/dates (multipart) and
// POST /work/{id}/assets/opening-proof (multipart), with the reads GET /work/{id} and GET /work/{id}/assets. Integer ids 8301 to 8312
// only; every other id falls through. Sample data; no business rules. Each accepted write is kept (GET /__mock/assets-log) and changes
// what the next read answers; POST /__mock/reset clears it.
// 8301 no review open for you, evidence listed; 8302 no register yet, evidence listed (capture); 8303 register review (approve, return,
// reject), two evidence entries; 8304 date review (basis), three assets with unclear dates; 8305 schedule review (verdicts include revoke);
// 8306 every option, no evidence listed; 8307 returned for opening proof; 8308 a review answers 403 with a hold message; 8309 every write
// answers 409; 8310 capture answers 422 on the reference; 8311 held schedule with unknown amounts and a register review; 8312 not yours.
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): a status number answers every route here with it; w403, w403csrf, w409,
// w413, w415, w422, w429, w503, w500 answer only the writes; wdrop (the write ran, the answer is lost) and wdrop0 (nothing ran).
import { ASSETS, asset, BODIES, CSRF_FAILED, NOW, noDates, register, row, schedule } from './assets-live.mjs';
import { workLive } from './work-live.mjs';

export const ASSETS_WRITE_PATH = /^\/api\/v1\/(?:work\/(83(?:0[1-9]|1[0-2]))(\/assets|\/reviews|\/assets\/opening-proof)?|projects\/(?:00000000-0000-4000-8000-00000000|P-)(83(?:0[1-9]|1[0-2]))\/(asset-registers)(\/\d+\/dates)?)$/;

const caseOf = (id) => `00000000-0000-4000-8000-00000000${id}`;
const STALE = { code: 'stale_version', message: 'Someone changed this since you opened it.' };
const SCENARIO = {
  w403: [403, { code: 'forbidden', message: 'Only a finance reviewer can do this.' }],
  w403csrf: [403, CSRF_FAILED],
  w409: [409, STALE],
  w413: [413, { code: 'too_large', message: 'That file is over the size limit.' }],
  w415: [415, { code: 'unsupported_media_type', message: 'Only a PDF is accepted.' }],
  w422: [422, { code: 'invalid', message: 'The request was not accepted.', fields: [{ name: 'note', message: 'A note is needed.' }] }],
  w429: [429, BODIES[429]],
  w503: [503, BODIES[503]],
  w500: [500, { code: 'server_error', message: 'Something broke.' }],
};

const EVIDENCE = [
  { id: 801, version: 1, kind: 'register' },
  { id: 802, version: 2, kind: 'proof' },
];
const THREE_UNCLEAR = [noDates(1), noDates(2), noDates(3), asset(4)];
const SMALL = [asset(1), asset(2), asset(3), asset(4)];
const reg = (assets = SMALL) => register({ assets, events: [] });
const ALL = [
  { target_id: 501, purpose: 'register', verdicts: ['approve', 'return', 'reject'] },
  { target_id: 503, purpose: 'basis', verdicts: ['approve', 'return', 'reject'] },
  { target_id: 504, purpose: 'schedule', verdicts: ['approve', 'return', 'reject', 'revoke'] },
];

const START = {
  8301: { stage: 'investigating', finding: 'Chidi is reading the register.', register: reg(), review_evidence: EVIDENCE },
  8302: { stage: 'investigating', finding: 'Waiting for the first register.', register: null, review_evidence: EVIDENCE },
  8303: { stage: 'investigating', finding: 'The register is ready for review.', register: reg(), review_options: [ALL[0]], review_evidence: EVIDENCE },
  8304: { stage: 'investigating', finding: 'Three assets have unclear dates.', register: reg(THREE_UNCLEAR), review_options: [ALL[1]], review_evidence: EVIDENCE },
  8305: { stage: 'reviewing', finding: 'The schedule is ready for review.', schedule_id: 51, register: reg(), schedule: schedule(), review_options: [ALL[2]], schedule_review_id: 504, review_evidence: EVIDENCE },
  8306: { stage: 'investigating', finding: 'Every review is open.', schedule_id: 51, register: reg(), schedule: schedule(), review_options: ALL, schedule_review_id: 504, review_evidence: [] },
  8307: { stage: 'returned', finding: 'Returned: the opening balances need their proof.', register: reg(), opening_return: { target_id: 502, review_id: 77 }, has_opening_attachment: false },
  8308: { stage: 'investigating', finding: 'The register is ready for review.', register: reg(), review_options: [ALL[0]], review_evidence: EVIDENCE },
  8309: { stage: 'investigating', finding: 'The register is ready for review.', register: reg(), review_options: [ALL[0]], review_evidence: EVIDENCE },
  8310: { stage: 'investigating', finding: 'Waiting for the first register.', register: null, review_evidence: EVIDENCE },
  8311: {
    stage: 'held',
    finding: 'The schedule is held.',
    schedule_id: 51,
    register: register({ assets: [asset(1, { opening_cost: null }), noDates(5)], events: [] }),
    schedule: schedule({ status: 'held', findings: ['The in-service date of one asset is unclear.'], rows: [row(1, { charge: null }), row(5, { charge: null, book_value: null })], totals: { cost: null, accumulated: null, book_value: null, charge: null } }),
    review_options: [ALL[0]],
    review_evidence: EVIDENCE,
  },
};

// what the writes changed: id -> the read; and every accepted write, in order
let live = {};
let log = [];
export const resetAssetsWrites = () => {
  live = {};
  log = [];
};
export const assetsLog = () => log;
const current = (id) => live[id] ?? ASSETS({ ...START[id] });

const item = (id) => {
  const a = current(id);
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4101'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  return {
    ...template,
    id,
    case_id: caseOf(id),
    title: 'Fixed asset schedule for PSL Technologies',
    line: 'finance-ppe/v1',
    state: 'action_needed',
    status_label: 'Action needed',
    output_url: null,
    tracking_url: null,
    updated_at: NOW,
    django_url: `/work/${id}/`,
    api_url: `/api/v1/work/${id}`,
    revision: a.expected_revision,
    case_revision: a.case_revision,
    panels: [{ key: 'assets', url: `/api/v1/work/${id}/assets`, contract_path: null }],
  };
};

const int = (v) => Number.isSafeInteger(v) && v >= 1;
const invalid = (field, message) => [422, { code: 'invalid', message, fields: [{ name: field, message }] }];
const DAY = /^\d{4}-\d{2}-\d{2}$/;
const REFERENCE = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}$/;
const next = (id, a, patch) => {
  live[id] = { ...a, ...patch, expected_revision: a.expected_revision + 1, case_revision: a.case_revision + 1 };
  return live[id];
};

function review(id, a, b) {
  const option = a.review_options.find((o) => o.target_id === b.target_id);
  if (!option || !option.verdicts.includes(b.verdict)) return invalid('target_id', 'Choose a listed review.');
  const keys = Object.keys(b).sort().join();
  const want = option.purpose === 'schedule' ? 'case_revision,evidence_id,expected_revision,kind,note,target_id,verdict' : 'case_revision,evidence_id,expected_revision,kind,note,purpose,target_id,verdict';
  if (keys !== want) return [400, { code: 'bad_request', message: 'We could not read that request.', fields: [{ name: Object.keys(b).find((k) => !want.split(',').includes(k)) ?? 'purpose', message: 'This field is missing or not accepted.' }] }];
  if (b.kind !== (option.purpose === 'schedule' ? 'schedule' : 'asset') || (b.purpose !== undefined && b.purpose !== option.purpose)) return invalid('kind', 'That is not this review.');
  if (!a.review_evidence.some((e) => e.id === b.evidence_id)) return invalid('evidence_id', 'Choose evidence from the list.');
  if (typeof b.note !== 'string' || b.note.length > 4000) return invalid('note', 'Use 4000 characters or fewer.');
  if (b.verdict !== 'approve' && b.note.trim() === '') return invalid('note', 'A note is needed.');
  const done = next(id, a, { review_options: a.review_options.filter((o) => o !== option), stage: `${option.purpose}_${b.verdict}`, finding: null });
  return [200, { work_id: id, state: 'action_needed', revision: done.expected_revision, review_id: 900 + done.expected_revision }];
}

function capture(id, a, b) {
  if (Object.keys(b).sort().join() !== 'case_revision,evidence_id,reference') return [400, { code: 'bad_request', message: 'We could not read that request.', fields: [{ name: 'reference', message: 'This field is missing or not accepted.' }] }];
  if (typeof b.reference !== 'string' || !REFERENCE.test(b.reference)) return invalid('reference', 'Use letters, numbers and . _ : - only.');
  if (id === 8310) return invalid('reference', 'That reference is already used.');
  if (!a.review_evidence.some((e) => e.id === b.evidence_id)) return invalid('evidence_id', 'Choose evidence from the list.');
  const done = next(id, a, { register: reg(), register_id: 31, finding: 'The register is captured.' });
  return [201, { id: 31, reference: b.reference, version: 1, case_revision: done.case_revision }];
}

function dates(id, a, form) {
  const f = form.fields;
  for (const k of ['case_revision', 'evidence_id', 'asset_id', 'fraction_basis']) if (!(k in f)) return invalid(k, 'This field is required.');
  if (!form.files.file) return invalid('file', 'This field is required.');
  if (!a.review_evidence.some((e) => e.id === Number(f.evidence_id))) return invalid('evidence_id', 'Choose evidence from the list.');
  if (!['explicit_supplied_fraction', 'reviewed_in_service_date'].includes(f.fraction_basis)) return invalid('fraction_basis', 'Choose one.');
  for (const k of ['delivery_date', 'in_service_date']) if (k in f && !DAY.test(f[k])) return invalid(k, 'Use YYYY-MM-DD.');
  const target = a.register.assets.find((x) => x.asset_id === f.asset_id && !x.dates);
  if (!target) return invalid('asset_id', 'Choose an asset with unclear dates.');
  const assets = a.register.assets.map((x) => (x === target ? { ...x, dates: { contract: 'psl/ppe-asset-dates/v1', delivery_date: f.delivery_date ?? null, in_service_date: f.in_service_date ?? null, fraction_basis: f.fraction_basis, support_evidence_id: 300, evidence_id: 780 } } : x));
  const done = next(id, a, { register: { ...a.register, assets } });
  return [201, { id: 32, reference: 'dates', version: 1, case_revision: done.case_revision }];
}

function opening(id, a, form) {
  const f = form.fields;
  for (const k of ['expected_revision', 'case_revision', 'target_id', 'review_id', 'reason']) if (!(k in f)) return invalid(k, 'This field is required.');
  if (!form.files.file) return invalid('file', 'This field is required.');
  if (!a.opening_return || Number(f.target_id) !== a.opening_return.target_id || Number(f.review_id) !== a.opening_return.review_id) return [409, STALE];
  if (f.reason.trim() === '' || f.reason.length > 2000) return invalid('reason', 'Use 1 to 2000 characters.');
  const done = next(id, a, { opening_return: null, has_opening_attachment: true, stage: 'investigating', finding: 'The corrected proof is attached.' });
  return [201, { work_id: id, state: 'action_needed', revision: done.expected_revision, record_id: 950 }];
}

function write(id, route, { scenario, csrfOk, rawBytes, contentType, parseMultipart }) {
  if (!csrfOk) return [403, CSRF_FAILED];
  const a = current(id);
  const multipart = route === 'dates' || route === 'opening';
  let body;
  if (multipart) {
    body = parseMultipart(rawBytes, contentType);
    if (!body) return [400, BODIES[400]];
  } else {
    try {
      body = JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
    } catch {
      return [400, BODIES[400]];
    }
  }
  const fields = multipart ? body.fields : body;
  const rev = (k) => (multipart ? Number(fields[k]) : fields[k]);
  if (id === 8309) return [409, STALE];
  if (route === 'review' && id === 8308) return [403, { code: 'forbidden', message: 'A different person has to review this register.' }];
  if (route !== 'capture' && route !== 'dates' && !int(rev('expected_revision'))) return invalid('expected_revision', 'This field is required.');
  if (!int(rev('case_revision'))) return invalid('case_revision', 'This field is required.');
  if ((route === 'review' || route === 'opening') && rev('expected_revision') !== a.expected_revision) return [409, STALE];
  if (rev('case_revision') !== a.case_revision) return [409, STALE];
  if (scenario === 'wdrop0') return ['drop'];
  if (SCENARIO[scenario]) return SCENARIO[scenario];
  const reply = { review, capture, dates, opening }[route](id, a, body);
  if (reply[0] < 300) {
    log.push(multipart ? { id, route, contentType, fields: body.fields, files: body.files } : { id, route, body });
    if (scenario === 'wdrop') return ['drop'];
  }
  return reply;
}

/** One read or write. `scenario` is the cookie or header value. Returns [status, body]. */
export function assetsWritesLive({ method, url, scenario, csrfOk, persona, rawBytes, contentType, parseMultipart }) {
  const found = ASSETS_WRITE_PATH.exec(url.pathname);
  const status = Number(scenario);
  if (BODIES[status]) return [status, BODIES[status]];
  const id = Number(found[1] ?? found[3]);
  if (persona === 'none' || id === 8312) return [404, BODIES[404]];
  if (method === 'post') {
    const route = { '/reviews': 'review', '/assets/opening-proof': 'opening' }[found[2]] ?? (found[4] === 'asset-registers' ? (found[5] ? 'dates' : 'capture') : null);
    return route ? write(id, route, { scenario, csrfOk, rawBytes, contentType, parseMultipart }) : [405, { code: 'method_not_allowed', message: 'Not allowed.' }];
  }
  if (method !== 'get' || found[4] !== undefined) return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (!found[2]) return [200, item(id)];
  if (found[2] !== '/assets') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (scenario === 'csrf_failed') return [403, CSRF_FAILED];
  return [200, current(id)];
}
