// F-141: Start work for the six Finance lines (ledger, schedules, forecast, business units, payroll, accounts) in the shapes the backend
// serves: each line's `request_schema` (apps/core/factory_api/intake.py), the intake-sources rows its controls read and the three reads
// that are not intake-sources (business-unit-intake, payroll requests and start-choices, the forecast selection). Sample data only; no
// amount, name or pay. start-live.mjs takes these in its own lists. Work ids for these lines are in 14100..14199 once a work item mock needs them.
export const FINANCE_KEYS = ['finance-ledger/v1', 'finance-schedules/v1', 'finance-forecast/v1', 'finance-bu/v1', 'finance-payroll/v1', 'finance-accounts/v1'];

/** [key, title, description, django slug] in the order GET /lines returns them. */
export const FINANCE_LINES = [
  ['finance-ledger/v1', 'Record a ledger source', 'Record a supplied ledger source and its corrections', 'finance-ledger'],
  ['finance-schedules/v1', 'Income detail or schedule inventory', 'Income detail or schedule inventory from supplied proof', 'finance-schedules'],
  ['finance-forecast/v1', 'Cash forecast', 'Cash forecast from a captured scenario', 'finance-forecast'],
  ['finance-bu/v1', 'Business-unit totals', 'Business-unit totals from payroll matches or events', 'finance-bu'],
  ['finance-payroll/v1', 'Payroll (restricted)', 'Monthly payroll from two accepted provider files', 'finance-payroll'],
  ['finance-accounts/v1', 'Management accounts', 'Management accounts from a supplied source', 'finance-accounts'],
];

/** The served request_schema of each line, built with start-live's own helpers. */
export function financeSchemas({ work, obj, ID, NID }) {
  const TEXT = { type: 'string', minLength: 1, maxLength: 1000 };
  const IDS = (extra = {}) => ({ type: 'array', items: ID, uniqueItems: true, maxItems: 100, ...extra });
  const DETAIL = obj({ entity: TEXT, period: TEXT, currency: TEXT, report_line: TEXT, source_unit: TEXT, target_unit: TEXT, rows: { type: 'array', minItems: 1, items: { type: 'object' } } });
  return {
    'finance-ledger/v1': work('finance-ledger/v1', obj({ evidence_id: ID, predecessor_id: NID }), true),
    'finance-schedules/v1': work('finance-schedules/v1', obj({ kind: { enum: ['income', 'inventory'] }, parent_id: NID, evidence_id: ID, payload: { anyOf: [DETAIL, { type: 'null' }] } })),
    'finance-forecast/v1': work(
      'finance-forecast/v1',
      obj({ value: obj({ protocol: { const: 'factory-forecast-selection/v1' }, scenario_id: ID, as_of: TEXT, months: { type: 'array', items: TEXT, maxItems: 120 }, source_ids: IDS({ maxItems: 4000 }), template_id: NID, audience: { enum: ['internal', 'management', 'group'] } }) }),
    ),
    'finance-bu/v1': work(
      'finance-bu/v1',
      obj({ inputs: obj({ mode: { enum: ['staff', 'event'] }, payroll_id: NID, source_id: NID, rule_ids: IDS(), comparison: { anyOf: [{ type: 'null' }, obj({ run_id: ID, metric: { enum: ['revenue', 'direct_cost', 'staff_cost', 'opex', 'other'] } })] } }) }),
    ),
    'finance-payroll/v1': work('finance-payroll/v1', obj({ request_id: ID, inputs: obj({ input_ids: IDS({ minItems: 2, maxItems: 2 }), hr_snapshot_id: NID }) })),
    'finance-accounts/v1': work('finance-accounts/v1', obj({ source_id: ID, adjustment_ids: IDS() })),
  };
}

/** intake-sources rows by line and field, newest first; a row with `parent` belongs to the record chosen above it. */
export const FINANCE_SOURCE_ROWS = {
  'finance-ledger/v1': {
    evidence_id: [{ id: 21, label: 'ledger_source · 2 · #21' }, { id: 20, label: 'ledger_source · 1 · #20' }],
    predecessor_id: [{ id: 31, label: '20 · #31' }],
  },
  'finance-schedules/v1': {
    parent_id: [{ id: 44, label: 'MR-0044 · #44' }],
    evidence_id: [{ id: 52, label: 'income_detail · 1 · #52' }, { id: 51, label: 'schedule_inventory · 1 · #51' }],
  },
  'finance-forecast/v1': {
    'value.scenario_id': [{ id: 7, label: 'Base case · 4 · #7' }, { id: 6, label: 'Downside · 2 · #6' }],
    'value.template_id': [{ id: 55, label: 'Cash forecast, internal · 1 · #55' }],
  },
  'finance-accounts/v1': {
    source_id: [{ id: 61, label: 'PSL Nigeria Ltd · 2026-11-13 08:30 · #61' }, { id: 60, label: 'PSL Nigeria Ltd · 2026-10-13 08:30 · #60' }],
    adjustment_ids: [{ id: 72, label: 'ADJ-0002 · 2 · #72', parent: 61 }, { id: 71, label: 'ADJ-0001 · 1 · #71', parent: 61 }],
  },
};

const PROTOCOL = 'factory-forecast-selection/v1';
const REQUEST = { id: 91, reference: 'PAYREQ-2026-10', version: 1, period: '2026-10', currency: 'NGN', providers: ['SeamlessHR', 'Pension provider'] };

/** The reads that are not intake-sources, or null for a path this file does not serve. Returns [status, body]. */
export function financeRead(url, revision) {
  const path = url.pathname.replace(/^\/api\/v1\/projects\/[^/]+\//, '');
  if (path === 'business-unit-intake') {
    return [200, {
      case_revision: revision,
      payroll: [{ id: 51, reference: 'PAY-0010' }],
      events: [{ id: 61, reference: 'EVT-0003', version: 1 }],
      rules: [{ id: 71, reference: 'Contractors', version: 1, payroll_id: 51 }, { id: 72, reference: 'Secondees', version: 2, payroll_id: 51 }],
      comparisons: [81],
    }];
  }
  if (path === 'payroll/requests') return [200, { revision, items: [REQUEST], next_page: null, needs: [] }];
  if (/^payroll\/requests\/\d+\/start-choices$/.test(path)) {
    return [200, {
      case_revision: revision,
      request: REQUEST,
      inputs: [{ id: 301, provider: 'SeamlessHR', version: 1 }, { id: 302, provider: 'Pension provider', version: 1 }],
      hr_snapshots: [{ id: 401, captured_at: '2026-11-02T10:00:00Z', period: '2026-10' }],
    }];
  }
  const scenario = /^forecast-scenarios\/(\d+)\/intake$/.exec(path);
  if (scenario) {
    return [200, { case_revision: revision, scenario_id: Number(scenario[1]), reference: 'FC-0004', number: 4, as_of: '2026-10-31', months: ['2026-11', '2026-12', '2027-01', '2027-02', '2027-03', '2027-04'], source_ids: [11, 12, 13], protocol: PROTOCOL }];
  }
  return null;
}
