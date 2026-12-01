// F-140: the six delivery lines in Start work, in the shapes apps/core/factory_api/intake.py (START_INPUT) and intake_sources.py serve.
// start-live.mjs wraps each intake in the work envelope and answers GET /lines, the sources and POST /work from these. Sample data; no business rules.
// Work ids 14000-14099: the start answers the line's own id, so a test sees which line was started.
const ID = { type: 'integer', minimum: 1, maximum: 9223372036854775807 };
const NID = { anyOf: [ID, { type: 'null' }] };
const obj = (properties) => ({ type: 'object', properties, required: Object.keys(properties), additionalProperties: false });
const ids = (names) => obj(Object.fromEntries(names.map((n) => [n, NID])));

export const DELIVERY_INTAKES = {
  'delivery-release/v1': obj({ dossier_id: ID }),
  'delivery-hypercare/v1': obj({ dossier_id: ID }),
  'delivery-go-live/v1': obj({ dossier_id: ID, inputs: ids(['template_id', 'checklist', 'incident_reporting', 'rollback']) }),
  'delivery-handover/v1': obj({ dossier_id: ID, inputs: ids(['template_id', 'support_document', 'escalation_document']) }),
  'delivery-closure/v1': obj({ dossier_id: ID, inputs: ids(['template_id', 'retrospective_id', 'report_evidence_id']) }),
  // The inventory's keys are the project's own evidence kinds, so the schema serves only a map of id or null.
  'delivery-archive/v1': obj({ dossier_id: ID, inventory: { type: 'object', maxProperties: 20, additionalProperties: NID } }),
};

// key, title, description, slug
export const DELIVERY_LINES = [
  ['delivery-release/v1', 'Release gates', 'Check the release gates of a delivery', 'delivery-release'],
  ['delivery-hypercare/v1', 'Hypercare', 'Watch a release after go-live', 'delivery-hypercare'],
  ['delivery-go-live/v1', 'Go-live acceptance', 'Prepare the go-live pack and its acceptance', 'delivery-go-live'],
  ['delivery-handover/v1', 'Handover to Support', 'Hand a delivery over to Support', 'delivery-handover'],
  ['delivery-closure/v1', 'Closure', 'Close a delivered project', 'delivery-closure'],
  ['delivery-archive/v1', 'Archive', 'Archive a closed project\'s evidence', 'delivery-archive'],
];

export const DELIVERY_WORK_ID = Object.fromEntries(DELIVERY_LINES.map(([key], i) => [key, 14001 + i]));

const DOSSIERS = [{ id: 7, label: 'DLV-0007 · #7' }, { id: 6, label: 'DLV-0006 · #6' }];
const doc = (n, kind) => [{ id: n + 1, label: `${kind} · 2 · #${n + 1}` }, { id: n, label: `${kind} · 1 · #${n}` }];
const TEMPLATES = [{ id: 61, label: 'Delivery pack · 1 · #61' }];

export const DELIVERY_SOURCE_ROWS = {
  'delivery-release/v1': { dossier_id: DOSSIERS },
  'delivery-hypercare/v1': { dossier_id: DOSSIERS },
  'delivery-go-live/v1': {
    dossier_id: DOSSIERS,
    'inputs.template_id': TEMPLATES,
    'inputs.checklist': doc(70, 'deployment_checklist'),
    'inputs.incident_reporting': doc(72, 'incident_reporting'),
    'inputs.rollback': doc(74, 'rollback_plan'),
  },
  'delivery-handover/v1': {
    dossier_id: DOSSIERS,
    'inputs.template_id': TEMPLATES,
    'inputs.support_document': doc(80, 'support_document'),
    'inputs.escalation_document': doc(82, 'escalation_document'),
  },
  'delivery-closure/v1': {
    dossier_id: DOSSIERS,
    'inputs.template_id': TEMPLATES,
    'inputs.retrospective_id': [{ id: 91, label: 'MTG-0009 · 1 · #91' }],
    'inputs.report_evidence_id': doc(84, 'closure_report'),
  },
  'delivery-archive/v1': {
    dossier_id: DOSSIERS,
    'inventory.technical_document': doc(100, 'technical_document'),
    'inventory.test_results': doc(102, 'test_results'),
    'inventory.project_artifact': doc(104, 'project_artifact'),
  },
};
