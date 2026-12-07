// @vitest-environment jsdom
// 4 Dec 2026: the discount agreed with the client on the proposal page: figures and health in PSL's words (unknown stays
// unknown), the record and the CEO's below-floor approval as separate commands, and the forms that send them.
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { figureWords } from '@/features/costing/model';
import { ProposalDiscountActions } from '@/features/costing/ProposalDiscountActions';
import { discountCommands, discountSections, healthText, IDS, recordHeld, valueProblem, type DiscountRead, type Figures } from '@/features/costing/proposalDiscount';
import type { LineContext } from '@/features/workspace/adapter';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

const STANDARD: Figures = {
  currency: 'NGN', price_level: 'standard', price_standard: '20790000.00', price_before: '20790000.00', discount_amount: '0.00', price_after: '20790000.00', project_cost: '17325000.00',
  price_baseline: '19923750.00', price_floor: '19057500.00', margin_percent: '20.00', label: 'healthy', bands: { standard: '20.00', baseline: '15.00', floor: '10.00' },
  breakdown: null,
};
const TEN: Figures = { ...STANDARD, discount_amount: '2079000.00', price_after: '18711000.00', margin_percent: '8.00', label: 'below_floor' };

function read(patch: Partial<DiscountRead> = {}): DiscountRead {
  return {
    expected_revision: 4, case_revision: 31, proposal_id: 12, proposal_number: 1, figures_visible: true, standard: STANDARD,
    discount: null, below_floor: { status: 'not_needed', by: null, at: null, note: null, can_approve: false }, hold: null,
    can_record: true, record_reason: null, ...patch,
  };
}
const recorded = (figures: Figures | null = TEN) => ({
  id: 5, kind: 'percent' as const, value: '10', reason: 'Client email of 4 Dec', recorded_by: 'Tunde Bello', recorded_at: '2026-12-04T09:00:00Z',
  figures, files: [{ name: 'client-request.pdf' }],
});
const ctx: LineContext = { workId: 77, caseId: '00000000-0000-4000-8000-000000000001', revision: 4, caseRevision: 31 };
const text = (sections: ReturnType<typeof discountSections>) => JSON.stringify(sections);

afterEach(() => {
  cleanup();
  resetScopedWriteLocks();
});

describe('the discount panel says the figures in PSL’s words', () => {
  it('shows the standard price, cost and health before any discount', () => {
    const s = text(discountSections(read()));
    expect(s).toContain('₦20,790,000.00');
    expect(s).toContain('₦17,325,000.00');
    expect(s).toContain('20.00% over cost · Healthy');
    expect(s).toContain('₦19,057,500.00');
    expect(s).toContain('Baseline 15% · floor 10% over cost');
    expect(s).toContain('No discount recorded');
  });
  it('shows the price after a below-floor discount, the warning hold and the CEO step', () => {
    const d = read({ discount: recorded(), below_floor: { status: 'waiting', by: null, at: null, note: null, can_approve: false }, hold: 'Below floor (8.00% over cost after the client discount, under the floor price): the proposal cannot go to the client until the CEO approves the below-floor discount.' });
    const s = text(discountSections(d));
    expect(s).toContain('₦18,711,000.00');
    expect(s).toContain('₦2,079,000.00');
    expect(s).toContain('8.00% over cost · Below floor');
    expect(s).toContain('10% off, recorded by Tunde Bello');
    expect(s).toContain('client-request.pdf');
    expect(s).toContain('waiting for the CEO');
    expect(discountSections(d)[1].note).toContain('cannot go to the client');
  });
  it('keeps an unknown margin unknown, never 0', () => {
    expect(healthText({ margin_percent: null, label: 'unknown' })).toBe('Unknown');
    const s = text(discountSections(read({ standard: { ...STANDARD, project_cost: null, price_floor: null, margin_percent: null, label: 'unknown', bands: null } })));
    expect(s).toContain('"value":"Unknown"');
    expect(s).not.toContain('0%');
  });
  it('shows the cost breakdown with contingency as its own line (5 Dec 2026; 10% is test data only)', () => {
    const breakdown = { resource_cost: '17325000.00', operational_cost: '693000.00', contingency: '1732500.00', contingency_percent: '10.00', contingency_base: 'resource_cost' as const };
    const s = text(discountSections(read({ standard: { ...STANDARD, project_cost: '19750500.00', breakdown } })));
    expect(s).toContain('"label":"Resource cost","value":"₦17,325,000.00"');
    expect(s).toContain('"label":"Operational and third-party costs","value":"₦693,000.00"');
    expect(s).toContain('"label":"Contingency (10.00% of resource cost)","value":"₦1,732,500.00"');
    expect(s).toContain('"label":"Total cost (unchanged)","value":"₦19,750,500.00"');
  });
  it('names the calculated figures of the costing sheet in PSL’s words', () => {
    expect(['resource_cost', 'operational_cost', 'contingency', 'project_cost', 'price:floor'].map(figureWords)).toEqual(['Resource cost', 'Operational and third-party costs', 'Contingency', 'Total cost', 'Floor price']);
    expect(figureWords('project_management')).toBe('Project management');
  });
  it('shows the component costs without an empty contingency line', () => {
    const breakdown = { resource_cost: '17325000.00', operational_cost: '693000.00' };
    const s = text(discountSections(read({ standard: { ...STANDARD, project_cost: '18018000.00', breakdown } })));
    expect(s).toContain('Resource cost');
    expect(s).toContain('Operational and third-party costs');
    expect(s).not.toContain('Contingency');
  });
  it('shows no figures to a reader without costing access', () => {
    const s = text(discountSections(read({ figures_visible: false, standard: null })));
    expect(s).not.toContain('₦');
    expect(s).toContain('Shown to people who can read the costing');
  });
});

describe('commands come from the read', () => {
  it('offers the record to the PM and the separate below-floor approval to the CEO', () => {
    expect(discountCommands(read(), ctx).map((c) => c.id)).toEqual([IDS.record]);
    const ceo = read({ can_record: false, discount: recorded(), below_floor: { status: 'waiting', by: null, at: null, note: null, can_approve: true } });
    const [approve] = discountCommands(ceo, ctx);
    expect(approve.id).toBe(IDS.approve);
    expect(approve.body({ note: 'ok' })).toMatchObject({ action: 'approve_below_floor', discount_id: 5, expected_revision: 4, case_revision: 31, note: 'ok' });
    const change = discountCommands(read({ discount: recorded() }), ctx)[0];
    expect(change.body({})).toMatchObject({ action: 'record', proposal_id: 12, predecessor_id: 5 });
    expect(typeof change.body({}).operation_key).toBe('string');
    expect(discountCommands(read({ can_record: false }), ctx)).toEqual([]);
  });
  it('checks what the person entered before sending', () => {
    expect(valueProblem(undefined, '10')).toBe('Choose a percentage or an amount.');
    expect(valueProblem('percent', '0')).not.toBeNull();
    expect(valueProblem('percent', '100')).toBe('Enter a percentage below 100.');
    expect(valueProblem('percent', '2.5')).toBeNull();
    expect(valueProblem('amount', '623,700.00')).toBeNull();
    expect(valueProblem('amount', '1.005')).not.toBeNull();
    expect(recordHeld({ kind: 'percent', value: '10', reason: ' ', uploadId: 3 })).toBe('Write the reason the client gave.');
    expect(recordHeld({ kind: 'percent', value: '10', reason: 'Asked', uploadId: null })).toBe('Attach the client’s request.');
    expect(recordHeld({ kind: 'percent', value: '10', reason: 'Asked', uploadId: 3 })).toBeNull();
  });
});

describe('the forms', () => {
  it('the CEO sees the below-floor warning and sends the approval with a note', async () => {
    const fetchStub = vi.fn<(request: Request) => Promise<Response>>(async () => new Response('{}', { status: 201, headers: { 'Content-Type': 'application/json' } }));
    vi.stubGlobal('fetch', fetchStub);
    setCsrfToken('t');
    const d = read({ can_record: false, discount: recorded(), below_floor: { status: 'waiting', by: null, at: null, note: null, can_approve: true } });
    render(
      <ToastProvider>
        <ProposalDiscountActions readback={d} ctx={ctx} commands={discountCommands(d, ctx)} reload={async () => null} onAccessLost={() => undefined} />
      </ToastProvider>,
    );
    expect(screen.getByText(/the price is 8.00% over cost; PSL’s floor is 10% over cost/)).toBeTruthy();
    const button = screen.getByRole('button', { name: /Approve the below-floor discount/ });
    expect(button.hasAttribute('disabled') || button.getAttribute('aria-disabled') === 'true').toBe(true);
    fireEvent.change(screen.getByLabelText(/Note/), { target: { value: 'Strategic client' } });
    fireEvent.click(screen.getByRole('button', { name: /Approve the below-floor discount/ }));
    await vi.waitFor(() => expect(fetchStub).toHaveBeenCalled());
    const request = fetchStub.mock.calls[0][0];
    expect(new URL(request.url).pathname).toBe('/api/v1/work/77/proposal-discount');
    expect(JSON.parse(await request.text())).toMatchObject({ action: 'approve_below_floor', discount_id: 5, note: 'Strategic client' });
    vi.unstubAllGlobals();
  });
  it('the PM form waits for the value, the reason and the proof', () => {
    const d = read();
    render(
      <ToastProvider>
        <ProposalDiscountActions readback={d} ctx={ctx} commands={discountCommands(d, ctx)} reload={async () => null} onAccessLost={() => undefined} />
      </ToastProvider>,
    );
    expect(screen.getByRole('radio', { name: 'Percentage' }) ?? screen.getByText('Percentage')).toBeTruthy();
    const button = screen.getByRole('button', { name: /Record the discount/ });
    expect(button.hasAttribute('disabled') || button.getAttribute('aria-disabled') === 'true').toBe(true);
    expect(screen.getByText(/Client’s request \(proof\)/)).toBeTruthy();
  });
});
