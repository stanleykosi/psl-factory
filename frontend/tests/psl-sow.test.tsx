// @vitest-environment jsdom
// 5 Dec 2026: the Costing line in PSL's way of working: the path in plain words, the line's records and what it waits for,
// the checks before sending (scope, estimates with proof, a billing split adding up to 100%, the SOW overview), the bodies
// and the forms that send them.
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import {
  estimatesBody,
  estimatesForm,
  estimatesHeld,
  hundredths,
  IDS,
  overviewHeld,
  scopeBody,
  scopeForm,
  scopeHeld,
  sowCommands,
  sowSections,
  splitHeld,
  stagesTotal,
  type EstimatesRecord,
  type ScopeRecord,
  type SowRead,
} from '@/features/costing/sow';
import { SowActions } from '@/features/costing/SowActions';
import type { LineContext } from '@/features/workspace/adapter';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

const STAGES = [
  { name: 'Upfront', percent: '30', trigger: 'Before commencement' },
  { name: 'Before UAT', percent: '40', trigger: 'Before User Acceptance Testing (UAT)' },
  { name: 'Go-live', percent: '30', trigger: 'Upon go-live' },
];
const T = (title: string) => ({ title, description: `${title}: what the client receives.` });
const AT = { recorded_by: 'Ada Obi', recorded_at: '2026-12-05T09:00:00Z' };
const SCOPE: ScopeRecord = { id: 3, ...AT, design_deliverables: [T('UX')], development_deliverables: [], modules: [T('Learning')], out_of_scope: ['Native apps'], source_ids: [4], drafted_by_agent: true };
const ESTIMATES: EstimatesRecord = {
  id: 5, ...AT, for_current_scope: true, milestones_drafted_by_agent: true,
  roles: [{ role_key: 'pm_ba', role: 'PM / BA', days: '100', proof_evidence_id: 8, rfp_contribution_id: null, source_party: 'Engineering lead' }],
  running_costs: { infrastructure: '0', qa_operations: '0', ai: '0', third_party_apis: '0', security_testing: '0', maintenance: '0' },
  milestones: [{ name: 'Design', start_week: 1, end_week: 3 }, { name: 'Build', start_week: 3, end_week: 12 }],
};

function read(patch: Partial<SowRead> = {}): SowRead {
  return {
    expected_revision: 4, case_revision: 31, path: 'direct', path_label: 'Direct proposal', psl_layout: true, bid_document: null, stations: [], current_station: null, next_step: null, waiting: null,
    can_record: true, record_reason: null, scope: null, estimates: null, roles: [{ key: 'pm_ba', name: 'PM / BA' }], roles_problem: null,
    running_cost_labels: [{ key: 'infrastructure', label: 'Infrastructure running cost' }, { key: 'qa_operations', label: 'QA running cost' }, { key: 'ai', label: 'AI cost' }],
    team_inputs: [], proposal_id: null, proposal_number: null, total: null, proposal_reason: 'No proposal is ready yet.', split: null, split_locked: false,
    overview: null, blockers: [], closure: null, sources: [], document_version_id: null, pdf_url: null, bid: null, can_prepare_bid_price: false, ...patch,
  };
}
const ctx: LineContext = { workId: 77, caseId: '00000000-0000-4000-8000-000000000001', revision: 4, caseRevision: 31 };

afterEach(() => {
  cleanup();
  resetScopedWriteLocks();
});

describe('the line panel', () => {
  it('names the path and says the records, the total and what the line waits for', () => {
    const d = read({ path: 'rfp', path_label: 'Answering a client RFP', scope: SCOPE, estimates: ESTIMATES, total: '₦20,790,000', proposal_id: 12, proposal_number: 1, proposal_reason: null, split: { id: 9, ...AT, billing_stages: STAGES }, waiting: 'Bid outcome: the SOW is prepared once the bid is won.' });
    const s = JSON.stringify(sowSections(d));
    expect(s).toContain('Answering a client RFP');
    expect(s).toContain('1 deliverables · 1 modules · 1 out of scope');
    expect(s).toContain('12 weeks');
    expect(s).toContain('₦20,790,000');
    expect(s).toContain('30% Upfront · 40% Before UAT · 30% Go-live');
    expect(s).toContain('Bid outcome');
  });
  it('says when the approved price changed after the bid response was sent, and offers the bid price once approved', () => {
    const s = JSON.stringify(sowSections(read({ path: 'rfp', path_label: 'Answering a client RFP', bid: { sent: '₦20,790,000', approved: '₦21,000,000', differs: true } })));
    expect(s).toContain('The price changed after the bid response was sent: ₦20,790,000 sent, ₦21,000,000 now');
    const [, bid] = sowCommands(read({ can_prepare_bid_price: true }), ctx);
    expect(bid.id).toBe(IDS.bidPrice);
    expect(bid.body({})).toMatchObject({ action: 'bid_price', expected_revision: 4, case_revision: 31 });
  });
  it('keeps an unknown total unknown and shows a recorded closure with its reason', () => {
    const s = JSON.stringify(sowSections(read({ closure: { kind: 'client_declined', reason: 'Budget moved', at: '2026-12-05T10:00:00Z' } })));
    expect(s).toContain('Unknown');
    expect(s).toContain('The client declined the proposal');
    expect(s).toContain('Budget moved');
  });
  it('offers each station’s save in order, and the billing split only before decisions', () => {
    expect(sowCommands(read({ can_record: false }), ctx)).toEqual([]);
    expect(sowCommands(read(), ctx).map((c) => c.id)).toEqual([IDS.scope]);
    const all = read({ scope: SCOPE, estimates: ESTIMATES, proposal_id: 12, proposal_reason: null });
    expect(sowCommands(all, ctx).map((c) => c.id)).toEqual([IDS.scope, IDS.estimates, IDS.split, IDS.overview]);
    const split = sowCommands(all, ctx).find((c) => c.id === IDS.split)!;
    expect(split.body({ billing_stages: STAGES })).toMatchObject({ action: 'billing_split', proposal_id: 12, predecessor_id: null, expected_revision: 4 });
    expect(sowCommands({ ...all, split_locked: true }, ctx).map((c) => c.id)).not.toContain(IDS.split);
  });
});

describe('checks before sending', () => {
  it('the billing split must add up to exactly 100%', () => {
    expect(hundredths('12.5')).toBe(1250);
    expect(hundredths('1.005')).toBeNull();
    expect(stagesTotal(STAGES)).toEqual({ text: 'Adds up to 100%', exact: true });
    expect(splitHeld(STAGES)).toBeNull();
    expect(splitHeld(STAGES.slice(1))).toBe('Adds up to 70% (must be 100%).');
  });
  it('the scope needs a deliverable, a module and what is out of scope', () => {
    const form = scopeForm(SCOPE);
    expect(scopeHeld(form)).toBeNull();
    expect(scopeHeld({ ...form, out_of_scope: ' \n ' })).toBe('List what is out of scope, one item per line.');
    expect(scopeBody(form).out_of_scope).toEqual(['Native apps']);
  });
  it('estimates keep their proof, need days above 0 and weeks in order', () => {
    const form = estimatesForm(ESTIMATES, ['infrastructure', 'qa_operations', 'ai']);
    expect(estimatesHeld(form)).toBeNull();
    expect(estimatesBody(form).roles[0]).toEqual({ role_key: 'pm_ba', days: '100', proof_evidence_id: 8, proof_upload_id: null, rfp_contribution_id: null, source_party: 'Engineering lead' });
    expect(estimatesHeld({ ...form, roles: [{ ...form.roles[0], days: '0' }] })).toContain('above 0');
    expect(estimatesHeld({ ...form, roles: [{ ...form.roles[0], proof: 'upload', upload_id: null }] })).toContain('Attach the team lead’s estimate');
    expect(estimatesHeld({ ...form, milestones: [{ name: 'Build', start_week: '5', end_week: '2' }] })).toContain('start week and an end week');
  });
  it('the overview needs a brief, an overview and objectives', () => {
    expect(overviewHeld({ brief: '', overview: 'x', objectives: [T('A')], source_ids: [], drafted_by_agent: false })).toBe('Write the one-line brief for the cover.');
    expect(overviewHeld({ brief: 'b', overview: 'x', objectives: [T('A')], source_ids: [], drafted_by_agent: false })).toBeNull();
  });
});

describe('the forms', () => {
  it('saves the billing split to the line’s route', async () => {
    const fetchStub = vi.fn<(request: Request) => Promise<Response>>(async () => new Response('{}', { status: 201, headers: { 'Content-Type': 'application/json' } }));
    vi.stubGlobal('fetch', fetchStub);
    setCsrfToken('t');
    const d = read({ scope: SCOPE, estimates: ESTIMATES, proposal_id: 12, proposal_reason: null, split: { id: 9, ...AT, billing_stages: STAGES } });
    render(
      <ToastProvider>
        <SowActions readback={d} ctx={ctx} commands={sowCommands(d, ctx)} reload={async () => null} onAccessLost={() => undefined} />
      </ToastProvider>,
    );
    expect(screen.getByText('Direct proposal')).toBeTruthy();
    expect(screen.getByRole('button', { name: /Ask Tola to propose the scope/ })).toBeTruthy();
    expect(screen.getByText('Adds up to 100%')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /Save the billing split/ }));
    await vi.waitFor(() => expect(fetchStub).toHaveBeenCalled());
    const request = fetchStub.mock.calls[0][0];
    expect(new URL(request.url).pathname).toBe('/api/v1/work/77/sow');
    expect(JSON.parse(await request.text())).toMatchObject({ action: 'billing_split', billing_stages: STAGES, predecessor_id: 9 });
    vi.unstubAllGlobals();
  });
  it('shows a fixed billing split once decisions have started', () => {
    const d = read({ scope: SCOPE, estimates: ESTIMATES, proposal_id: 12, proposal_reason: null, split: { id: 9, ...AT, billing_stages: STAGES }, split_locked: true });
    render(
      <ToastProvider>
        <SowActions readback={d} ctx={ctx} commands={sowCommands(d, ctx)} reload={async () => null} onAccessLost={() => undefined} />
      </ToastProvider>,
    );
    expect(screen.getByText(/billing split is fixed/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Add billing stage/ })).toBeNull();
  });
});
