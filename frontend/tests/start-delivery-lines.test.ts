// F-140: the six delivery lines in Start work: each is startable from its served schema, sends exactly the schema branch (validated
// with ajv against the mock's served schema), names what is missing and maps a server field name to its control.
import Ajv from 'ajv';
import addFormats from 'ajv-formats';
import { describe, expect, it } from 'vitest';

import { isStartable } from '@/features/start-work/LineChooser';
import { deliveryArchive } from '@/features/start-work/lines/deliveryArchive';
import { deliveryClosure, deliveryGoLive, deliveryHandover, deliveryHypercare, deliveryRelease } from '@/features/start-work/lines/deliveryLines';
import { lineFormFor, type LineForm } from '@/features/start-work/lines';
import type { Values } from '@/features/start-work/intake';
import type { Line } from '@/features/start-work/types';

// @ts-expect-error plain ESM module without type declarations
import { SCHEMAS, startLive } from '../mock/start-live.mjs';

const ajv = addFormats(new Ajv({ allErrors: true, strict: false }));
const CTX = { caseId: '00000000-0000-4000-8000-000000000001', caseRevision: 4, idempotencyKey: 'key-1' };
const pick = (id: number) => ({ value: String(id), label: `Row ${id}` });
const served = (startLive({ method: 'get', url: new URL('http://m/api/v1/lines'), persona: 'pm' })[1] as { items: Line[] }).items;
const line = (key: string) => served.find((l) => l.key === key) as Line;

const CASES: [LineForm, Values, Record<string, unknown>][] = [
  [deliveryRelease, { dossier_id: pick(7), reference: ' Release 1 ' }, { dossier_id: 7 }],
  [deliveryHypercare, { dossier_id: pick(7), reference: 'Care' }, { dossier_id: 7 }],
  [
    deliveryGoLive,
    { dossier_id: pick(7), 'inputs.checklist': pick(71), 'inputs.rollback': pick(75), reference: 'Go' },
    { dossier_id: 7, inputs: { template_id: null, checklist: 71, incident_reporting: null, rollback: 75 } },
  ],
  [
    deliveryHandover,
    { dossier_id: pick(6), 'inputs.template_id': pick(61), reference: 'Hand' },
    { dossier_id: 6, inputs: { template_id: 61, support_document: null, escalation_document: null } },
  ],
  [
    deliveryClosure,
    { dossier_id: pick(7), 'inputs.report_evidence_id': pick(85), reference: 'Close' },
    { dossier_id: 7, inputs: { template_id: null, retrospective_id: null, report_evidence_id: 85 } },
  ],
  [
    deliveryArchive,
    { dossier_id: pick(7), inventory_kinds: 'technical_document,test_results', 'inventory.test_results': pick(103), reference: 'Archive' },
    { dossier_id: 7, inventory: { technical_document: null, test_results: 103 } },
  ],
];

describe('the delivery lines (F-140)', () => {
  it.each(CASES)('%# is registered and startable from the served line', (form) => {
    expect(lineFormFor(form.key)).toBe(form);
    expect(isStartable(line(form.key))).toBe(true);
  });

  it.each(CASES)('%# sends exactly the schema branch', (form, values, intake) => {
    const l = line(form.key);
    const body = form.buildBody(values, CTX, l) as unknown as Record<string, unknown>;
    expect(Object.keys(body).sort()).toEqual(['case_id', 'case_revision', 'idempotency_key', 'intake', 'line', 'reference']);
    expect(body.intake).toEqual(intake);
    expect(body.line).toBe(form.key);
    expect(body.reference).toBe((values.reference as string).trim());
    const validate = ajv.compile(SCHEMAS[form.key]);
    expect(validate(body), JSON.stringify(validate.errors)).toBe(true);
  });

  it.each(CASES)('%# names the record and reference when empty, and nothing else', (form) => {
    const missing = form.missing({}, line(form.key)).map((m) => m.name);
    expect(missing).toEqual(['dossier_id', 'reference']);
    expect(form.missing({ dossier_id: pick(7), inventory_kinds: ' ', reference: '  ' }, line(form.key)).map((m) => m.name)).toEqual(['reference']);
  });

  it.each(CASES)('%# maps server names to controls', (form) => {
    expect(form.target('case_id', line(form.key))).toBe('project');
    expect(form.target('intake.dossier_id', line(form.key))).toBe('dossier_id');
    expect(form.target('reference', line(form.key))).toBe('reference');
    expect(form.target('idempotency_key', line(form.key))).toBe('general');
  });

  it('the evidence inputs are optional: only the record and reference are needed, the rest send null', () => {
    const body = deliveryGoLive.buildBody({ dossier_id: pick(7), reference: 'Go' }, CTX, line('delivery-go-live/v1')) as unknown as { intake: unknown };
    expect(body.intake).toEqual({ dossier_id: 7, inputs: { template_id: null, checklist: null, incident_reporting: null, rollback: null } });
  });

  it('maps an input name to its control, and an unknown name to none', () => {
    expect(deliveryGoLive.target('intake.inputs.rollback', line('delivery-go-live/v1'))).toBe('inputs.rollback');
    expect(deliveryGoLive.target('intake.nope', line('delivery-go-live/v1'))).toBeUndefined();
    expect(deliveryArchive.target('intake.inventory.test_results')).toBe('inventory.test_results');
  });

  it('archive: a project whose kinds were not read does not declare an empty inventory', () => {
    expect(deliveryArchive.missing({ dossier_id: pick(7), reference: 'A' }, line('delivery-archive/v1')).map((m) => m.name)).toEqual(['inventory']);
    expect(deliveryArchive.missing({ dossier_id: pick(7), inventory_kinds: ' ', reference: 'A' }, line('delivery-archive/v1'))).toEqual([]);
  });
});
