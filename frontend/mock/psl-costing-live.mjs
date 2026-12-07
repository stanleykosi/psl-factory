// 6 Dec 2026: the Costing line in PSL's way of working in the live shapes of contract 1.67.x: GET /work/{id} (line commercial/v1) and its four
// panels (project-rates, proposal-discount, sow, commercial-decisions), with the stations and the next step the SOW read now carries.
// Integer ids 4720 to 4723 only; every other id falls through. Sample data; no business rules, no real amounts. Reads only (and Tola's draft): any other write answers 409.
// 4720 at Scope, the PM's turn; 4721 at Approvals, the PMO Lead's turn; 4722 at Approvals, waiting for someone else (a viewer with no action);
// 4723 at Estimates, the PM's turn, with the background work paused; its draft endpoint answers Tola's estimate proposal (6 Dec 2026).
import { workLive } from './work-live.mjs';

export const PSL_COSTING_PATH = /^\/api\/v1\/work\/(472[0-3])(\/project-rates|\/proposal-discount|\/sow\/draft|\/sow|\/commercial-decisions)?$/;

const NOW = '2026-12-06T09:00:00Z';
const caseOf = (id) => `00000000-0000-4000-8000-00000000${id}`;
const BODY_404 = { code: 'not_found', message: 'This record is unavailable.' };
const BODY_409 = { code: 'stale_revision', message: 'Someone changed this since you opened it.' };

const KEYS = [
  ['scope', 'Scope'],
  ['estimates', 'Estimates'],
  ['costing', 'Costing'],
  ['split', 'Price & billing split'],
  ['approvals', 'Approvals'],
  ['sow', 'SOW'],
  ['review', 'SOW review'],
  ['signs', 'Client signs'],
];
const stations = (current) => {
  const at = KEYS.findIndex(([key]) => key === current);
  return KEYS.map(([key, label], i) => ({ key, label, status: i < at ? 'done' : i === at ? 'current' : 'todo' }));
};
const T = (title) => ({ title, description: `${title}: what the client receives.` });
const BY = { recorded_by: 'Ada Obi', recorded_at: '2026-12-05T09:00:00Z' };
const SCOPE = { id: 3, ...BY, design_deliverables: [T('Brand and UX')], development_deliverables: [T('Learning app')], modules: [T('Learning'), T('Payments')], out_of_scope: ['Native apps'], source_ids: [], drafted_by_agent: true };
const RUNNING = { infrastructure: '0', qa_operations: '0', ai: '0', third_party_apis: '0', security_testing: '0', maintenance: '0' };
const ESTIMATES = {
  id: 5, ...BY, for_current_scope: true, milestones_drafted_by_agent: false, confirmed_by: 'Ada Obi', confirmed_at: '2026-12-05T09:00:00Z', indicative_weeks: 20,
  roles: [{ role_key: 'pm_ba', role: 'PM / BA', people: 1, days_each: '100', total_days: '100', reason: 'Runs the project from kickoff to go-live', proposed_by: 'tola', proof_evidence_id: null, rfp_contribution_id: null, source_party: null }],
  running_costs: RUNNING,
  milestones: [{ name: 'Design', start_week: 1, end_week: 3 }, { name: 'Build', start_week: 3, end_week: 12 }],
};
const SPLIT = { id: 6, ...BY, billing_stages: [{ name: 'Upfront', percent: '30', trigger: 'Before commencement' }, { name: 'Before UAT', percent: '40', trigger: 'Before User Acceptance Testing (UAT)' }, { name: 'Go-live', percent: '30', trigger: 'Upon go-live' }] };

const sow = (patch) => ({
  expected_revision: 9, case_revision: 89, path: 'direct', path_label: 'Direct proposal', psl_layout: true, waiting: null,
  can_record: false, record_reason: 'Only the project’s PM records the scope, estimates, billing split and SOW overview.',
  scope: null, estimates: null, roles: [{ key: 'pm_ba', name: 'PM / BA' }, { key: 'developer', name: 'Developer' }, { key: 'qa', name: 'QA' }], roles_problem: null, working_days: 20,
  running_cost_labels: [{ key: 'infrastructure', label: 'Cloud infrastructure and hosting' }, { key: 'qa_operations', label: 'QA running cost' }, { key: 'ai', label: 'AI cost' }],
  proposal_id: null, proposal_number: null, total: null, proposal_reason: 'No proposal is ready yet.', split: null, split_locked: false,
  overview: null, blockers: [], closure: null, sources: [], document_version_id: null, pdf_url: null, bid: null, can_prepare_bid_price: false, bid_document: null,
  stations: [], current_station: null, next_step: null, ...patch,
});
const atScope = sow({
  can_record: true, record_reason: null, waiting: 'Scope: waiting for the PM to confirm the deliverables, core modules and what is out of scope (Tola can propose them from the bid and the requirements).',
  stations: stations('scope'), current_station: 'scope',
  next_step: { text: 'Ask Tola to propose the scope, then check and confirm it.', for_you: true, target: 'scope', button: 'Go to the scope' },
});
const atEstimates = sow({
  can_record: true, record_reason: null, scope: SCOPE, stations: stations('estimates'), current_station: 'estimates',
  next_step: { text: 'Ask Tola to propose the estimate, adjust people and days, then confirm it', for_you: true, target: 'estimates', button: 'Go to the estimates' },
});
const atApprovals = (next) => sow({
  scope: SCOPE, estimates: ESTIMATES, split: SPLIT, proposal_id: 2, proposal_number: 1, total: '₦20,790,000', proposal_reason: null, split_locked: true,
  stations: stations('approvals'), current_station: 'approvals', next_step: next,
});
const PM = { role: 'PM', status: 'approved', by: 'Ada Obi', at: '2026-12-05T15:00:00Z', can_decide: false };
const decisions = (can) => ({
  expected_revision: 9, case_revision: 89, proposal_number: 1, verdicts: ['approve', 'return', 'reject'], document_version_id: null, can_review_document: false,
  approvals: [PM, { role: 'PMO Lead', status: 'waiting', by: null, at: null, can_decide: can }, { role: 'Finance', status: 'not_yet', by: null, at: null, can_decide: false }, { role: 'CEO', status: 'not_yet', by: null, at: null, can_decide: false }],
});
const rates = {
  expected_revision: 9, case_revision: 89, rates_visible: true, currency: 'NGN', working_days: 22, rate_unit: 'month', history: [], fixed: false, can_request: false, request_reason: null, note: null,
  roles: [{ key: 'pm_ba', name: 'PM / BA', card_monthly: '2200000.00', project_monthly: '2200000.00', differs: false, in_force: null, waiting: null }],
};
const discount = {
  expected_revision: 9, case_revision: 89, proposal_id: null, proposal_number: null, figures_visible: false, standard: null, discount: null,
  below_floor: { status: 'not_needed', by: null, at: null, note: 'The discount is not below the floor.', can_approve: false }, hold: null, can_record: false, record_reason: null,
};

// Tola's proposal for the Estimates form: rows for rate-card roles with a reason each, and only the running cost the scope clearly needs.
const ESTIMATE_DRAFT = {
  roles: [
    { role_key: 'pm_ba', people: 1, days_each: '60', reason: 'One PM / BA from kickoff to go-live' },
    { role_key: 'developer', people: 2, days_each: '45', reason: 'Two developers for the learning and payments modules' },
    { role_key: 'qa', people: 1, days_each: '25.5', reason: 'Testing the two modules before UAT' },
  ],
  running_costs: { infrastructure: '250000', qa_operations: '', ai: '' },
  source_ids: [], drafted_by_agent: true,
};

const START = {
  4720: { sow: atScope, decisions: decisions(false), progress: { status: 'running', updated_at: NOW } },
  4721: { sow: atApprovals({ text: 'Your approval is needed: check the price and billing split, then approve, return or refuse.', for_you: true, target: 'approvals', button: 'Go to the approval' }), decisions: decisions(true), progress: null },
  4722: { sow: atApprovals({ text: 'Waiting for the PMO Lead to approve the price and billing split.', for_you: false, target: null, button: null }), decisions: decisions(false), progress: null },
  4723: { sow: atEstimates, decisions: decisions(false), progress: { status: 'paused', updated_at: NOW } },
};

const item = (id, progress) => {
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4101'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  return {
    ...template,
    id,
    case_id: caseOf(id),
    title: 'Costing and commercial submission',
    line: 'commercial/v1',
    state: 'waiting',
    status_label: 'Waiting',
    reference: 'Costing: Anchoria',
    output_url: null,
    tracking_url: null,
    agent: null,
    verified_at: null,
    updated_at: NOW,
    api_url: `/api/v1/work/${id}`,
    revision: 9,
    case_revision: 89,
    next_step: 'Continue eligible work or wait for the current owner',
    blocker: '',
    tasks: [],
    actions: ['background'],
    available_control: ['resume', 'cancel'],
    progress,
    panels: ['project-rates', 'proposal-discount', 'sow', 'commercial-decisions'].map((key) => ({ key, url: `/api/v1/work/${id}/${key}`, contract_path: `/api/v1/work/{work_id}/${key}` })),
  };
};

/** One read of the Costing line in PSL's layout. Writes are not served here. */
export function pslCostingLive({ method, url, persona }) {
  const found = PSL_COSTING_PATH.exec(url.pathname);
  const id = Number(found[1]);
  if (persona === 'none') return [404, BODY_404];
  if (found[2] === '/sow/draft' && method === 'post' && id === 4723) return [200, { kind: 'estimates', draft: ESTIMATE_DRAFT, sources: [] }];
  if (method !== 'get') return [409, BODY_409];
  const start = START[id];
  switch (found[2]) {
    case undefined: return [200, item(id, start.progress)];
    case '/sow': return [200, start.sow];
    case '/commercial-decisions': return [200, start.decisions];
    case '/project-rates': return [200, rates];
    default: return [200, discount];
  }
}
