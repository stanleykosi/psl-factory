// F-69: the emergency change line (SCR-50) in the live shapes of contract 1.26.x: GET /work/{id}, GET /work/{id}/history,
// GET and POST /work/{id}/emergency, POST /work/{id}/reviews and the outcome follow-ups (GET and POST). Integer ids 8001 to 8009
// only; every other id falls through. Sample data; no business rules.
// 8001 refused; 8002 record the outcome; 8003 review the outcome; 8004 retrospective (follow-ups can be managed); 8005 report drafted;
// 8006 report received; 8007 waiting to authorise; 8008 retrospective, follow-up list 403; 8009 the first write answers 409.
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): a status number answers every route here with it; w403, w403csrf,
// w409, w422, w429, w503, w500 answer only the writes; wdrop (the write ran, the answer is lost) and wdrop0 (nothing ran).
import { workLive } from './work-live.mjs';

export const EMERGENCY_PATH = /^\/api\/v1\/(?:work\/(800[1-9])(\/history|\/emergency\/report\.pdf|\/emergency|\/reviews|\/tracking)?|projects\/00000000-0000-4000-8000-00000000800([1-9])\/emergency-outcomes\/9\/followups)$/;

const NOW = '2026-11-28T09:00:00Z';
const caseOf = (id) => `00000000-0000-4000-8000-00000000${id}`;
const BODIES = {
  400: { code: 'bad_request', message: 'We could not read that request.' },
  401: { code: 'not_signed_in', message: 'Sign in to continue.' },
  403: { code: 'forbidden', message: 'Your role does not allow this.' },
  404: { code: 'not_found', message: 'This record is unavailable.' },
  409: {
    code: 'stale_version',
    message: 'Someone changed this since you opened it.',
  },
  422: {
    code: 'invalid',
    message: 'The request was not accepted.',
    fields: [{ name: 'note', message: 'A note is needed.' }],
  },
  429: { code: 'rate_limited', message: 'Too many requests.' },
  503: { code: 'unavailable', message: 'A dependency is unavailable.' },
};
const CSRF_FAILED = {
  code: 'csrf_failed',
  message: 'Your session check failed. Reload and try again.',
};
const SCENARIO = {
  w403: [403, { code: 'forbidden', message: 'Only the CTO can do this.' }],
  w403csrf: [403, CSRF_FAILED],
  w409: [409, BODIES[409]],
  w422: [422, BODIES[422]],
  w429: [429, BODIES[429]],
  w503: [503, BODIES[503]],
  w500: [500, { code: 'server_error', message: 'Something broke.' }],
};

const proof = (id, kind) => ({ id, version: 1, kind });
const BASE = {
  profile_id: 31,
  change_version_id: 5,
  incident_id: 12,
  critical_production: true,
  p1: null,
  stage: 'implementation',
  finding: 'The change is authorised and waiting to be implemented.',
  actions: [],
  options: [],
  decisions: [],
  authorization_id: null,
  recorded_authorizations: [],
  outcome_id: null,
  recorded_outcomes: [],
  outcome_impact: null,
  module: 'Driver app positions',
  plan: 'Roll back release 1.4.2 of the driver app service and restart the positions service.',
  incident: 'Position updates from the vehicles began to fail after release 1.4.2.',
  implemented_at: null,
  outcome_note: null,
  report: null,
  authorization_history: [],
  outcome_history: [],
  document_version_id: null,
  review_verdicts: [],
  receipt_ids: [],
  evidence: [],
};
const AUTH = [{ id: 7, by: 'Segun Okoro', at: '2026-11-13T08:05:00+01:00' }];
const OUT = [{ id: 9, by: 'Tunde Bello', at: '2026-11-13T08:30:00+01:00' }];
const DONE = { implemented_at: '2026-11-13T07:40:00+01:00', outcome_note: 'Rolled back 1.4.2 and restarted the positions service once.' };
const REPORT = {
  title: 'Emergency retrospective: EMG-0007',
  pdf_url: '/api/v1/work/8005/emergency/report.pdf',
  sections: [
    { heading: 'executive_summary', text: 'Emergency EMG-0007: the driver app release was rolled back.' },
    { heading: 'status', text: 'Both retrospective decisions are recorded.' },
    { heading: 'next_steps', text: 'Test position messages against the old app version before every release.' },
  ],
};
const APPROVED = [{ id: 1, role: 'CTO', authority_role: 'CTO', verdict: 'approve' }];
const FOLLOWUPS = {
  revision: 3,
  outcome_id: 9,
  can_manage: true,
  records: [],
  evidence: [proof(81, 'emergency_decision')],
  next_page: null,
};

const START = {
  8001: {
    read: {
      stage: 'refused',
      finding: 'Raise a new emergency change if this is still needed.',
      decisions: [{ id: 1, role: 'CTO', authority_role: 'CTO', verdict: 'reject' }],
    },
  },
  8002: {
    read: {
      actions: ['capture_outcome'],
      decisions: APPROVED,
      authorization_history: AUTH,
      evidence: [proof(51, 'change_implementation'), proof(52, 'post_implementation_review')],
    },
  },
  8003: {
    read: {
      stage: 'retrospective',
      actions: ['record_review'],
      decisions: APPROVED,
      authorization_history: AUTH,
      outcome_id: 9,
      ...DONE,
      outcome_history: OUT,
      outcome_impact: { customers_affected: null, side_effects: null },
      evidence: [proof(61, 'post_implementation_review')],
    },
  },
  8004: {
    followups: { ...FOLLOWUPS },
    read: {
      stage: 'retrospective',
      actions: ['retrospective_decision'],
      decisions: APPROVED,
      authorization_history: AUTH,
      outcome_id: 9,
      ...DONE,
      outcome_history: OUT,
      outcome_impact: { customers_affected: 0, side_effects: 'None found' },
      evidence: [proof(71, 'emergency_decision')],
    },
  },
  8005: {
    followups: { ...FOLLOWUPS, can_manage: false },
    read: {
      stage: 'report',
      decisions: APPROVED,
      outcome_id: 9,
      ...DONE,
      outcome_history: OUT,
      outcome_impact: {
        customers_affected: 3,
        side_effects: 'One slow report',
      },
      document_version_id: 77,
      report: REPORT,
    },
  },
  8006: {
    followups: { ...FOLLOWUPS, can_manage: false },
    read: {
      stage: 'complete',
      decisions: APPROVED,
      outcome_id: 9,
      ...DONE,
      outcome_history: OUT,
      outcome_impact: {
        customers_affected: 3,
        side_effects: 'One slow report',
      },
      document_version_id: 77,
      report: REPORT,
      review_verdicts: ['approve'],
      receipt_ids: [31, 32],
    },
  },
  8007: {
    read: {
      stage: 'preauthorization',
      finding: 'The CTO approved; authorise the change to start.',
      actions: ['authorize'],
      decisions: APPROVED,
    },
  },
  8008: {
    followups: 403,
    read: {
      stage: 'retrospective',
      actions: ['retrospective_decision'],
      decisions: APPROVED,
      authorization_history: AUTH,
      outcome_id: 9,
      ...DONE,
      outcome_history: OUT,
      outcome_impact: { customers_affected: 0, side_effects: 'None found' },
      evidence: [proof(71, 'emergency_decision')],
    },
  },
  8009: {
    stale: true,
    read: {
      actions: ['capture_outcome'],
      decisions: APPROVED,
      authorization_history: AUTH,
      evidence: [proof(51, 'change_implementation')],
    },
  },
};

let live = {};
export const resetEmergencyLive = () => {
  live = {};
};
const current = (id) =>
  live[id] ?? {
    revision: 8,
    caseRevision: 41,
    stale: START[id].stale === true,
    followups: START[id].followups ?? null,
    read: { ...BASE, ...START[id].read },
  };
const stateOf = (r) =>
  r.stage === 'complete' ? ['verified', 'Verified'] : r.stage === 'refused' ? ['action_needed', 'Action needed'] : r.actions.length ? ['action_needed', 'Action needed'] : ['waiting', 'Waiting'];

const item = (id) => {
  const c = current(id);
  const [state, label] = stateOf(c.read);
  const [, template] = workLive({
    method: 'get',
    url: new URL('http://mock/api/v1/work/4101'),
    scenario: undefined,
    csrfOk: true,
    persona: 'finance_lead',
  });
  return {
    ...template,
    id,
    case_id: caseOf(id),
    title: 'Emergency change for Lagoon Health',
    line: 'pmo-emergency/v1',
    state,
    status_label: label,
    reference: 'EMG-0007',
    output_url: null,
    tracking_url: `/api/v1/work/${id}/tracking`,
    agent: null,
    verified_at: state === 'verified' ? '2026-11-27T10:20:00Z' : null,
    updated_at: `${NOW.slice(0, 17)}${String(c.revision).padStart(2, '0')}Z`,
    django_url: `/work/${id}/`,
    api_url: `/api/v1/work/${id}`,
    revision: c.revision,
    case_revision: c.caseRevision,
    actions: [],
    available_control: [],
    current_activity: null,
    tasks: [],
    panels: [
      {
        key: 'emergency',
        url: `/api/v1/work/${id}/emergency`,
        contract_path: '/api/v1/work/{work_id}/emergency',
      },
    ],
  };
};

const emergency = (id) => {
  const c = current(id);
  return {
    expected_revision: c.revision,
    case_revision: c.caseRevision,
    ...c.read,
    report: c.read.report && { ...c.read.report, pdf_url: `/api/v1/work/${id}/emergency/report.pdf` },
  };
};

/** The tracking read's stations as the server walks them (apps/workflows/line_stations.py): the first not done is current. */
function tracking(id) {
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4102/tracking'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  const r = current(id).read;
  const reviewed = r.stage === 'report' || r.stage === 'complete' || (r.stage === 'retrospective' && !r.actions.includes('record_review'));
  const done = {
    happened: true,
    preauth: ['implementation', 'retrospective', 'report', 'complete'].includes(r.stage),
    outcome: reviewed,
    retro: r.stage === 'report' || r.stage === 'complete',
    report: r.stage === 'complete',
  };
  let at = null;
  const stations = [['happened', 'What happened', 'Tola', true], ['preauth', 'Preauthorise', 'the Incident Lead, Engineering Lead or CTO', false], ['outcome', 'Outcome', 'the emergency authoriser, then the recorder and the reviewer', false], ['retro', 'Retrospective decision', 'the Product or Engineering Lead', false], ['report', 'Report', 'Tola, then the PMO Lead', false]].map(([key, label, role, agent]) => {
    let status;
    if (at === null && done[key] !== true) {
      at = key;
      status = 'current';
    } else status = at === null ? 'done' : 'todo';
    return { key, label, role, agent, status };
  });
  const mine = at !== null && r.actions.length > 0;
  const next = at === null ? { text: 'Done. Nothing more is needed on this line.', for_you: false, target: null, button: null } : mine ? { text: 'Decide on the emergency change.', for_you: true, target: 'emergency', button: 'Go to the decision' } : { text: 'Waiting for the next person to act.', for_you: false, target: null, button: null };
  return { ...template, work_id: id, line: { stations, current_station: at, closed: false, next_step: next } };
}

const int = (v) => Number.isInteger(v) && v >= 1;
const refused = (field) => [
  400,
  {
    code: 'bad_request',
    message: 'We could not read that request.',
    fields: [{ name: field, message: 'This field is missing or not accepted.' }],
  },
];
const invalid = (field, message) => [422, { code: 'invalid', message, fields: [{ name: field, message }] }];
const text = (v) => typeof v === 'string' && v.trim() !== '' && v.length <= 4000;
const KEYS = {
  authorize: ['action', 'expected_revision', 'case_revision', 'profile_id'],
  capture_outcome: ['action', 'expected_revision', 'case_revision', 'profile_id', 'evidence_id', 'note', 'implemented_at', 'customers_affected', 'side_effects'],
  record_review: ['action', 'expected_revision', 'case_revision', 'profile_id', 'evidence_id', 'note'],
  retrospective_decision: ['action', 'expected_revision', 'case_revision', 'profile_id', 'evidence_id', 'note', 'role', 'verdict'],
  reconcile_retrospective: ['action', 'expected_revision', 'case_revision', 'profile_id'],
  review: ['kind', 'expected_revision', 'case_revision', 'version_id', 'verdict', 'note'],
};

/** A problem with the body (a field name), or null: the contract's exact keys and types. */
function problem(kind, b) {
  if (!kind) return 'action';
  const keys = Object.keys(b);
  const optional = kind === 'capture_outcome' ? ['customers_affected', 'side_effects'] : [];
  const need = KEYS[kind].filter((k) => !optional.includes(k));
  const extra = keys.find((k) => !KEYS[kind].includes(k));
  if (extra) return extra;
  const missing = need.find((k) => !(k in b));
  if (missing) return missing;
  if (!int(b.expected_revision)) return 'expected_revision';
  if (!int(b.case_revision)) return 'case_revision';
  if (kind !== 'review' && b.profile_id !== 31) return 'profile_id';
  if (['capture_outcome', 'record_review', 'retrospective_decision'].includes(kind)) {
    if (!int(b.evidence_id)) return 'evidence_id';
    if (!text(b.note)) return 'note';
  }
  if (kind === 'capture_outcome') {
    if (Number.isNaN(Date.parse(b.implemented_at))) return 'implemented_at';
    if ('customers_affected' in b && b.customers_affected !== null && !(Number.isInteger(b.customers_affected) && b.customers_affected >= 0)) return 'customers_affected';
    if ('side_effects' in b && b.side_effects !== null && typeof b.side_effects !== 'string') return 'side_effects';
  }
  if (kind === 'retrospective_decision') {
    if (!['Product', 'Engineering Lead'].includes(b.role)) return 'role';
    if (!['approve', 'return'].includes(b.verdict)) return 'verdict';
  }
  if (kind === 'review') {
    if (b.kind !== 'document') return 'kind';
    if (!int(b.version_id)) return 'version_id';
    if (!['approve', 'return', 'reject'].includes(b.verdict)) return 'verdict';
    if (typeof b.note !== 'string' || b.note.length > 4000) return 'note';
  }
  return null;
}

function parse(rawBytes) {
  try {
    return JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return null;
  }
}

function write(id, route, scenario, csrfOk, rawBytes) {
  if (!csrfOk) return [403, CSRF_FAILED];
  const c = current(id);
  const body = parse(rawBytes);
  if (body === null) return [400, BODIES[400]];
  const kind = route === '/reviews' ? 'review' : body.action;
  const bad = problem(kind in KEYS ? kind : null, body);
  if (bad) return refused(bad);
  if (scenario === 'wdrop0') return ['drop'];
  if (SCENARIO[scenario]) return SCENARIO[scenario];
  if (c.stale) {
    live[id] = {
      ...c,
      stale: false,
      revision: c.revision + 1,
      caseRevision: c.caseRevision + 1,
    };
    return [409, BODIES[409]];
  }
  if (body.expected_revision !== c.revision || body.case_revision !== c.caseRevision) return [409, BODIES[409]];
  const r = c.read;
  const listed = (k) => r.evidence.some((p) => p.id === body.evidence_id && p.kind === k);
  const after = {
    ...c,
    revision: c.revision + 1,
    caseRevision: c.caseRevision + 1,
    read: { ...r },
  };
  const need = (action) => r.actions.includes(action);
  if (kind === 'authorize') {
    if (!need('authorize')) return [403, BODIES[403]];
    after.read = {
      ...r,
      stage: 'implementation',
      actions: ['capture_outcome'],
      authorization_history: [{ id: 7, by: 'Segun Okoro', at: NOW }],
      evidence: [proof(51, 'change_implementation')],
    };
  } else if (kind === 'capture_outcome') {
    if (!need('capture_outcome')) return [403, BODIES[403]];
    if (!listed('change_implementation')) return invalid('evidence_id', 'That proof is not the right kind.');
    if (Date.parse(body.implemented_at) > Date.now()) return invalid('implemented_at', 'That time is in the future.');
    after.read = {
      ...r,
      stage: 'retrospective',
      actions: ['record_review'],
      outcome_id: 9,
      implemented_at: body.implemented_at,
      outcome_note: body.note,
      outcome_history: OUT,
      outcome_impact: {
        customers_affected: body.customers_affected ?? null,
        side_effects: body.side_effects ?? null,
      },
      evidence: [proof(61, 'post_implementation_review')],
    };
  } else if (kind === 'record_review') {
    if (!need('record_review')) return [403, BODIES[403]];
    if (!listed('post_implementation_review')) return invalid('evidence_id', 'That proof is not the right kind.');
    after.read = {
      ...r,
      actions: ['retrospective_decision'],
      evidence: [proof(71, 'emergency_decision')],
    };
    after.followups = { ...FOLLOWUPS };
  } else if (kind === 'retrospective_decision') {
    if (!need('retrospective_decision')) return [403, BODIES[403]];
    if (!listed('emergency_decision')) return invalid('evidence_id', 'That proof is not the right kind.');
    const row = {
      id: 20 + after.revision,
      role: body.role,
      authority_role: body.role,
      verdict: body.verdict,
    };
    after.read = {
      ...r,
      decisions: [...r.decisions, row],
      ...(body.verdict === 'approve' ? { stage: 'report', actions: [], document_version_id: 77, report: REPORT } : {}),
    };
  } else if (kind === 'reconcile_retrospective') {
    if (!need('reconcile_retrospective')) return [403, BODIES[403]];
  } else if (kind === 'review') {
    if (r.stage !== 'report' || body.version_id !== r.document_version_id) return invalid('version_id', 'Review the exact current report.');
    if (body.verdict !== 'approve' && body.note.trim() === '') return invalid('note', 'A note is needed.');
    after.read = {
      ...r,
      review_verdicts: [body.verdict],
      ...(body.verdict === 'approve' ? { stage: 'complete', receipt_ids: [31, 32] } : {}),
    };
  }
  live[id] = after;
  if (scenario === 'wdrop') return ['drop'];
  return [
    route === '/reviews' ? 200 : 201,
    {
      work_id: id,
      state: stateOf(after.read)[0],
      revision: after.revision,
      ...(route === '/reviews' ? { review_id: 9500 + after.revision } : { record_id: 9500 + after.revision }),
    },
  ];
}

function followups(id, method, scenario, csrfOk, rawBytes) {
  const c = current(id);
  if (c.followups === 403) return [403, BODIES[403]];
  if (method === 'get') return [200, c.followups ?? FOLLOWUPS];
  if (!csrfOk) return [403, CSRF_FAILED];
  const body = parse(rawBytes);
  if (body === null || body.action !== 'create') return [400, BODIES[400]];
  if (SCENARIO[scenario]) return SCENARIO[scenario];
  const f = c.followups;
  if (!f?.can_manage) return [403, BODIES[403]];
  if (body.revision !== f.revision) return [409, BODIES[409]];
  const bad =
    ['reference', 'module', 'description', 'note'].find((k) => !text(body[k])) ??
    (['Normal', 'Standard'].includes(body.category) ? null : 'category') ??
    (int(body.evidence_id) ? null : 'evidence_id');
  if (bad) return invalid(bad, 'This field is not accepted.');
  const n = f.records.length + 1;
  live[id] = {
    ...c,
    followups: {
      ...f,
      revision: f.revision + 1,
      records: [
        ...f.records,
        {
          id: n,
          version_id: 600 + n,
          supersedes_id: null,
          closure_id: null,
          note: body.note,
        },
      ],
    },
  };
  return [201, { id: n, revision: f.revision + 1 }];
}

/** One emergency read or write. `scenario` is the cookie or header value. */
export function emergencyLive({ method, url, scenario, csrfOk, persona, rawBytes }) {
  const found = EMERGENCY_PATH.exec(url.pathname);
  const status = Number(scenario);
  if (BODIES[status]) return [status, BODIES[status]];
  if (persona === 'none') return [404, BODIES[404]];
  if (found[3]) return method === 'get' || method === 'post' ? followups(8000 + Number(found[3]), method, scenario, csrfOk, rawBytes) : [405, { code: 'method_not_allowed', message: 'Not allowed.' }];
  const id = Number(found[1]);
  const part = found[2] ?? '';
  if (method === 'post') return part === '/emergency' || part === '/reviews' ? write(id, part, scenario, csrfOk, rawBytes) : [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (part === '') return [200, item(id)];
  if (part === '/history') return [200, { items: [], as_of: NOW, next_before: null }];
  if (part === '/tracking') return [200, tracking(id)];
  if (part === '/emergency/report.pdf') return [404, BODIES[404]]; // the file is Django's; the page only links to it
  return [200, emergency(id)];
}
