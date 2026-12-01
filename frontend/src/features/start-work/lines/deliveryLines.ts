// F-140: the delivery lines the form engine builds. Each starts from one delivery record of the project; go-live, handover and closure
// add the evidence they name (every one optional, as the schema serves it). Labels are plain words for the schema field.
import { engineForm } from '../engine/engine';

const DOSSIER_EMPTY = 'This project has no delivery record to start from yet.';
const dossier = { label: 'Delivery record', empty: DOSSIER_EMPTY };
const template = { label: 'Template' };
const record = (field: string) => ({ kind: 'sources' as const, field });

export const deliveryRelease = engineForm({
  key: 'delivery-release/v1',
  drawerTitle: 'Check release gates',
  startLabel: 'Start release check',
  labels: { dossier_id: dossier },
  sources: { dossier_id: record('dossier_id') },
  needs: ['dossier_id'],
});

export const deliveryHypercare = engineForm({
  key: 'delivery-hypercare/v1',
  drawerTitle: 'Start hypercare',
  startLabel: 'Start hypercare',
  labels: { dossier_id: dossier },
  sources: { dossier_id: record('dossier_id') },
  needs: ['dossier_id'],
});

export const deliveryGoLive = engineForm({
  key: 'delivery-go-live/v1',
  drawerTitle: 'Go-live acceptance',
  startLabel: 'Start go-live',
  labels: {
    dossier_id: dossier,
    'inputs.template_id': template,
    'inputs.checklist': { label: 'Deployment checklist' },
    'inputs.incident_reporting': { label: 'Incident reporting' },
    'inputs.rollback': { label: 'Rollback plan' },
  },
  sources: {
    dossier_id: record('dossier_id'),
    'inputs.template_id': record('inputs.template_id'),
    'inputs.checklist': record('inputs.checklist'),
    'inputs.incident_reporting': record('inputs.incident_reporting'),
    'inputs.rollback': record('inputs.rollback'),
  },
  needs: ['dossier_id'],
});

export const deliveryHandover = engineForm({
  key: 'delivery-handover/v1',
  drawerTitle: 'Hand over to Support',
  startLabel: 'Start handover',
  labels: {
    dossier_id: dossier,
    'inputs.template_id': template,
    'inputs.support_document': { label: 'Support document' },
    'inputs.escalation_document': { label: 'Escalation document' },
  },
  sources: {
    dossier_id: record('dossier_id'),
    'inputs.template_id': record('inputs.template_id'),
    'inputs.support_document': record('inputs.support_document'),
    'inputs.escalation_document': record('inputs.escalation_document'),
  },
  needs: ['dossier_id'],
});

export const deliveryClosure = engineForm({
  key: 'delivery-closure/v1',
  drawerTitle: 'Close the project',
  startLabel: 'Start closure',
  labels: {
    dossier_id: dossier,
    'inputs.template_id': template,
    'inputs.retrospective_id': { label: 'Retrospective' },
    'inputs.report_evidence_id': { label: 'Closure report' },
  },
  sources: {
    dossier_id: record('dossier_id'),
    'inputs.template_id': record('inputs.template_id'),
    'inputs.retrospective_id': record('inputs.retrospective_id'),
    'inputs.report_evidence_id': record('inputs.report_evidence_id'),
  },
  needs: ['dossier_id'],
});

export const deliveryLines = [deliveryRelease, deliveryHypercare, deliveryGoLive, deliveryHandover, deliveryClosure];
