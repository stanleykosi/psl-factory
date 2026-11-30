import { describe, expect, it } from 'vitest';

import { businessUnitCommands, businessUnitSections, decidable, decisionHeld, viewOf, type BuRead, type Readback } from '@/features/finance/business-units/model';

// @ts-expect-error plain ESM module without type declarations
import { buLive, CANARY } from '../mock/work-bu.mjs';

const get = (id: number) => {
  const [, body] = buLive({ method: 'get', url: new URL(`http://m/api/v1/work/${id}/business-units`), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  return body as BuRead;
};
const rb = (bu: BuRead): Readback => ({ unavailable: false, bu, intake: null });
const text = (bu: BuRead) => JSON.stringify(businessUnitSections(rb(bu)));

describe('business units model', () => {
  it('picks the part from the served read only', () => {
    expect(viewOf(get(7601))).toBe('source');
    expect(viewOf(get(7602))).toBe('investigating');
    expect(viewOf(get(7603))).toBe('held');
    expect(viewOf(get(7604))).toBe('result');
    expect(viewOf(get(7606))).toBe('reduced');
    expect(viewOf({ ...get(7604), publication_id: 3 })).toBe('sent');
    expect(viewOf({ ...get(7604), receipt_ids: [4] })).toBe('sent');
  });

  it('draws no canary key or value', () => {
    for (const id of [7601, 7602, 7603, 7604, 7605, 7606, 7607]) {
      const out = text(get(id));
      for (const [key, value] of Object.entries(CANARY)) {
        expect(out).not.toContain(key);
        expect(out).not.toContain(String(Array.isArray(value) ? value[0] : value));
      }
    }
  });

  it('draws every totals cell from the served strings and adds nothing', () => {
    const bu = get(7604);
    const section = businessUnitSections(rb(bu)).find((s) => s.key === 'totals')!;
    expect(section.items).toHaveLength(Object.keys(bu.totals!).length);
    const cells = section.items.flatMap((i) => i.cells ?? []);
    for (const c of cells) {
      if (c.money) expect(Object.values(bu.totals!)).toContain(c.money.amount);
      else expect(Object.keys(bu.totals!)).toContain(c.text);
    }
    expect(section.columns?.map((c) => c.label)).toEqual(['Business unit', 'Staff cost']);
  });

  it('reads a null amount as unknown, never 0', () => {
    const section = businessUnitSections(rb(get(7605))).find((s) => s.key === 'totals')!;
    const cell = section.items.find((i) => i.id === 'Delivery')!.cells!.find((c) => c.column === 'cost')!;
    expect(cell.money).toEqual({ currency: 'NGN', unknown: true });
  });

  it('says no totals were served when a complete result has none', () => {
    expect(text({ ...get(7604), totals: null })).toContain('No totals were served for this result.');
  });

  it('shows the served finding as the one hold reason, and nothing when it is empty', () => {
    const held = businessUnitSections(rb(get(7603)));
    expect(held.find((s) => s.key === 'reasons')!.items[0].text).toBe(get(7603).finding);
    expect(held.some((s) => s.key === 'totals')).toBe(false);
    expect(businessUnitSections(rb(get(7607))).some((s) => s.key === 'reasons')).toBe(false);
    expect(text(get(7607))).not.toMatch(/Legal|people|minimum/);
  });

  it('reduced view has no inputs, and says nothing was published when totals are null', () => {
    const keys = businessUnitSections(rb(get(7606))).map((s) => s.key);
    expect(keys).toEqual(['copy', 'totals']);
    expect(text({ ...get(7606), totals: null })).toContain('Nothing has been published to you yet.');
  });

  it('403 and 404 give the same unavailable section', () => {
    expect(businessUnitSections({ unavailable: true, bu: null, intake: null })).toEqual([{ key: 'unavailable', kind: 'text', note: 'This record is unavailable.', items: [] }]);
  });

  it('marks the inputs from the served subjects and uses intake words only when given', () => {
    const bu = get(7601);
    const plain = businessUnitSections(rb(bu)).find((s) => s.key === 'inputs')!.items;
    expect(plain.map((i) => i.text)).toEqual(['Payroll staff match', 'Exception rule', 'Exception rule']);
    expect(plain.map((i) => i.tag?.label)).toEqual(['Needs you', 'Needs you', 'Needs you']);
    const intake = { case_revision: 1, payroll: [{ id: 10, reference: 'PAY-1' }], events: [], rules: [{ id: 21, reference: 'R-21', version: 2, payroll_id: 10 }, { id: 22, reference: 'R-22', version: 3, payroll_id: 10 }], comparisons: [] };
    const rows = businessUnitSections({ unavailable: false, bu, intake }).find((s) => s.key === 'inputs')!.items;
    expect(rows[0].detail).toBe('PAY-1');
    expect(rows.map((i) => i.tag?.label)).toEqual(['Needs you', 'Needs you', 'Approved']);
  });

  it('offers the purposes the read lists, once each, by part', () => {
    expect(decidable(get(7601), 'source')).toEqual(['source', 'rule']);
    expect(decidable(get(7604), 'result')).toEqual(['staff', 'historical']);
    expect(decidable(get(7604), 'source')).toEqual([]);
  });

  it('holds a decision without a chosen proof, and with no proofs', () => {
    expect(decisionHeld(get(7601), undefined)).not.toBeNull();
    expect(decisionHeld(get(7601), '31')).toBeNull();
    expect(decisionHeld(get(7601), '99')).not.toBeNull();
    expect(decisionHeld(get(7610), '31')).toMatch(/No evidence/);
  });

  describe('commands', () => {
    const cmds = (bu: BuRead) => businessUnitCommands(rb(bu), { workId: 7601 });
    it('the review body carries the read tokens, a key and no extra fields', () => {
      const review = cmds(get(7601)).find((c) => c.id === 'business-units.review')!;
      const body = review.body({ purpose: 'source', verdict: 'approve', evidence_id: 31 });
      expect(Object.keys(body).sort()).toEqual(['case_revision', 'evidence_id', 'expected_revision', 'kind', 'operation_key', 'purpose', 'verdict', 'work_id']);
      expect(body).toMatchObject({ kind: 'business_unit', work_id: 7601, expected_revision: 8, case_revision: 41, verdict: 'approve' });
      expect(typeof body.operation_key).toBe('string');
      expect(review.url).toBe('/api/v1/work/7601/reviews');
      const other = cmds(get(7601)).find((c) => c.id === 'business-units.review')!;
      expect(other.body({}).operation_key).not.toBe(body.operation_key);
    });
    it('a null token holds the write', () => {
      const bu = { ...get(7601), expected_revision: null as unknown as number };
      expect(cmds(bu).every((c) => c.disabledReason?.includes('current version'))).toBe(true);
    });
    it('describes prepare_rule and restart with their keys, and no publish', () => {
      const all = cmds({ ...get(7601), can_correct: true });
      expect(all.map((c) => c.id)).toEqual(['business-units.review', 'business-units.prepare_rule', 'business-units.restart']);
      const rule = all[1].body({ reference: 'R', payload: {} });
      expect(rule).toMatchObject({ action: 'prepare_rule', reference: 'R' });
      expect(typeof rule.operation_key).toBe('string');
      const restart = all[2].body({ inputs: {}, configuration_id: 1, reason: 'x' });
      expect(restart).toMatchObject({ action: 'restart', configuration_id: 1 });
      expect(typeof restart.instruction_key).toBe('string');
      expect(restart).not.toHaveProperty('operation_key');
      expect(all.some((c) => c.body({}).action === 'publish')).toBe(false);
    });
  });
});
