// F-93: recording what happened to an uncertain send, in the live shapes of contract 1.24.0: GET /work/{id}, /tracking, /history,
// GET and POST /work/{id}/proofs and /delivery-observations, and POST /work/{id}/actions (reconcile). Integer ids 9501 to 9505 only
// (the spec named 4112 to 4115; those are taken); every other id falls through. Sample data; no business rules.
// 9501 one uncertain effect (job 731), revision 5, case revision 9; 9502 two effects (731 and 732); 9503 the flag is false (no panel);
// 9504 case_revision null; 9505 revision null; 9506 the flag is true but the served URL is another work item's (no panel).
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): an observation write answers o403, o403csrf, o409 (the item moves
// on), o422, o429, o503, o500; odrop (the write ran, the answer is lost) or odrop0 (it did not run); olist (the observations list
// answers 500). The proof write answers p403, p422, pdrop (ran, answer lost), pdrop0 (did not run); plist (the proofs list answers 500).
import { workLive } from './work-live.mjs';

export const OBSERVATION_PATH = /^\/api\/v1\/work\/(950[1-6])(\/history|\/tracking|\/proofs|\/delivery-observations|\/actions)?$/;

const NOW = '2026-11-28T09:00:00Z';
const CASE = '6c2f1d3e-1a4b-4b8e-9d0a-0a1b2c3d4e5f';
const BODIES = {
  403: { code: 'forbidden', message: 'Only a person with recovery authority can record this.' },
  404: { code: 'not_found', message: 'This record is unavailable.' },
  409: { code: 'stale_version', message: 'Someone changed this since you opened it.' },
  422: { code: 'setup_required', message: 'A policy value is missing.', fields: [{ name: 'reason', message: 'Say what you saw.' }] },
  429: { code: 'rate_limited', message: 'Too many requests.' },
  500: { code: 'server_error', message: 'Something broke.' },
  503: { code: 'unavailable', message: 'A dependency is unavailable.' },
};
const CSRF_FAILED = { code: 'csrf_failed', message: 'Your session check failed. Reload and try again.' };
const OBSERVE = { o403: 403, o409: 409, o422: 422, o429: 429, o500: 500, o503: 503 };
const PROOF = { p403: 403, p422: 422 };

const EFFECTS = { 9501: [731], 9502: [731, 732], 9503: [731], 9504: [731], 9505: [731], 9506: [731] };
const START = { revision: 5, case_revision: 9 };
const TWEAK = { 9504: { case_revision: null }, 9505: { revision: null } };

// what the writes changed: id -> { revision, observations, proofs }; reset with the mock
let live = {};
let uploads = 0;
export const resetObservationLive = () => {
  live = {};
  uploads = 0;
};
const state = (id) => live[id] ?? { revision: TWEAK[id]?.revision === null ? null : START.revision, observations: [], proofs: [] };

const item = (id) => {
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4120'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  const c = state(id);
  return {
    ...template,
    id,
    case_id: CASE,
    title: 'Invoice for Lagoon Health',
    line: 'invoice',
    state: 'awaiting_reconciliation',
    status_label: 'Awaiting reconciliation',
    reference: 'INV-0412',
    tracking_url: `/api/v1/work/${id}/tracking`,
    proofs_url: `/api/v1/work/${id}/proofs`,
    agent: null,
    updated_at: `${NOW.slice(0, 17)}${String(c.revision ?? 0).padStart(2, '0')}Z`,
    django_url: `/work/${id}/`,
    api_url: `/api/v1/work/${id}`,
    revision: c.revision,
    case_revision: TWEAK[id]?.case_revision === null ? null : START.case_revision,
    actions: ['reconcile'],
    available_control: [],
    current_activity: null,
    next_step: 'Confirm what happened to the send.',
    tasks: [],
    panels: [],
  };
};

const tracking = (id) => {
  const stations = ['intake', 'execution', 'decision', 'delivery', 'verified'].map((key, i) => ({
    key,
    name: key[0].toUpperCase() + key.slice(1),
    position: i + 1,
    status: i < 3 ? 'recorded' : i === 3 ? 'current' : 'pending',
    owner: null,
  }));
  return {
    work_id: id,
    as_of: NOW,
    next_step: 'Confirm what happened to the send.',
    blocker: '',
    owner: 'Tunde Bello',
    station: stations[3],
    stations,
    started_at: '2026-11-20T09:00:00Z',
    started_by: 'Tunde Bello',
    verified_at: null,
    facts: { drafted: true, reviewed: true, approved: true, sent: null, receipt: null, verified: false },
    line: null,
    worker_history_url: `/api/v1/work/${id}/history?kind=worker`,
    decision_history_url: `/api/v1/work/${id}/history?kind=decision`,
    evidence_history_url: `/api/v1/work/${id}/history?kind=evidence`,
    can_record_delivery_observation: id !== 9503,
    delivery_observation_url: id === 9503 ? null : id === 9506 ? '/api/v1/work/9501/delivery-observations' : `/api/v1/work/${id}/delivery-observations`,
    uncertain_effects: id === 9503 ? [] : (EFFECTS[id] ?? []).map((job_id) => ({ job_id, job_type: 'invoice_delivery' })),
    last_activity: null,
  };
};

const parse = (rawBytes) => {
  try {
    return JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return null;
  }
};
const KEYS = (body, keys) => body && Object.keys(body).sort().join() === [...keys].sort().join();

function writeProof(id, scenario, csrfOk, rawBytes) {
  if (!csrfOk) return [403, CSRF_FAILED];
  const body = parse(rawBytes);
  if (!KEYS(body, ['kind', 'upload_id', 'case_revision']) || body.kind !== 'pdf_copy') return [422, BODIES[422]];
  if (PROOF[scenario]) return [PROOF[scenario], BODIES[PROOF[scenario]]];
  if (scenario === 'pdrop0') return ['drop'];
  const c = state(id);
  uploads += 1;
  const proof = { evidence_id: 50 + uploads, kind: 'pdf_copy', name: 'upload.pdf', sha256: 'a'.repeat(64), note: null, download_url: `/api/v1/work/${id}/proofs/${50 + uploads}/download` };
  live[id] = { ...c, proofs: [...c.proofs, proof] };
  if (scenario === 'pdrop') return ['drop'];
  return [201, proof];
}

function writeObservation(id, scenario, csrfOk, rawBytes) {
  if (scenario === 'o403csrf' || !csrfOk) return [403, CSRF_FAILED];
  const body = parse(rawBytes);
  const c = state(id);
  if (!KEYS(body, ['expected_revision', 'case_revision', 'outcome', 'effect', 'proof_id', 'reason'])) return [422, BODIES[422]];
  if (OBSERVE[scenario] === 409) {
    live[id] = { ...c, revision: (c.revision ?? 0) + 2 };
    return [409, BODIES[409]];
  }
  if (OBSERVE[scenario]) return [OBSERVE[scenario], BODIES[OBSERVE[scenario]]];
  if (body.expected_revision !== c.revision) return [409, BODIES[409]];
  if (!(EFFECTS[id] ?? []).includes(body.effect?.job_id) || !c.proofs.some((p) => p.evidence_id === body.proof_id)) return [422, BODIES[422]];
  if (scenario === 'odrop0') return ['drop'];
  const record = { id: c.observations.length + 1, effect: body.effect, outcome: body.outcome, proof_id: body.proof_id, reason: body.reason, recorded_at: NOW };
  // recording does not change the item's state; the revision moves on
  live[id] = { ...c, revision: c.revision + 1, observations: [...c.observations, record] };
  if (scenario === 'odrop') return ['drop'];
  return [201, record];
}

/** One read or write of an uncertain-send item. */
export function observationLive({ method, url, scenario, csrfOk, persona, rawBytes }) {
  const found = OBSERVATION_PATH.exec(url.pathname);
  const id = Number(found[1]);
  const part = found[2] ?? '';
  if (persona === 'none') return [404, BODIES[404]];
  if (method === 'post') {
    if (part === '/proofs') return writeProof(id, scenario, csrfOk, rawBytes);
    if (part === '/delivery-observations') return writeObservation(id, scenario, csrfOk, rawBytes);
    if (part === '/actions') {
      const c = state(id);
      if (!csrfOk) return [403, CSRF_FAILED];
      live[id] = { ...c, revision: c.revision + 1 };
      return [202, { work_id: id, state: 'awaiting_reconciliation', revision: c.revision + 1 }];
    }
    return [405, { code: 'method_not_allowed', message: 'Not allowed.' }];
  }
  if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Not allowed.' }];
  const c = state(id);
  if (part === '') return [200, item(id)];
  if (part === '/tracking') return [200, tracking(id)];
  if (part === '/history') return [200, { items: [], as_of: NOW, next_before: null }];
  if (part === '/proofs') return scenario === 'plist' ? [500, BODIES[500]] : [200, { items: c.proofs, case_revision: START.case_revision }];
  if (part === '/delivery-observations') return scenario === 'olist' ? [500, BODIES[500]] : [200, { items: c.observations.slice(-25) }];
  return [404, BODIES[404]];
}
