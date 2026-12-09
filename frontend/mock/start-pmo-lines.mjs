// F-139: Start work for the main PMO lines (engagement, planning, commercial) in the live shapes of
// apps/core/factory_api/intake.py (STARTS) and intake_sources.py. start-live.mjs imports these tables; sample data, no business rules.
// Mock work ids 13900-13999: each line answers its own id from POST /work.
const ID = { type: 'integer', minimum: 1, maximum: 9223372036854775807 };
const NID = { anyOf: [ID, { type: 'null' }] };
const obj = (properties, optional = []) => ({ type: 'object', properties, required: Object.keys(properties).filter((k) => !optional.includes(k)), additionalProperties: false });

// The `intake` schema of each line; start-live.mjs wraps it in the request.
export const PMO_SCHEMAS = {
  'engagement/v1': {
    oneOf: [obj({ capture_id: ID }), obj({ route: { type: 'string', enum: ['A', 'B', 'C'] }, evidence_id: ID, rfp_disposition: NID }, ['rfp_disposition'])],
  },
  'planning/v1': obj({ packet_id: ID }),
  'commercial/v1': obj({ head_id: ID }),
};

export const PMO_LINE_DEFS = [
  ['engagement/v1', 'Log an engagement', 'Log a new engagement and connect it to planning', 'engagement'],
  ['planning/v1', 'Plan a project', 'Plan a project from its planning packet', 'planning'],
  ['commercial/v1', 'Prepare a commercial submission', 'Prepare a commercial submission from a current revision', 'commercial'],
];
export const PMO_WORK_IDS = { 'engagement/v1': 13901, 'planning/v1': 13902, 'commercial/v1': 13904 };

export const PMO_SOURCE_ROWS = {
  'planning/v1': { packet_id: [{ id: 81, label: 'planning_packet · 3 · #81' }] },
  'commercial/v1': { head_id: [{ id: 91, label: '4 · #91' }, { id: 90, label: '3 · #90' }] },
};

// GET /projects/{case_id}/engagement-intake: Project 01 and 04 have no capture yet; Project 02 already has one.
const SOURCES = [{ id: 50, version: 2, kind: 'engagement_source' }, { id: 47, version: 1, kind: 'product_input' }, { id: 44, version: 1, kind: 'rfp_outcome' }];
export const engagementIntake = (revision, captured, won = false) => ({
  revision,
  capture: captured ? { id: 12, route: 'B', reference: 'ENG-0012', evidence_id: 50, rfp_disposition_id: null } : null,
  sources: SOURCES,
  won_dispositions: [1],
  won_bids: won ? [{ id: 1, reference: 'AMG-RFP-2026-015', decided_on: '2026-12-07', evidence_id: 44 }] : [],
  next_before: null,
});
