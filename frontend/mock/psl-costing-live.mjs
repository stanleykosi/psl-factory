// 6 Dec 2026: the Costing line in PSL's way of working in the live shapes of contract 1.67.x: GET /work/{id} (line commercial/v1) and its four
// panels (project-rates, proposal-discount, sow, commercial-decisions), with the stations and the next step the SOW read now carries.
// Integer ids 4720 to 4729 only; every other id falls through. Sample data; no business rules, no real amounts. Reads only (and Tola's draft): any other write answers 409.
// 4720 at Scope, the PM's turn; 4721 at Approvals, the PMO Lead's turn; 4722 at Approvals, waiting for someone else (a viewer with no action);
// 4723 at Estimates, the PM's turn, with the background work paused; its draft endpoint answers Tola's estimate proposal (6 Dec 2026).
// 7 Dec 2026 (Live receipt): 4724 at Costing (automatic), 4725 at Price and billing split, 4726 at Bid outcome (RFP path), 4727 at SOW, 4728 at SOW review
// (the PMO Lead's turn), 4729 at Client signs: every station of the line, with the Harbourline sample figures the boards draw.
// 7 Dec 2026 (design engineer's review): 4732 mirrors live work 3 (estimates confirmed, costing not calculated, waiting for the plan and the
// two estimates); 4733 is calculating. Every item now also carries the commercial-response panel and the work's blocker, as the live API
// serves them, so the page is checked against the panels the live path can draw.
import { workLive } from './work-live.mjs';

export const PSL_COSTING_PATH = /^\/api\/v1\/work\/(47(?:2\d|3[0-6]))(\/project-rates|\/proposal-discount|\/sow\/draft|\/sow|\/commercial-decisions)?$/;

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
  ['bid', 'Bid outcome'],
  ['sow', 'SOW'],
  ['review', 'SOW review'],
  ['signs', 'Client signs'],
];
// the Bid outcome station is the RFP path's only
const stations = (current, rfp = false) => {
  const keys = KEYS.filter(([key]) => key !== 'bid' || rfp);
  const at = keys.findIndex(([key]) => key === current);
  return keys.map(([key, label], i) => ({ key, label, status: i < at ? 'done' : i === at ? 'current' : 'todo' }));
};
const T = (title) => ({ title, description: `${title}: what the client receives.` });
const BY = { recorded_by: 'Ada Obi', recorded_at: '2026-12-05T09:00:00Z' };
const SCOPE = { id: 3, ...BY, design_deliverables: [T('Brand and UX')], development_deliverables: [T('Learning app')], modules: [T('Learning'), T('Payments')], out_of_scope: ['Native apps'], source_ids: [], drafted_by_agent: true };
const RUNNING = { infrastructure: '0', qa_operations: '0', ai: '0', third_party_apis: '0', security_testing: '0', maintenance: '0' };
const ROLE = (role_key, role, people, days_each, reason, proposed_by = 'tola') => ({ role_key, role, people, days_each, total_days: String(people * Number(days_each)), reason, proposed_by, proof_evidence_id: null, rfp_contribution_id: null, source_party: null });
// Tola's estimate for the Harbourline fleet tracker: seven roles at the card's daily rates (monthly rate over 22 working days)
const TOLA_ROLES = [
  ROLE('pm_ba', 'PM / BA', 1, '60', 'One PM / BA from kickoff to go-live'),
  ROLE('senior_developer', 'Senior Developer', 1, '50', 'Leads the build and reviews the code'),
  ROLE('developer', 'Developer', 2, '40', 'Two developers so the driver app and the dashboard are built in parallel'),
  ROLE('uiux', 'UI/UX', 1, '25', 'Designs the driver app and the dashboard'),
  ROLE('qa', 'QA Tester', 1, '30', 'Tests every module before UAT'),
  ROLE('infrastructure', 'Infrastructure Engineer', 1, '10', 'Sets up hosting and the pipelines'),
  ROLE('security', 'Security Engineer', 1, '8', 'Security testing before go-live'),
];
const ESTIMATES = {
  id: 5, ...BY, for_current_scope: true, milestones_drafted_by_agent: false, confirmed_by: 'Ada Obi', confirmed_at: '2026-12-05T09:00:00Z', indicative_weeks: 20,
  roles: [{ role_key: 'pm_ba', role: 'PM / BA', people: 1, days_each: '100', total_days: '100', reason: 'Runs the project from kickoff to go-live', proposed_by: 'tola', proof_evidence_id: null, rfp_contribution_id: null, source_party: null }],
  running_costs: RUNNING,
  milestones: [{ name: 'Design', start_week: 1, end_week: 3 }, { name: 'Build', start_week: 3, end_week: 12 }],
};
const SPLIT = { id: 6, ...BY, price_level: 'standard', billing_stages: [{ name: 'Upfront', percent: '30', trigger: 'Before commencement' }, { name: 'Before UAT', percent: '40', trigger: 'Before User Acceptance Testing (UAT)' }, { name: 'Go-live', percent: '30', trigger: 'Upon go-live' }] };

const sow = (patch) => ({
  expected_revision: 9, case_revision: 89, path: 'direct', path_label: 'Direct proposal', psl_layout: true, waiting: null,
  can_record: false, record_reason: 'Only the project’s PM records the scope, estimates, billing split and SOW overview.',
  scope: null, estimates: null, roles: TOLA_ROLES.map((r) => ({ key: r.role_key, name: r.role })), roles_problem: null, working_days: 22,
  running_cost_labels: [{ key: 'infrastructure', label: 'Cloud hosting' }, { key: 'third_party_apis', label: 'SMS/WhatsApp' }, { key: 'qa_operations', label: 'QA running cost' }, { key: 'ai', label: 'AI cost' }],
  proposal_id: null, proposal_number: null, total: null, proposal_reason: 'No proposal is ready yet.', split: null, split_locked: false, suggested_billing_stages: [],
  overview: null, prepared_by: null, changes_asked: null, blockers: [], closure: null, sources: [], document_version_id: null, pdf_url: null, bid: null, can_prepare_bid_price: false, bid_document: null, bid_outcome: null,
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
const HARBOUR_ESTIMATES = {
  ...ESTIMATES, roles: TOLA_ROLES, indicative_weeks: 12, running_costs: { ...RUNNING, infrastructure: '250000', third_party_apis: '500000' },
  milestones: [{ name: 'Design', start_week: 1, end_week: 3 }, { name: 'Build', start_week: 3, end_week: 10 }, { name: 'Pilot', start_week: 10, end_week: 12 }],
};
const HARBOUR_SPLIT = { id: 6, ...BY, price_level: 'standard', billing_stages: [{ name: 'Contract signed', percent: '30', trigger: 'On signing' }, { name: 'Pilot live (April 2027)', percent: '40', trigger: 'At the pilot' }, { name: 'Full rollout (May 2027)', percent: '30', trigger: 'At go-live' }] };
// the line from the costing station on, for the Harbourline fleet tracker: its proposal, split and SOW overview
const harbour = (current, patch = {}) => sow({
  can_record: true, record_reason: null, scope: SCOPE, estimates: HARBOUR_ESTIMATES, split: HARBOUR_SPLIT, proposal_id: 2, proposal_number: 1, total: '₦27,946,800', proposal_reason: null,
  stations: stations(current, patch.path === 'rfp'), current_station: current, ...patch,
});
const costingPending = (text) => sow({
  can_record: true, record_reason: null, scope: SCOPE, estimates: HARBOUR_ESTIMATES, stations: stations('costing'), current_station: 'costing',
  waiting: 'Costing awaits source information: plan, engineering_estimate, security_estimate',
  next_step: { text, for_you: false, target: null, button: null },
});
const atCostingBlocked = costingPending('Waiting for the delivery plan, the engineering estimate and the security estimate on this line’s commercial inputs. The PM adds them; the cost is calculated as soon as they are in.');
const atCostingRunning = { ...costingPending('Calculating the cost from PSL’s costing rule. Nothing is needed from you now.'), waiting: null };
const atCosting = harbour('costing', { can_record: false, record_reason: 'Calculated by the platform.', next_step: { text: 'The cost is calculated. Nothing is needed from you now.', for_you: false, target: null, button: null } });
// 10 Dec 2026: Tola's suggested billing stages: a name and when it is billed; the share is left for the PM (PSL to confirm)
const SUGGESTED = [{ name: 'Contract signed', percent: '', trigger: 'SOW signed' }, { name: 'UAT passed', percent: '', trigger: 'UAT passed' }, { name: 'Pilot live', percent: '', trigger: 'Pilot live' }, { name: 'Full rollout', percent: '', trigger: 'Go-live / Full rollout' }];
const atSplit = harbour('split', { split: null, suggested_billing_stages: SUGGESTED, next_step: { text: 'Propose the billing split: the stages and when each is billed, adding up to 100%.', for_you: true, target: 'split', button: 'Go to the billing split' } });
const OVERVIEW = { id: 7, ...BY, brief: 'A fleet tracker for chilled and frozen deliveries across Lagos.', overview: 'Harbourline Fresh Foods moves chilled and frozen goods across Lagos and wants one place to see every vehicle.', objectives: [T('See every vehicle live')], source_ids: [], drafted_by_agent: true };
// 7 Dec 2026 (STATION-f-bidoutcome): the bid response is out and the PM records the client's decision here
const APPROVERS = [
  { role: 'PMO Lead', by: 'Kosisochukwu Alimba', at: '2026-12-06T16:05:00Z' },
  { role: 'Finance', by: 'Temisan Agbeyegbe', at: '2026-12-06T17:00:00Z' },
  { role: 'CEO', by: 'Dele Momodu', at: '2026-12-07T08:00:00Z' },
];
const atBid = harbour('bid', {
  path: 'rfp', path_label: 'Answering a client RFP', split_locked: true, bid: { sent: '₦27,946,800', approved: '₦27,946,800', differs: false },
  // as live work 4: the bid went to the client outside the factory (no recorded submission), so the station records the decision
  can_prepare_bid_price: true, bid_outcome: { can_record: true, record_reason: null, sent_at: null, recorded: null, approved_by: APPROVERS },
  next_step: { text: 'Record the client’s decision on the bid: won or lost.', for_you: true, target: 'bid', button: 'Go to the bid outcome' },
});
const atSow = harbour('sow', { split_locked: true, overview: OVERVIEW, document_version_id: null, pdf_url: '/api/v1/work/4727/sow/pdf', next_step: { text: 'Check and save the SOW overview so Tola can draft the SOW.', for_you: true, target: 'overview', button: 'Go to the SOW' } });
// 8 Dec 2026: the client asked for changes to the delivered SOW, so the line is back at the SOW (4734); the PM checks the notes and asks Tola to redraft
const ASKED = { id: 12, asked_at: '2026-12-08T09:30:00Z', client_name: 'Tunde Bakare', client_title: 'Head of Operations', notes: 'Please shorten the overview to two paragraphs and add an objective on data security for driver records.', recorded_by: 'Ada Obi', recorded_at: '2026-12-08T10:05:00Z', evidence_id: 41, files: [{ id: 5, name: 'client-email.pdf', size: 48213 }], overview_saved: false };
const atSowChanges = harbour('sow', { split_locked: true, overview: OVERVIEW, changes_asked: ASKED, document_version_id: 31, pdf_url: '/api/v1/work/4734/sow/pdf', stations: stations('sow'), next_step: { text: 'The client asked for changes. Ask Tola to redraft the overview and objectives with their notes, then check and save them.', for_you: true, target: 'overview', button: 'Go to the SOW overview' } });
const atReview = harbour('review', { prepared_by: 'Camala Chelsea, The Product Studio, 10B Admiralty Way, Lagos', can_record: false, record_reason: 'Only the project’s PM records this.', split_locked: true, overview: OVERVIEW, document_version_id: 31, pdf_url: '/api/v1/work/4728/sow/pdf', next_step: { text: 'Review the SOW before it goes to the client: approve, return or refuse it.', for_you: true, target: 'approvals', button: 'Go to the SOW review' } });
const atSigns = harbour('signs', { split_locked: true, overview: OVERVIEW, document_version_id: 31, pdf_url: '/api/v1/work/4729/sow/pdf', next_step: { text: 'Record the client’s answer to the SOW.', for_you: true, target: null, button: null } });
// 8 Dec 2026: sending is not set up for this project, so the PM records the send first (4735), then the client's answer (4736)
const atSignsUnsent = harbour('signs', { split_locked: true, overview: OVERVIEW, document_version_id: 31, pdf_url: '/api/v1/work/4735/sow/pdf', next_step: { text: 'Record that the SOW was sent to the client.', for_you: true, target: null, button: null } });
const atSignsSent = harbour('signs', { split_locked: true, overview: OVERVIEW, document_version_id: 31, pdf_url: '/api/v1/work/4736/sow/pdf', next_step: { text: 'Record the client’s answer to the SOW.', for_you: true, target: null, button: null } });
const atApprovals = (next) => sow({
  scope: SCOPE, estimates: ESTIMATES, split: SPLIT, proposal_id: 2, proposal_number: 1, total: '₦20,790,000', proposal_reason: null, split_locked: true,
  stations: stations('approvals'), current_station: 'approvals', next_step: next,
});
const PM = { role: 'PM', status: 'approved', by: 'Ada Obi', at: '2026-12-05T15:00:00Z', can_decide: false };
const decisions = (can) => ({
  expected_revision: 9, case_revision: 89, proposal_number: 1, verdicts: ['approve', 'return', 'reject'], document_version_id: null, can_review_document: false,
  approvals: [PM, { role: 'PMO Lead', status: 'waiting', by: null, at: null, can_decide: can }, { role: 'Finance', status: 'not_yet', by: null, at: null, can_decide: false }, { role: 'CEO', status: 'not_yet', by: null, at: null, can_decide: false }],
});
const MONTHLY = { pm_ba: '1320000.00', senior_developer: '2970000.00', developer: '2200000.00', uiux: '1100000.00', qa: '1100000.00', infrastructure: '1650000.00', security: '1760000.00' };
const rates = {
  expected_revision: 9, case_revision: 89, rates_visible: true, currency: 'NGN', working_days: 22, rate_unit: 'month', history: [], fixed: false, can_request: false, request_reason: null, note: null,
  roles: TOLA_ROLES.map((r) => ({ key: r.role_key, name: r.role, card_monthly: MONTHLY[r.role_key], project_monthly: MONTHLY[r.role_key], differs: false, in_force: null, waiting: null })),
};
const FIGURES = {
  currency: 'NGN', price_level: 'standard', price_standard: '27946800.00', price_before: '27946800.00', discount_amount: '0.00', price_after: '27946800.00', project_cost: '23289000.00', price_baseline: '26782350.00', price_floor: '25617900.00',
  margin_percent: '20.00', label: 'healthy', bands: { standard: '20', baseline: '15', floor: '10' },
  breakdown: { resource_cost: '20490000.00', operational_cost: '750000.00', contingency: '2049000.00', contingency_percent: '10', contingency_base: 'resource_cost' },
};
const discount = (visible) => ({
  expected_revision: 9, case_revision: 89, proposal_id: visible ? 2 : null, proposal_number: visible ? 1 : null, figures_visible: visible, standard: visible ? FIGURES : null, discount: null,
  below_floor: { status: 'not_needed', by: null, at: null, note: 'The discount is not below the floor.', can_approve: false }, hold: null, can_record: false, record_reason: null,
});

const OVERVIEW_REDRAFT = { brief: 'A fleet tracker for chilled and frozen deliveries across Lagos.', overview: 'Harbourline Fresh Foods moves chilled and frozen goods across Lagos.\n\nOne place shows every vehicle and its temperature, live.', objectives: [T('See every vehicle live'), T('Keep driver records secure')], source_ids: [], drafted_by_agent: true };

// Tola's proposal for the Estimates form: rows for rate-card roles with a reason each, and only the running cost the scope clearly needs.
const ESTIMATE_DRAFT = {
  roles: TOLA_ROLES.map((r) => ({ role_key: r.role_key, people: r.people, days_each: r.days_each, reason: r.reason })),
  running_costs: { infrastructure: '250000', third_party_apis: '500000', qa_operations: '', ai: '' },
  source_ids: [], drafted_by_agent: true,
};

const APPROVED = (role, by, at) => ({ role, status: 'approved', by, at, can_decide: false });
const review = {
  expected_revision: 9, case_revision: 89, proposal_number: 1, verdicts: ['approve', 'return', 'reject'], document_version_id: 31, can_review_document: true,
  approvals: [APPROVED('PM', 'Camala Chelsea', '2026-12-06T15:20:00Z'), APPROVED('PMO Lead', 'Kosisochukwu Alimba', '2026-12-06T16:05:00Z'), APPROVED('Finance', 'Temisan Agbeyegbe', '2026-12-06T17:00:00Z'), APPROVED('CEO', 'Dele Momodu', '2026-12-07T08:00:00Z')],
};
// Tola's scope proposal (Harbourline fleet tracker), asked for at Scope on 4720
const SCOPE_DRAFT = {
  design_deliverables: [{ title: 'Driver app screens', description: 'The screens of the driver app.' }, { title: 'Dispatcher dashboard screens', description: 'The screens of the dispatcher dashboard.' }],
  development_deliverables: [
    { title: 'Driver mobile app: Android, offline sync, proof of delivery', description: 'Built for Android with offline sync.' },
    { title: 'Dispatcher web dashboard: live map, routing, alerts', description: 'The live dashboard.' },
    { title: 'Customer delivery tracking: SMS link, ETA', description: 'A link customers open to follow a delivery.' },
    { title: 'Integrations: Business Central, GPS/temperature sensors, messaging', description: 'The three integrations.' },
  ],
  modules: ['Routing & dispatch', 'Proof of delivery', 'Temperature monitoring', 'Notifications', 'Reporting'].map((title) => ({ title, description: `${title}: what the client receives.` })),
  out_of_scope: ['Replacing the order system', 'Buying GPS trackers/sensors', 'iPhone driver app in phase 1'],
  source_ids: [], drafted_by_agent: true,
};
// 4730 at Scope and 4731 at Estimates with Tola's proposal already saved (the fidelity check and the screenshots look at filled pages)
const atScopeFilled = sow({ ...atScope, scope: { id: 3, ...BY, ...SCOPE_DRAFT }, sources: [{ key: 'rfp3', label: 'RFP §3', evidence_id: null }, { key: 'rfp4', label: 'RFP §4', evidence_id: null }] });
const atEstimatesFilled = sow({ ...atEstimates, estimates: HARBOUR_ESTIMATES });
const START = {
  4720: { sow: atScope, decisions: decisions(false), progress: { status: 'running', updated_at: NOW } },
  4721: { sow: atApprovals({ text: 'Your approval is needed: check the price and billing split, then approve, return or refuse.', for_you: true, target: 'approvals', button: 'Go to the approval' }), decisions: decisions(true), progress: null },
  4722: { sow: atApprovals({ text: 'Waiting for the PMO Lead to approve the price and billing split.', for_you: false, target: null, button: null }), decisions: decisions(false), progress: null },
  4723: { sow: atEstimates, decisions: decisions(false), progress: { status: 'paused', updated_at: NOW } },
  4730: { sow: atScopeFilled, decisions: decisions(false), progress: null },
  4731: { sow: atEstimatesFilled, decisions: decisions(false), progress: null },
  4724: { sow: atCosting, decisions: decisions(false), progress: null },
  4725: { sow: atSplit, decisions: decisions(false), progress: null },
  4726: { sow: atBid, decisions: review, progress: null },
  4727: { sow: atSow, decisions: review, progress: null },
  4728: { sow: atReview, decisions: review, progress: null },
  4729: { sow: atSigns, decisions: review, progress: null },
  4735: { sow: atSignsUnsent, decisions: review, progress: null },
  4736: { sow: atSignsSent, decisions: review, progress: null },
  4732: { sow: atCostingBlocked, decisions: decisions(false), progress: { status: 'waiting', updated_at: NOW } },
  4733: { sow: atCostingRunning, decisions: decisions(false), progress: { status: 'running', updated_at: NOW } },
  4734: { sow: atSowChanges, decisions: review, progress: { status: 'queued', updated_at: NOW } },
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
    // as live work 3 serves it: the page must not draw it as a card (the Costing station's receipt says it in words)
    blocker: id === 4732 ? 'Costing awaits source information: plan, engineering_estimate, security_estimate' : '',
    tasks: [],
    actions: ['background'],
    available_control: ['resume', 'cancel'],
    progress,
    panels: [
      ...['project-rates', 'proposal-discount', 'sow', 'commercial-decisions'].map((key) => ({ key, url: `/api/v1/work/${id}/${key}`, contract_path: `/api/v1/work/{work_id}/${key}` })),
      // the live API adds the client's response panel to every Costing line item (apps/core/factory_api/work.py panels_for)
      { key: 'commercial-response', url: `/api/v1/projects/00000000-0000-4000-8000-00000000${id === 4729 ? 4660 : id === 4735 || id === 4736 ? id : 4664}/commercial-response`, contract_path: '/api/v1/projects/{case_id}/commercial-response' },
    ],
  };
};

/** One read of the Costing line in PSL's layout. Writes are not served here. */
export function pslCostingLive({ method, url, persona }) {
  const found = PSL_COSTING_PATH.exec(url.pathname);
  const id = Number(found[1]);
  if (persona === 'none') return [404, BODY_404];
  if (found[2] === '/sow/draft' && method === 'post' && id === 4723) return [200, { kind: 'estimates', draft: ESTIMATE_DRAFT, sources: [] }];
  if (found[2] === '/sow/draft' && method === 'post' && id === 4720) return [200, { kind: 'scope', draft: SCOPE_DRAFT, sources: [] }];
  if (found[2] === '/sow/draft' && method === 'post' && id === 4734) return [200, { kind: 'overview', draft: OVERVIEW_REDRAFT, sources: [] }];
  if (method !== 'get') return [409, BODY_409];
  const start = START[id];
  switch (found[2]) {
    case undefined: return [200, item(id, start.progress)];
    case '/sow': return [200, start.sow];
    case '/commercial-decisions': return [200, start.decisions];
    case '/project-rates': return [200, rates];
    default: return [200, discount(id >= 4724 && id < 4732)];
  }
}
