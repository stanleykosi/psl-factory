// Line 5 (9 Dec 2026): Tola's baseline proposal is drawn from the project's planning read, step by step, with what it rests on.
import { describe, expect, it } from 'vitest';

import { planningSections, type PlanningReadback } from '@/features/engagement/planningModel';

const base = {
  revision: 3,
  packet_id: 55,
  packet: null,
  finding: '',
  can_record_input: false,
  review_roles: [],
  effort_reviewed: false,
  departments: [],
  readiness: null,
};
const steps = [
  { key: 'approved', label: 'Costing and SOW approved', state: 'done' as const, detail: 'Approved in Costing.' },
  { key: 'rules', label: 'Client signature rules', state: 'held' as const, detail: 'PSL has not yet set who may sign for the client.' },
];
const readback = (baseline: unknown, plan_confirmation: unknown = null): PlanningReadback =>
  ({ requests: { expected_revision: 1, requests: [] }, planning: { ...base, baseline, plan_confirmation }, sources: { revision: 1, packet_id: 55, findings: [], clarifications: [], reviewed_costing: null, can_assign: false } }) as unknown as PlanningReadback;

describe('baseline sections', () => {
  it('draws every step with its status and the records Tola rests on', () => {
    const sections = planningSections(readback({ state: 'held', revision: 1, held: 'x', steps, sources: [{ label: 'Plan', evidence_id: 125 }], can_agree: false, methods: [], signer: null }));
    const table = sections.find((s) => s.key === 'baseline');
    expect(table?.items.map((i) => i.id)).toEqual(['approved', 'rules']);
    expect(table?.items[1].cells?.find((c) => c.column === 'state')?.tag?.label).toBe('Held');
    expect(sections.find((s) => s.key === 'baseline-why')?.items[0]).toMatchObject({ label: 'Plan', text: 'Record 125' });
  });

  it('shows an agreed baseline as one fact and draws nothing when the project has none', () => {
    const agreed = planningSections(readback({ state: 'adopted', revision: 1, held: '', steps: [], sources: [], can_agree: false, methods: [], signer: null }));
    expect(agreed.find((s) => s.key === 'baseline')?.items[0].tag?.label).toBe('Agreed');
    expect(planningSections(readback(null)).some((s) => s.key.startsWith('baseline'))).toBe(false);
  });

  it('shows whether the PM has confirmed Tola’s plan from Costing, and nothing for a plan that did not come from Costing', () => {
    const waiting = planningSections(readback(null, { confirmed: false, can_confirm: true }));
    expect(waiting.find((s) => s.key === 'plan-confirmation')?.items[0].tag?.label).toBe('Waiting for the PM');
    const done = planningSections(readback(null, { confirmed: true, can_confirm: false }));
    expect(done.find((s) => s.key === 'plan-confirmation')?.items[0].tag?.label).toBe('Confirmed');
    expect(planningSections(readback(null)).some((s) => s.key === 'plan-confirmation')).toBe(false);
  });
});
