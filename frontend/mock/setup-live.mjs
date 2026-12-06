// F-74: Setup (rules, delegation, templates) in the live shapes of contract 1.24.0: GET /setup/scopes, /setup/primary-roles,
// /setup/{case}/rules, /delegations, /delegations/options, /delegations/drafts, /decision-proofs, /policy-configurations (and its
// /{id}/review), and /projects/{case}/templates (and /replacements). Workspace ids end in 7301 to 7303 (7301 Alpha Rollout, 7302 Beta Pilot,
// 7303 Gamma Launch). The server turns a project UUID into its P-nnnn form before routing, so the templates route is matched in both forms.
// Sample data; no business rules. A person with the persona none sees nothing to set up.
// Variant cookie psl_mock_setup: default | two (a second company) | nopolicy (a company with no settings) | nocompany (workspaces only) | readonly (the company's workspace cannot be configured) | empty.
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): a status number answers every route here with it; w403, w403csrf, w409,
// w413, w422, w429, w503, w500 answer only the writes; wdrop (the write ran, the answer is lost) and wdrop0 (nothing ran).

export const SETUP_LIVE_PATH = /^\/api\/v1\/(?:setup\/(?:scopes|primary-roles|(?:00000000-0000-4000-8000-00000000)(73\d\d)\/(?:rules|delegations|delegations\/options|delegations\/drafts|decision-proofs|policy-configurations|policy-configurations\/(\d+)\/review))|projects\/(?:00000000-0000-4000-8000-00000000|P-)(73\d\d)\/templates(?:\/replacements)?)$/;

const NOW = '2026-11-26T09:00:00Z';
const caseOf = (n) => `00000000-0000-4000-8000-00000000${n}`;
const BODIES = {
  400: { code: 'bad_request', message: 'We could not read that request.' },
  401: { code: 'not_signed_in', message: 'Sign in to continue.' },
  403: { code: 'forbidden', message: 'Your role does not allow this.' },
  404: { code: 'not_found', message: 'This record is unavailable.' },
  409: { code: 'conflict', message: 'The workspace changed. Reload and try again.' },
  422: { code: 'invalid_input', message: 'Check the delegation fields.', fields: [{ name: 'delegate', message: 'Choose a different person.' }] },
  429: { code: 'rate_limited', message: 'Too many requests.' },
  503: { code: 'unavailable', message: 'A dependency is unavailable.' },
};
const CSRF_FAILED = { code: 'csrf_failed', message: 'Your session check failed. Reload and try again.' };
const SCENARIO = {
  w403: [403, { code: 'forbidden', message: 'A separate reviewer must do this.' }],
  w403csrf: [403, CSRF_FAILED],
  w409: [409, BODIES[409]],
  w422: [422, BODIES[422]],
  w413: [413, { code: 'too_large', message: 'That is too large.' }],
  w429: [429, BODIES[429]],
  w503: [503, BODIES[503]],
  w500: [500, { code: 'server_error', message: 'Something broke.' }],
};

const workspace = (n, organisation, name, canConfigure) => ({
  case_id: caseOf(n),
  organisation,
  name,
  revision: 10,
  can_configure: canConfigure,
  rules_url: `/api/v1/setup/${caseOf(n)}/rules`,
  policy_scopes_url: `/api/v1/setup/${caseOf(n)}/policy-scopes`,
});
const policy = (n, organisation, id) => ({ organisation, component: 'D05.decision_action_matrix', case_id: caseOf(n), configuration_id: id, scope_id: id + 1, policy_scopes_url: `/api/v1/setup/${caseOf(n)}/policy-scopes` });
const ALPHA = workspace(7301, 'PSL Nigeria', 'Alpha Rollout', true);
const BETA = workspace(7302, 'PSL Nigeria', 'Beta Pilot', false);
const GAMMA = workspace(7303, 'PSL Ghana', 'Gamma Launch', true);

// 5 Dec 2026: each company's home workspace, where its templates are kept once (Setup, Templates).
const home = (n, organisation) => ({ organisation, case_id: caseOf(n) });
const VARIANTS = {
  default: { organisations: ['PSL Nigeria'], workspaces: [ALPHA, BETA], organisation_policies: [policy(7301, 'PSL Nigeria', 500)], organisation_homes: [home(7301, 'PSL Nigeria')] },
  two: { organisations: ['PSL Nigeria', 'PSL Ghana'], workspaces: [ALPHA, BETA, GAMMA], organisation_policies: [policy(7301, 'PSL Nigeria', 500), policy(7303, 'PSL Ghana', 510)], organisation_homes: [home(7301, 'PSL Nigeria'), home(7303, 'PSL Ghana')] },
  nopolicy: { organisations: ['PSL Nigeria'], workspaces: [ALPHA, BETA], organisation_policies: [] },
  readonly: { organisations: ['PSL Nigeria'], workspaces: [{ ...ALPHA, can_configure: false }, BETA], organisation_policies: [policy(7301, 'PSL Nigeria', 500)], organisation_homes: [home(7301, 'PSL Nigeria')] },
  nocompany: { organisations: [], workspaces: [ALPHA, BETA], organisation_policies: [] },
  empty: { organisations: [], workspaces: [], organisation_policies: [] },
};

const rule = (label, area, component, status, patch = {}) => ({ label, area, component, status, version: null, value: null, details: [], roles: [], url: null, ...patch });
const RULES = [
  rule('Who may decide each action', 'All lines', 'D05.decision_action_matrix', 'ACTIVE', { version: 3, roles: ['finance_lead', 'pmo_lead', 'unmatched_role'], details: ['Applies to every line'] }),
  rule('Who holds each role', 'All lines', 'D05.role_principal_assignments', 'ACTIVE', { version: 1, value: 'Assigned by the Admin' }),
  rule('Costing rule', 'Pre-sale', 'P14-Q01.commercial_costing_rule_oracle', 'MISSING', { url: '/setup/costing-rule' }),
  rule('Short-paid invoice review', 'Finance', 'OPS.invoice_short_payment_review', 'UNKNOWN'),
  rule('Hypercare criteria', 'Delivery', 'D11.hypercare_criteria_ref', 'ACTIVE', { version: 2, value: 'Stable for 14 days' }),
  rule('Template storage and retention', 'Delivery', 'D11.template_storage_retention_rules', 'UNAVAILABLE'),
  rule('Stage terms', 'Finance', 'D12.stage_terms', 'ACTIVE', { version: 4, value: '30 / 40 / 30', details: ['Applies to new statements of work'] }),
  rule('Bid cost adjustments', 'Pre-sale', 'OPS.bid_cost_adjustments', 'MISSING'),
  rule('Payment reminder schedule', 'Finance', 'OPS.payment_reminders', 'INVALID', { version: 1 }),
  rule('Escalation window', 'Delivery', 'D07.escalation_window', 'ACTIVE', { version: 1, value: '2 working days' }),
];
const ROLES = [
  { key: 'finance_lead', name: 'Finance Lead', description: '', functions: ['finance'], definition_id: null },
  { key: 'pmo_lead', name: 'Head of PMO', description: '', functions: ['delivery'], definition_id: null },
];

const PEOPLE = [{ id: 11, label: 'Ada Okafor' }, { id: 12, label: 'Tunde Bello' }, { id: 13, label: 'Chidi Eze' }];
const baseDelegations = () => [
  { role: 'Finance lead', principal_id: 11, delegate_id: 12, principal: 'Ada Okafor', delegate: null, valid_from: '2026-12-01T00:00:00+01:00', valid_until: '2026-12-08T23:59:59+01:00', reason: 'Leave cover', status: 'scheduled' },
  { role: 'Head of PMO', principal_id: 13, delegate_id: 11, principal: 'Chidi Eze', delegate: 'Ada Okafor', valid_from: '2026-11-20T00:00:00+01:00', valid_until: '2026-11-30T23:59:59+01:00', reason: null, status: 'current_window' },
];
const baseVersions = () => [
  { id: 501, component: 'D05.decision_action_matrix', version: 3, state_id: 11, state: 'draft', actions: ['validated'] },
  { id: 500, component: 'D05.decision_action_matrix', version: 2, state_id: 9, state: 'active', actions: ['revoked'] },
];
const baseTemplates = () => [
  { id: 301, name: 'Minutes of meeting', version: 2, download_url: '/api/v1/projects/x/templates/301/download', document_type: 'minutes', registered_by: 'Ada Okafor', registered_at: '2026-11-20T10:00:00Z', sample: false },
  { id: 302, name: 'Weekly status report', version: 1, download_url: null, document_type: 'status_report', registered_by: 'Tunde Bello', registered_at: '2026-11-18T08:30:00Z', sample: true },
];

let replacements;
let delegations;
let versions;
let templates;
let drafts;
let caseRevision;
let counter;
export function resetSetupLive() {
  delegations = baseDelegations();
  versions = baseVersions();
  templates = baseTemplates();
  drafts = new Map();
  replacements = [];
  caseRevision = 11;
  counter = 0;
}
resetSetupLive();

const NEXT = { validated: ['validated', ['active']], active: ['active', ['revoked']], revoked: ['revoked', []] };

const send = (status, body) => [status, body];
const json = (rawBytes) => {
  try {
    const body = JSON.parse(rawBytes?.toString('utf8') ?? '');
    return body && typeof body === 'object' && !Array.isArray(body) ? body : null;
  } catch {
    return null;
  }
};
const invalid = (field, message) => send(422, { code: 'invalid_input', message: 'Check the fields.', fields: [{ name: field, message }] });
const int = (v) => Number.isInteger(v) && v >= 1;

function templatePage(n, cursor) {
  if (n === 7302) return send(404, BODIES[404]);
  const first = cursor !== 't2';
  return send(200, {
    revision: caseRevision,
    can_upload: n !== 7303,
    cursor: first ? 't2' : null,
    items: first ? templates.slice(0, 1) : templates.slice(1),
    proofs: [{ id: 41, kind: 'policy_decision', version: 1 }],
  });
}

function write(route, n, rawBytes, scenario, url) {
  if (scenario === 'wdrop0') return ['drop'];
  const forced = SCENARIO[scenario];
  if (forced) return send(...forced);
  const done = (reply) => (scenario === 'wdrop' ? ['drop'] : reply);
  if (route === 'review') {
    const b = json(rawBytes);
    const transition = b?.transition;
    if (!b || !int(b.case_revision) || !int(b.state_id) || !Object.hasOwn(NEXT, transition)) return send(400, BODIES[400]);
    const found = versions.find((v) => v.id === Number(url.pathname.split('/')[6]));
    if (!found) return send(404, BODIES[404]);
    if (b.state_id !== found.state_id || !found.actions.includes(transition)) return send(409, { code: 'conflict', message: 'This version changed. Reload and try again.' });
    [found.state, found.actions] = NEXT[transition];
    found.state_id += 100;
    caseRevision += 1;
    return done(send(200, found));
  }
  if (route === 'decision-proofs') {
    const b = json(rawBytes);
    if (!b || b.checked !== true || !int(b.upload_id) || !int(b.revision)) return send(400, BODIES[400]);
    if (typeof b.decision_reference !== 'string' || b.decision_reference.trim() === '' || b.decision_reference.length > 160) return invalid('decision_reference', 'Enter the decision reference.');
    caseRevision = 12;
    return done(send(201, { id: 41, revision: caseRevision }));
  }
  if (route === 'delegations/drafts') {
    const b = json(rawBytes);
    const keys = ['revision', 'source_configuration', 'submission_key', 'role', 'principal', 'delegate', 'starts', 'ends', 'effective', 'evidence'];
    if (!b || !keys.every((k) => k in b) || !int(b.revision) || !int(b.principal) || !int(b.delegate) || !int(b.evidence)) return send(400, BODIES[400]);
    if (b.principal === b.delegate) return invalid('delegate', 'Choose a different person.');
    if (drafts.has(b.submission_key)) return send(201, drafts.get(b.submission_key));
    counter += 1;
    const reply = { configuration_id: 700 + counter, version: 4, revision: caseRevision + 1 };
    drafts.set(b.submission_key, reply);
    caseRevision = reply.revision;
    versions.unshift({ id: reply.configuration_id, component: 'D05.delegations', version: 4, state_id: 200 + counter, state: 'draft', actions: ['validated'] });
    return done(send(201, reply));
  }
  // template replacement: a multipart body; the field names are read from its text
  const text = rawBytes?.toString('latin1') ?? '';
  const missing = ['previous', 'proof', 'revision', 'request_key', 'file'].find((f) => !text.includes(`name="${f}"`));
  if (missing) return send(400, BODIES[400]);
  const part = (name) => new RegExp(`name="${name}"\\r\\n\\r\\n([^\\r]*)`).exec(text)?.[1];
  replacements.push({ previous: part('previous'), proof: part('proof'), revision: part('revision'), request_key: part('request_key'), file: /name="file"; filename="([^"]*)"/.exec(text)?.[1] });
  const previous = Number(/name="previous"\r\n\r\n(\d+)/.exec(text)?.[1]);
  const row = templates.find((t) => t.id === previous);
  if (!row) return invalid('previous', 'Choose a current template.');
  row.version += 1;
  row.registered_at = NOW;
  row.sample = false;
  caseRevision += 1;
  return done(send(200, { template_id: row.id, version: row.version, django_url: `/templates/${row.id}/` }));
}

/** The multipart fields the mock read from each template replacement (a browser cannot read a streamed multipart body back). */
export const setupLiveReplacements = () => replacements;

export function setupLive({ method, url, scenario, csrfOk, persona, rawBytes, cookies = {} }) {
  const match = SETUP_LIVE_PATH.exec(url.pathname);
  const status = Number(scenario);
  if (BODIES[status]) return send(status, BODIES[status]);
  const path = url.pathname;
  const n = Number(match?.[1] ?? match?.[3]);
  if (method === 'post') {
    if (scenario === 'csrf_failed' || !csrfOk) return send(403, CSRF_FAILED);
    if (persona === 'none') return send(404, BODIES[404]);
    if (n === 7302) return send(404, BODIES[404]);
    const route = path.endsWith('/review') ? 'review' : path.endsWith('/decision-proofs') ? 'decision-proofs' : path.endsWith('/drafts') ? 'delegations/drafts' : 'replacements';
    return write(route, n, rawBytes, scenario, url);
  }
  if (method !== 'get') return send(404, BODIES[404]);
  if (scenario === 'csrf_failed') return send(403, CSRF_FAILED);
  if (path === '/api/v1/setup/scopes') {
    const variant = persona === 'none' ? VARIANTS.empty : (VARIANTS[cookies.psl_mock_setup] ?? VARIANTS.default);
    return send(200, { ...variant, next_page: null, organisation_policies_limited: cookies.psl_mock_setup === 'limited' });
  }
  if (path === '/api/v1/setup/primary-roles') return send(200, { roles: ROLES });
  if (persona === 'none' || n === 7302) return send(404, BODIES[404]);
  if (path.endsWith('/templates')) return templatePage(n, url.searchParams.get('templates'));
  if (path.endsWith('/rules')) return send(200, { revision: caseRevision, as_of: NOW, items: RULES });
  if (path.endsWith('/delegations/options')) {
    const role = url.searchParams.get('role');
    if (role && !['Finance lead', 'Head of PMO'].includes(role)) return invalid('role', 'Choose a currently assigned role.');
    return send(200, { revision: caseRevision, source_configuration: 600, roles: ['Finance lead', 'Head of PMO'], people: role ? PEOPLE : [], proofs: role ? [{ id: 41, version: 1 }] : [], limited: cookies.psl_mock_setup === 'limited' });
  }
  if (path.endsWith('/delegations')) return send(200, { items: delegations, as_of: NOW, configuration_id: 600, django_url: '/setup/delegations/' });
  const component = url.searchParams.get('component');
  const items = component ? versions.filter((v) => v.component === component) : versions;
  return send(200, { case_revision: caseRevision, items, next_page: null });
}
