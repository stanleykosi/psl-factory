// F-104B: the duplicate resolution, its review, re-check and restart (SCR-58 part 2) in the live shapes of contract 1.25.0:
// GET /work/{id}, GET /work/{id}/history, GET and POST /work/{id}/incumbent-reference (recheck, restart),
// GET and POST /projects/{case}/incumbent-resolutions (propose, review) and POST /projects/{case}/incumbent-evidence (the two
// resolution kinds). Integer ids 9100 to 9113 only; every other id falls through. Sample data; no business rules beyond the
// checks a form needs to be tested against. The project route is matched in both the UUID and the P-nnnn forms.
// 9100 lineage that continues an earlier capture; 9101 duplicate; 9102 duplicate, the other capture not served; 9103 pending packet;
// 9104 confirmed packet; 9105 returned; 9106 withdrawn; 9107 verified (Re-check); 9108 cancelled (Restart); 9109 rejected, can observe;
// 9110 duplicate, the first write answers 409; 9111 resolutions read 404; 9112 rejected, cannot observe; 9113 verified and cancelled
// nothing (a plain investigating item with no lineage).
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): a status number answers every route here with it; w403 (the
// independent-reviewer words), w403csrf, w409, w413, w415, w422, w429, w503, w500 answer the second write only (the resolution, or the
// re-check); wdrop (the write ran, the answer is lost), wdrop0 (nothing ran), noop (201 and nothing changes) too.
// r429 and r503 answer only the resolutions read.
// Evidence made for a press is kept here; evidence of the wrong kind or an unknown id is refused.
export const RESOLUTION_PATH = /^\/api\/v1\/(?:work\/(91\d\d)(\/history|\/incumbent-reference)?|projects\/(?:00000000-0000-4000-8000-00000000|P-)(91\d\d)\/(incumbent-evidence|incumbent-resolutions))$/;

import { workLive } from './work-live.mjs';

const NOW = '2026-11-28T09:00:00Z';
const caseOf = (id) => `00000000-0000-4000-8000-00000000${id}`;
const BODIES = {
  400: { code: 'bad_request', message: 'We could not read that request.' },
  401: { code: 'not_signed_in', message: 'Sign in to continue.' },
  403: { code: 'forbidden', message: 'Your role does not allow this.' },
  404: { code: 'not_found', message: 'This record is unavailable.' },
  409: { code: 'stale_version', message: 'Someone changed this since you opened it.' },
  422: { code: 'invalid', message: 'The request was not accepted.', fields: [{ name: 'reason', message: 'A reason is needed.' }] },
  429: { code: 'rate_limited', message: 'Too many requests.' },
  503: { code: 'unavailable', message: 'A dependency is unavailable.' },
};
const CSRF_FAILED = { code: 'csrf_failed', message: 'Your session check failed. Reload and try again.' };
const SCENARIO = {
  w403: [403, { code: 'forbidden', message: 'Independent resolution reviewer required' }],
  w403csrf: [403, CSRF_FAILED],
  w409: [409, BODIES[409]],
  w413: [413, { code: 'too_large', message: 'That is too large.' }],
  w415: [415, { code: 'unsupported', message: 'That is not accepted.' }],
  w422: [422, BODIES[422]],
  w429: [429, BODIES[429]],
  w503: [503, BODIES[503]],
  w500: [500, { code: 'server_error', message: 'Something broke.' }],
};

const SOURCE = {
  provider: 'quickbooks',
  realm: 'REALM-4410',
  entity: 'Kora Logistics Ltd',
  source_reference: 'JE-7741',
  transaction_date: '2026-10-31',
  accounting_period: '2026-10',
  treatment_evidence_id: 61,
  incumbent_user_reference: 'ada.okafor',
  posting_evidence_id: 62,
  target_reference: 'JE-7741-A',
  outcome: 'reported_posted',
  provenance: [{ kind: 'ppe_schedule', id: 5 }],
};
const OBSERVATION = { provider: 'quickbooks', realm: SOURCE.realm, entity: SOURCE.entity, source_reference: SOURCE.source_reference, target_reference: 'JE-7741-A', state: 'found', observed_at: '2026-11-14T09:30:00Z', transaction_date: SOURCE.transaction_date, accounting_period: SOURCE.accounting_period, treatment_evidence_id: 61, incumbent_version: 'v3' };
const DECISION = (verdict) => ({ id: 5, verdict, reason: verdict === 'reject' ? 'The screenshot shows JE-7714, not JE-7741.' : 'Matches the proof.', reviewer: 'Ada Okafor', at: '2026-11-14T10:05:00Z' });

const base = (patch = {}) => ({
  stage: 'investigating',
  finding: 'Chidi is checking the source.',
  source_id: 21,
  source: SOURCE,
  lineage_id: 11,
  predecessor_id: null,
  conflict_id: null,
  check_id: null,
  observation: null,
  latest_decision: null,
  review_hold_code: null,
  review_options: [],
  can_observe: false,
  has_attachment: false,
  proof_required: true,
  observation_basis: null,
  verification_evidence: [],
  review_evidence: [],
  verified: null,
  state: 'processing',
  ...patch,
});
const duplicate = { stage: 'duplicate', finding: 'Another capture of this source already exists.', conflict_id: 12, state: 'action_needed' };
const VERIFIED = { lineage_id: 11, source: SOURCE, check_id: 31, review_id: 5, incumbent: OBSERVATION, verification_mode: 'supplied_read_only', native_authenticity_verified: false, posting_performed: false };
const verified = { stage: 'verified', finding: 'The reference is recorded.', check_id: 31, observation: OBSERVATION, has_attachment: true, latest_decision: DECISION('approve'), state: 'verified', verified: VERIFIED };

const CLAIMS = (id) => [
  { id: 11, case_id: caseOf(id), source_reference: 'JE-7741', target_reference: 'JE-7741-A' },
  { id: 12, case_id: caseOf(id), source_reference: 'JE-7741', target_reference: null },
  { id: 13, case_id: caseOf(id), source_reference: 'JE-8820', target_reference: 'JE-8820-B' },
];
const PACKET = (patch = {}) => ({ id: 5, reference: 'JE-7741', mode: 'duplicate_alias', version: 1, selected_id: 11, current_reviewed: false, members: [{ lineage_id: 11, disposition: 'selected' }, { lineage_id: 12, disposition: 'retired' }], last_review_id: null, last_verdict: null, proposedBy: 'other', ...patch });

// per id: the reference read, the claims and packets, and the two case revisions the page must send back
const START = {
  9100: { read: base({ predecessor_id: 13 }), claims: CLAIMS(9100), packets: [] },
  9101: { read: base(duplicate), claims: CLAIMS(9101), packets: [] },
  9102: { read: base(duplicate), claims: CLAIMS(9102).slice(0, 1), packets: [] },
  9103: { read: base(duplicate), claims: CLAIMS(9103), packets: [PACKET()] },
  9104: { read: base(duplicate), claims: CLAIMS(9104), packets: [PACKET({ current_reviewed: true, last_review_id: 8, last_verdict: 'confirm' })] },
  9105: { read: base(duplicate), claims: CLAIMS(9105), packets: [PACKET({ last_review_id: 8, last_verdict: 'return' })] },
  9106: { read: base(duplicate), claims: CLAIMS(9106), packets: [PACKET({ last_review_id: 8, last_verdict: 'withdraw' })] },
  9107: { read: base(verified), claims: CLAIMS(9107), packets: [] },
  9108: { read: base({ stage: 'investigating', finding: 'This work was cancelled.', state: 'cancelled' }), claims: CLAIMS(9108), packets: [] },
  9109: { read: base({ stage: 'rejected', finding: 'The reference was rejected.', can_observe: true, latest_decision: DECISION('reject'), state: 'action_needed' }), claims: CLAIMS(9109), packets: [] },
  9110: { read: base(duplicate), claims: CLAIMS(9110), packets: [] },
  9111: { read: base(duplicate), claims: [], packets: [] },
  9112: { read: base({ stage: 'rejected', finding: 'The reference was rejected.', can_observe: false, latest_decision: DECISION('reject'), state: 'action_needed' }), claims: CLAIMS(9112), packets: [] },
  9113: { read: base(), claims: CLAIMS(9113), packets: [] },
};
const LABELS = { processing: 'Processing', action_needed: 'Action needed', verified: 'Verified', cancelled: 'Cancelled' };

let live = {};
let issued = 9800;
let seen = [];
/** The bodies the two write routes received (for a spec that wants the order of the calls). */
export const resolutionLog = () => seen;
export const resetResolutionLive = () => {
  live = {};
  seen = [];
  issued = 9800;
};
const current = (id) => (live[id] ??= { read: START[id].read, claims: START[id].claims, packets: START[id].packets.map((p) => ({ ...p })), revision: 8, caseRevision: 41, resRevision: 9, evidence: new Map(), staled: false, nextPacket: 20 });

const item = (id) => {
  const c = current(id);
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4101'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  return {
    ...template,
    id,
    case_id: caseOf(id),
    title: 'Ledger source JE-7741',
    line: 'finance-ledger/v1',
    state: c.read.state,
    status_label: LABELS[c.read.state],
    reference: `FIN-${id}`,
    output_url: null,
    tracking_url: null,
    agent: null,
    verified_at: c.read.state === 'verified' ? '2026-11-25T12:00:00Z' : null,
    updated_at: `${NOW.slice(0, 17)}${String(c.revision).padStart(2, '0')}Z`,
    django_url: `/work/${id}/`,
    api_url: `/api/v1/work/${id}`,
    revision: c.revision,
    case_revision: c.caseRevision,
    actions: [],
    available_control: [],
    current_activity: null,
    tasks: [],
    panels: [{ key: 'incumbent-reference', url: `/api/v1/work/${id}/incumbent-reference`, contract_path: '/api/v1/work/{work_id}/incumbent-reference' }],
  };
};
const detail = (id) => {
  const c = current(id);
  const read = { ...c.read };
  delete read.state;
  return { expected_revision: c.revision, case_revision: c.caseRevision, ...read };
};
const resolutions = (id) => {
  const c = current(id);
  return {
    case_revision: c.resRevision,
    claims: c.claims,
    resolutions: c.packets.map((p) => Object.fromEntries(Object.entries(p).filter(([k]) => k !== 'proposedBy'))),
    resolution_evidence: [...c.evidence].map(([evId, e]) => ({ id: evId, version: 1, kind: e.kind })),
  };
};

const int = (v) => Number.isInteger(v) && v >= 1;
const refused = (field) => [400, { code: 'bad_request', message: 'We could not read that request.', fields: [{ name: field, message: 'This field is missing or not accepted.' }] }];
const same = (a, b) => a.length === b.length && a.every((k) => b.includes(k));
const json = (rawBytes) => {
  try {
    return JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return null;
  }
};

/** The first resolution write on 9110 answers 409 and moves the case revision, so the re-read differs. */
function firstStale(id, c) {
  if (id !== 9110 || c.staled) return null;
  c.staled = true;
  c.resRevision += 1;
  return [409, BODIES[409]];
}

function evidence(id, scenario, csrfOk, rawBytes) {
  if (!csrfOk) return [403, CSRF_FAILED];
  const c = current(id);
  const body = json(rawBytes);
  if (!body) return [400, BODIES[400]];
  seen.push({ route: 'evidence', body });
  const WANT = ['kind', 'case_revision', 'value'];
  const keys = Object.keys(body);
  if (!same(keys, WANT)) return refused(keys.find((k) => !WANT.includes(k)) ?? WANT.find((k) => !keys.includes(k)));
  if (!['ledger_resolution', 'ledger_resolution_review'].includes(body.kind)) return refused('kind');
  if (typeof body.value !== 'string' || body.value.trim() === '' || body.value.length > 4000) return [422, { ...BODIES[422], fields: [{ name: 'value', message: 'Write 1 to 4000 characters.' }] }];
  if (body.case_revision !== c.resRevision) return [409, BODIES[409]];
  issued += 1;
  c.evidence.set(issued, { kind: body.kind });
  return [201, { id: issued, version: 1, kind: body.kind }];
}

function resolve(id, scenario, csrfOk, rawBytes, persona) {
  if (!csrfOk) return [403, CSRF_FAILED];
  const c = current(id);
  const body = json(rawBytes);
  if (!body) return [400, BODIES[400]];
  seen.push({ route: 'resolutions', body });
  const PROPOSE = ['action', 'case_revision', 'selected_id', 'retired_ids', 'member_ids', 'mode', 'reference', 'predecessor_id', 'evidence_id', 'reason'];
  const REVIEW = ['action', 'case_revision', 'resolution_id', 'evidence_id', 'verdict'];
  const keys = Object.keys(body);
  const want = body.action === 'propose' ? PROPOSE : body.action === 'review' ? REVIEW : null;
  if (!want) return refused('action');
  if (!same(keys, want)) return refused(keys.find((k) => !want.includes(k)) ?? want.find((k) => !keys.includes(k)));
  if (!int(body.case_revision) || !int(body.evidence_id)) return refused('case_revision');
  const stale = firstStale(id, c);
  if (stale) return stale;
  if (body.case_revision !== c.resRevision) return [409, BODIES[409]];
  const made = c.evidence.get(body.evidence_id);
  if (scenario === 'wdrop0') return ['drop'];
  if (SCENARIO[scenario]) return SCENARIO[scenario];
  if (body.action === 'propose') {
    const ids = [...body.member_ids, ...body.retired_ids, body.selected_id];
    if (!ids.every(int) || new Set(body.member_ids).size !== body.member_ids.length || new Set(body.retired_ids).size !== body.retired_ids.length) return refused('member_ids');
    if (body.member_ids.length < 2 || body.member_ids.length > 40 || body.retired_ids.length < 1 || body.retired_ids.length >= body.member_ids.length || body.retired_ids.includes(body.selected_id) || !body.member_ids.includes(body.selected_id) || !body.retired_ids.every((r) => body.member_ids.includes(r))) return refused('retired_ids');
    if (!['reference_correction', 'duplicate_alias'].includes(body.mode) || typeof body.reference !== 'string' || body.reference === '') return refused('mode');
    if (typeof body.reason !== 'string' || body.reason.trim() === '' || body.reason.length > 400) return [422, BODIES[422]];
    if (!made || made.kind !== 'ledger_resolution') return [422, { ...BODIES[422], fields: [{ name: 'evidence_id', message: 'Use the evidence made for this resolution.' }] }];
    const same_ref = c.packets.filter((p) => p.reference === body.reference);
    const latest = same_ref.length === 0 ? null : same_ref.reduce((a, p) => (p.version > a.version ? p : a)).id;
    if (body.predecessor_id !== latest) return [422, { ...BODIES[422], fields: [{ name: 'predecessor_id', message: 'Use the latest resolution for this reference.' }] }];
    // sample rule for the form tests: the population must include both captures this source conflicts with
    if (![c.read.lineage_id, c.read.conflict_id].every((m) => m === null || body.member_ids.includes(m))) return [422, { ...BODIES[422], message: 'The resolution must cover every related capture.', fields: [{ name: 'member_ids', message: 'Include both captures of this source.' }] }];
    if (scenario === 'noop') return [201, { id: 99, case_revision: c.resRevision }];
    c.nextPacket += 1;
    c.packets.push(PACKET({ id: c.nextPacket, reference: body.reference, mode: body.mode, version: (same_ref.length ? Math.max(...same_ref.map((p) => p.version)) : 0) + 1, selected_id: body.selected_id, members: body.member_ids.map((m) => ({ lineage_id: m, disposition: m === body.selected_id ? 'selected' : 'retired' })), proposedBy: persona }));
    c.resRevision += 1;
    if (scenario === 'wdrop') return ['drop'];
    return [201, { id: c.nextPacket, case_revision: c.resRevision }];
  }
  const packet = c.packets.find((p) => p.id === body.resolution_id);
  if (!packet || !['confirm', 'return', 'withdraw'].includes(body.verdict)) return refused('resolution_id');
  if (!made || made.kind !== 'ledger_resolution_review') return [422, { ...BODIES[422], fields: [{ name: 'evidence_id', message: 'Use the evidence made for this review.' }] }];
  if (packet.proposedBy === persona) return SCENARIO.w403;
  if (packet.last_verdict === 'return' || packet.last_verdict === 'withdraw') return [422, { ...BODIES[422], message: 'This resolution is closed.' }];
  if (scenario === 'noop') return [201, { id: 99, case_revision: c.resRevision }];
  issued += 1;
  packet.last_review_id = issued;
  packet.last_verdict = body.verdict;
  packet.current_reviewed = body.verdict === 'confirm';
  c.resRevision += 1;
  if (scenario === 'wdrop') return ['drop'];
  return [201, { id: issued, case_revision: c.resRevision }];
}

function command(id, scenario, csrfOk, rawBytes) {
  if (!csrfOk) return [403, CSRF_FAILED];
  const c = current(id);
  const body = json(rawBytes);
  if (!body) return [400, BODIES[400]];
  seen.push({ route: 'reference', body });
  const WANT = ['action', 'expected_revision', 'case_revision', 'reason'];
  const keys = Object.keys(body);
  if (!same(keys, WANT)) return refused(keys.find((k) => !WANT.includes(k)) ?? WANT.find((k) => !keys.includes(k)));
  if (!['recheck', 'restart'].includes(body.action) || !int(body.expected_revision) || !int(body.case_revision)) return refused('action');
  if (typeof body.reason !== 'string' || body.reason.trim() === '' || body.reason.length > 2000) return [422, BODIES[422]];
  if (body.expected_revision !== c.revision || body.case_revision !== c.caseRevision) return [409, { code: 'stale_version', message: 'Refresh active incumbent work' }];
  if (body.action === 'recheck' && c.read.verified === null) return [409, { code: 'stale_version', message: 'Refresh active incumbent work' }];
  if (body.action === 'restart' && c.read.state !== 'cancelled') return [409, { code: 'stale_version', message: 'Refresh settled cancelled work' }];
  if (scenario === 'wdrop0') return ['drop'];
  if (SCENARIO[scenario]) return SCENARIO[scenario];
  if (scenario === 'noop') return [201, { work_id: id, state: c.read.state, revision: c.revision, record_id: 7 }];
  c.revision += 1;
  c.read = { ...c.read, stage: 'investigating', finding: 'Chidi is checking the source.', verified: null, review_options: [], latest_decision: null, check_id: null, observation: null, has_attachment: false, state: 'processing' };
  if (scenario === 'wdrop') return ['drop'];
  return [201, { work_id: id, state: c.read.state, revision: c.revision, record_id: 7 }];
}

/** One read or write of this feature. `scenario` is the cookie or header value. */
export function resolutionLive({ method, url, scenario, csrfOk, persona, rawBytes }) {
  const found = RESOLUTION_PATH.exec(url.pathname);
  const status = Number(scenario);
  if (BODIES[status]) return [status, BODIES[status]];
  const id = Number(found[1] ?? found[3]);
  if (!START[id] || persona === 'none') return [404, BODIES[404]];
  const part = found[2] ?? (found[4] ? `/${found[4]}` : '');
  if (part === '/incumbent-resolutions' || part === '/incumbent-evidence') {
    if (id === 9111) return [404, BODIES[404]];
    if (method === 'get' && (scenario === 'r429' || scenario === 'r503')) return scenario === 'r429' ? [429, BODIES[429]] : [503, BODIES[503]];
    if (method === 'post') return part === '/incumbent-evidence' ? evidence(id, scenario, csrfOk, rawBytes) : resolve(id, scenario, csrfOk, rawBytes, persona);
    return method === 'get' && part === '/incumbent-resolutions' ? [200, resolutions(id)] : [405, { code: 'method_not_allowed', message: 'Not allowed.' }];
  }
  if (method === 'post' && part === '/incumbent-reference') return command(id, scenario, csrfOk, rawBytes);
  if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Not allowed.' }];
  if (part === '') return [200, item(id)];
  if (part === '/history') return [200, { items: [], as_of: NOW, next_before: null }];
  return [200, detail(id)];
}
