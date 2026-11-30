import { describe, expect, it } from 'vitest';

import { businessUnitCommands, businessUnitSections, decidable, decisionHeld, receiptOf, viewOf, type BuRead, type Readback } from '@/features/finance/business-units/model';

// @ts-expect-error plain ESM module without type declarations
import { buLive, CANARY, CANARY2 } from '../mock/work-bu.mjs';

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
    expect(viewOf({ ...get(7604), publication_id: 3 })).toBe('waiting');
  });

  it('F-107B: picks publish, waiting, verified and the recipient parts from the served read only', () => {
    expect(viewOf(get(8710))).toBe('publish');
    expect(viewOf(get(8711))).toBe('result'); // still in review: no Publish
    expect(viewOf(get(8712))).toBe('result'); // can_publish false
    expect(viewOf(get(8719))).toBe('held'); // a held result never shows Publish
    expect(viewOf(get(8713))).toBe('waiting');
    expect(viewOf(get(8717))).toBe('verified');
    for (const id of [8714, 8715, 8716, 8718]) expect(viewOf(get(id))).toBe('reduced');
    expect([8714, 8715, 8716, 8718].map((id) => receiptOf(get(id)))).toEqual(['receipt', 'confirmed', 'none', 'verified']);
    // a job claim is not verified: no verified_at, so never the verified part
    const claim = get(8720);
    expect(claim.stage).toBe('Verified');
    expect(viewOf(claim)).toBe('waiting');
    expect(text(claim)).not.toContain('"Verified"');
    expect(text(get(8710))).not.toMatch(/Verified/);
    expect(viewOf({ ...get(8710), publication_id: 31 })).toBe('waiting');
    expect(viewOf({ ...get(8713), verified_at: '2026-11-23T10:15:00Z' })).toBe('verified');
  });

  it('F-107B: the publish part says only what is served and names no one', () => {
    const out = text(get(8710));
    expect(out).toContain('Ready to publish');
    expect(out).toContain('The CEO and the business unit heads.');
    expect(out).toContain('Each recipient confirms receipt in the app. Only totals are sent; never names or pay.');
    expect(out).not.toMatch(/Adaeze|DISCLOSURE|OWN BU ONLY|publisher|\b6\b|\b7\b/);
  });

  it('F-107B: receipts are the length of the served array and nothing else', () => {
    const waiting = text(get(8713));
    expect(waiting).toContain('Waiting for receipts');
    expect(waiting).toContain('Receipts recorded: 1');
    expect(waiting).not.toMatch(/ of |OF 7|NEEDS YOU|WAITING|Cancel/);
    const verified = text(get(8717));
    expect(verified).toContain('Receipts: 2 recorded');
    expect(verified).toMatch(/Verified .*2026/);
    expect(verified).not.toMatch(/Coverage|Private data|Posted to the ledger|Cancelling|OF 7/);
  });

  it('F-107B: the recipient parts', () => {
    expect(text(get(8714))).not.toMatch(/You confirmed|Verified/);
    expect(text(get(8715))).toContain('You confirmed receipt.');
    expect(text(get(8716))).toContain('Nothing has been published to you yet.');
    expect(text(get(8718))).toMatch(/Verified/);
    for (const id of [8714, 8715, 8718]) expect(text(get(id))).not.toMatch(/CANARY|Other-Unit|Consulting|Support/);
  });

  it('F-107B: no canary key or value reaches the page, from any F-107B fixture', () => {
    for (const id of [8710, 8711, 8712, 8713, 8714, 8715, 8716, 8717, 8718, 8719, 8720, 8721]) {
      const out = text(get(id));
      for (const [key, value] of Object.entries(CANARY2)) {
        if (key !== 'names') expect(out).not.toContain(key); // "names" is also a word of the served sentence
        expect(out).not.toContain(JSON.stringify(value).replace(/^\["?|"?\]$/g, ''));
      }
    }
  });

  it('F-107B: an unknown amount reads Unknown and a null period and currency leave no gap', () => {
    const sections = businessUnitSections(rb(get(8721)));
    const totals = sections.find((s) => s.key === 'totals')!;
    expect(totals.items.find((i) => i.id === 'Delivery')!.cells!.find((c) => c.column === 'cost')!.money).toEqual({ currency: '', unknown: true });
    expect(totals.coverage).toBe('PSL');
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
      expect(cmds(bu).filter((c) => c.id !== 'business-units.aggregate-receipt').every((c) => c.disabledReason?.includes('current version'))).toBe(true);
    });
    it('publish: one body of the action and the two read tokens, no key and no inputs', () => {
      const publish = cmds(get(8710)).find((c) => c.id === 'business-units.publish')!;
      expect(publish.url).toBe('/api/v1/work/7601/business-units');
      expect(publish.idempotency).toEqual({ field: null, value: null });
      expect(publish.successStatuses).toEqual([201]);
      expect(publish.body({})).toEqual({ action: 'publish', expected_revision: 8, case_revision: 41 });
      const none = cmds({ ...get(8710), case_revision: null as unknown as number }).find((c) => c.id === 'business-units.publish')!;
      expect(none.disabledReason).toMatch(/current version/);
    });
    it('receipt: the body is the publication id only; a null publication id holds it', () => {
      const receipt = cmds(get(8714)).find((c) => c.id === 'business-units.aggregate-receipt')!;
      expect(receipt.url).toBe('/api/v1/work/7601/aggregate-receipt');
      expect(receipt.idempotency).toEqual({ field: null, value: null });
      expect(receipt.successStatuses).toEqual([200]);
      expect(receipt.body({})).toEqual({ publication_id: 31 });
      expect(receipt.disabledReason).toBeUndefined();
      expect(cmds(get(8716)).find((c) => c.id === 'business-units.aggregate-receipt')!.disabledReason).toBeTruthy();
    });
    it('describes prepare_rule and restart with their keys', () => {
      const all = cmds({ ...get(7601), can_correct: true });
      expect(all.map((c) => c.id)).toEqual(['business-units.review', 'business-units.publish', 'business-units.aggregate-receipt', 'business-units.prepare_rule', 'business-units.restart']);
      const rule = all[3].body({ reference: 'R', payload: {} });
      expect(rule).toMatchObject({ action: 'prepare_rule', reference: 'R' });
      expect(typeof rule.operation_key).toBe('string');
      const restart = all[4].body({ inputs: {}, configuration_id: 1, reason: 'x' });
      expect(restart).toMatchObject({ action: 'restart', configuration_id: 1 });
      expect(typeof restart.instruction_key).toBe('string');
      expect(restart).not.toHaveProperty('operation_key');
    });
  });
});
