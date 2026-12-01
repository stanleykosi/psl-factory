// F-141: the six Finance lines in Start work: each is a choice, its body is exactly the served schema branch (checked with ajv against
// the mock's schema, built as the backend builds it), nothing extra is sent, missing controls are named and a 422 name finds its control.
import Ajv from 'ajv';
import addFormats from 'ajv-formats';
import { describe, expect, it } from 'vitest';

import { isStartable } from '@/features/start-work/LineChooser';
import type { Values } from '@/features/start-work/intake';
import { lineFormFor } from '@/features/start-work/lines';
import type { Line } from '@/features/start-work/types';

// @ts-expect-error plain ESM module without type declarations
import { startLive } from '../mock/start-live.mjs';
// @ts-expect-error plain ESM module without type declarations
import { FINANCE_KEYS, financeRead } from '../mock/start-finance-lines.mjs';

const ajv = addFormats(new Ajv({ allErrors: true, strict: false }));
const CTX = { caseId: '00000000-0000-4000-8000-000000000001', caseRevision: 4, idempotencyKey: 'key-1' };
const pick = (id: number) => ({ value: String(id), label: `Row ${id}` });
const lines = (startLive({ method: 'get', url: new URL('http://m/api/v1/lines'), persona: 'pm' })[1] as { items: Line[] }).items;
const served = (key: string) => lines.find((l) => l.key === key) as Line;
const form = (key: string) => lineFormFor(key)!;
const SELECTION = JSON.stringify({ protocol: 'factory-forecast-selection/v1', as_of: '2026-10-31', months: ['2026-11', '2026-12'], source_ids: [11, 12] });
const CHOICES = JSON.stringify({ inputs: [{ id: 301, provider: 'A', version: 1 }, { id: 302, provider: 'B', version: 1 }], snapshots: [{ id: 401, captured_at: '2026-11-02T10:00:00Z', period: '2026-10' }] });

const CASES: { key: string; values: Values; intake: unknown; reference?: string }[] = [
  { key: 'finance-ledger/v1', values: { evidence_id: pick(21) }, intake: { evidence_id: 21, predecessor_id: null } },
  { key: 'finance-ledger/v1', values: { evidence_id: pick(21), predecessor_id: pick(31) }, intake: { evidence_id: 21, predecessor_id: 31 } },
  { key: 'finance-schedules/v1', values: { kind: 'income', parent_id: pick(44), evidence_id: pick(52), reference: ' SCH-INC ' }, intake: { kind: 'income', parent_id: 44, evidence_id: 52, payload: null }, reference: 'SCH-INC' },
  { key: 'finance-schedules/v1', values: { kind: 'inventory', evidence_id: pick(51), reference: 'SCH-INV' }, intake: { kind: 'inventory', parent_id: null, evidence_id: 51, payload: null }, reference: 'SCH-INV' },
  {
    key: 'finance-forecast/v1',
    values: { scenario: pick(7), selection: SELECTION, audience: 'group', template: pick(55), reference: 'FC' },
    intake: { value: { protocol: 'factory-forecast-selection/v1', scenario_id: 7, as_of: '2026-10-31', months: ['2026-11', '2026-12'], source_ids: [11, 12], template_id: 55, audience: 'group' } },
    reference: 'FC',
  },
  {
    key: 'finance-forecast/v1',
    values: { scenario: pick(7), selection: SELECTION, audience: 'internal', reference: 'FC' },
    intake: { value: { protocol: 'factory-forecast-selection/v1', scenario_id: 7, as_of: '2026-10-31', months: ['2026-11', '2026-12'], source_ids: [11, 12], template_id: null, audience: 'internal' } },
    reference: 'FC',
  },
  { key: 'finance-bu/v1', values: { mode: 'staff', payroll_id: pick(51), rule_ids: [pick(71), pick(72)], reference: 'Oct' }, intake: { inputs: { mode: 'staff', payroll_id: 51, source_id: null, rule_ids: [71, 72], comparison: null } }, reference: 'Oct' },
  { key: 'finance-bu/v1', values: { mode: 'event', source_id: pick(61), comparison: pick(81), metric: 'opex', reference: 'Events' }, intake: { inputs: { mode: 'event', payroll_id: null, source_id: 61, rule_ids: [], comparison: { run_id: 81, metric: 'opex' } } }, reference: 'Events' },
  { key: 'finance-bu/v1', values: { mode: 'event', source_id: pick(61), reference: 'Events' }, intake: { inputs: { mode: 'event', payroll_id: null, source_id: 61, rule_ids: [], comparison: null } }, reference: 'Events' },
  { key: 'finance-payroll/v1', values: { request: pick(91), choices: CHOICES, reference: 'PAY' }, intake: { request_id: 91, inputs: { input_ids: [301, 302], hr_snapshot_id: null } }, reference: 'PAY' },
  { key: 'finance-payroll/v1', values: { request: pick(91), choices: CHOICES, snapshot: '401', reference: 'PAY' }, intake: { request_id: 91, inputs: { input_ids: [301, 302], hr_snapshot_id: 401 } }, reference: 'PAY' },
  { key: 'finance-accounts/v1', values: { source_id: pick(61), adjustment_ids: [pick(72), pick(71)], reference: 'Oct accounts' }, intake: { source_id: 61, adjustment_ids: [72, 71] }, reference: 'Oct accounts' },
  { key: 'finance-accounts/v1', values: { source_id: pick(61), reference: 'Oct accounts' }, intake: { source_id: 61, adjustment_ids: [] }, reference: 'Oct accounts' },
];

describe('the six Finance lines are choices (AC1)', () => {
  it.each(FINANCE_KEYS as string[])('%s has a form and the chooser offers it', (key) => {
    expect(form(key)).toBeDefined();
    expect(isStartable(served(key))).toBe(true);
  });
});

describe('the body is exactly the served schema branch (AC8)', () => {
  it.each(CASES.map((c, i) => [`${c.key} #${i}`, c] as const))('%s', (_name, c) => {
    const body = form(c.key).buildBody(c.values, CTX, served(c.key)) as Record<string, unknown>;
    expect(body.intake).toEqual(c.intake);
    expect(Object.keys(body).sort()).toEqual(['case_id', 'case_revision', 'idempotency_key', 'intake', 'line', ...(c.reference ? ['reference'] : [])].sort());
    expect(body.reference).toBe(c.reference);
    const validate = ajv.compile(served(c.key).request_schema as object);
    expect(validate(body), JSON.stringify(validate.errors)).toBe(true);
  });

  it('the ledger asks for no reference (the server derives it) and the others do', () => {
    expect(Object.keys((served('finance-ledger/v1').request_schema as unknown as { properties: object }).properties)).not.toContain('reference');
    for (const key of FINANCE_KEYS.filter((k: string) => k !== 'finance-ledger/v1')) expect(Object.keys((served(key).request_schema as unknown as { properties: object }).properties)).toContain('reference');
  });
});

describe('missing controls (AC8)', () => {
  const names = (key: string, values: Values) => form(key).missing(values, served(key)).map((m) => m.name);
  it('names each empty required control in the order drawn', () => {
    expect(names('finance-ledger/v1', {})).toEqual(['evidence_id']);
    expect(names('finance-schedules/v1', {})).toEqual(['kind', 'evidence_id', 'reference']);
    expect(names('finance-forecast/v1', {})).toEqual(['scenario', 'audience', 'reference']);
    expect(names('finance-bu/v1', {})).toEqual(['mode', 'reference']);
    expect(names('finance-payroll/v1', {})).toEqual(['request', 'inputs', 'reference']);
    expect(names('finance-accounts/v1', {})).toEqual(['source_id', 'reference']);
  });
  it('asks for the control of the chosen mode, and for the metric once a comparison is chosen', () => {
    expect(names('finance-bu/v1', { mode: 'staff', reference: 'x' })).toEqual(['payroll_id']);
    expect(names('finance-bu/v1', { mode: 'event', reference: 'x' })).toEqual(['source_id']);
    expect(names('finance-bu/v1', { mode: 'event', source_id: pick(61), comparison: pick(81), reference: 'x' })).toEqual(['metric']);
  });
  it('a scenario whose months and sources were not read is still missing, and so are payroll files that are not both there', () => {
    expect(names('finance-forecast/v1', { scenario: pick(7), audience: 'internal', reference: 'x' })).toEqual(['scenario']);
    const one = JSON.stringify({ inputs: [{ id: 301, provider: 'A', version: 1 }], snapshots: [] });
    expect(names('finance-payroll/v1', { request: pick(91), choices: one, reference: 'x' })).toEqual(['inputs']);
  });
  it('whitespace is not a reference', () => {
    expect(names('finance-accounts/v1', { source_id: pick(61), reference: '   ' })).toEqual(['reference']);
  });
});

describe('a 422 name finds its control (AC4)', () => {
  const to = (key: string, name: string) => form(key).target(name, served(key));
  it('maps the schema paths', () => {
    expect(to('finance-ledger/v1', 'intake.evidence_id')).toBe('evidence_id');
    expect(to('finance-ledger/v1', 'intake.predecessor_id')).toBe('predecessor_id');
    expect(to('finance-schedules/v1', 'intake.parent_id')).toBe('parent_id');
    expect(to('finance-schedules/v1', 'reference')).toBe('reference');
    expect(to('finance-forecast/v1', 'intake.value.scenario_id')).toBe('scenario');
    expect(to('finance-forecast/v1', 'intake.value.months')).toBe('scenario');
    expect(to('finance-forecast/v1', 'intake.value.audience')).toBe('audience');
    expect(to('finance-bu/v1', 'intake.inputs.rule_ids')).toBe('rule_ids');
    expect(to('finance-bu/v1', 'intake.inputs.comparison.metric')).toBe('metric');
    expect(to('finance-payroll/v1', 'intake.request_id')).toBe('request');
    expect(to('finance-payroll/v1', 'intake.inputs.input_ids')).toBe('inputs');
    expect(to('finance-accounts/v1', 'intake.adjustment_ids')).toBe('adjustment_ids');
  });
  it('the case names are the project and an unknown name is its own box', () => {
    for (const key of FINANCE_KEYS) {
      expect(to(key, 'case_id')).toBe('project');
      expect(to(key, 'case_revision')).toBe('project');
      expect(to(key, 'idempotency_key')).toBe('general');
      expect(to(key, 'intake.something_else')).toBeUndefined();
    }
  });
});

describe('the mock reads', () => {
  it('serves the three non-source reads and nothing else', () => {
    const at = (path: string) => financeRead(new URL(`http://m/api/v1/projects/c/${path}`), 4);
    expect(at('business-unit-intake')[1].case_revision).toBe(4);
    expect(at('payroll/requests/91/start-choices')[1].inputs).toHaveLength(2);
    expect(at('forecast-scenarios/7/intake')[1].scenario_id).toBe(7);
    expect(at('payroll/requests')[1].items).toHaveLength(1);
    expect(at('something')).toBeNull();
  });
});
