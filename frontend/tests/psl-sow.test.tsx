// @vitest-environment jsdom
// 5 Dec 2026: the Costing line in PSL's way of working: the path in plain words, the line's records and what it waits for,
// the checks before sending (scope, estimates as people and days, a billing split adding up to 100%, the SOW overview), the bodies
// and the forms that send them.
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import {
  estimatesBody,
  estimatesForm,
  estimatesHeld,
  indicativeWeeks,
  NEW_ROLE,
  totalDays,
  withEstimateDraft,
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
  id: 5, ...AT, for_current_scope: true, milestones_drafted_by_agent: true, confirmed_by: 'Ada Obi', confirmed_at: '2026-12-05T09:00:00Z', indicative_weeks: 20,
  roles: [{ role_key: 'pm_ba', role: 'PM / BA', people: 2, days_each: '50', total_days: '100', reason: 'Runs the project', proposed_by: 'tola', proof_evidence_id: 8, rfp_contribution_id: null, source_party: 'Engineering lead' }],
  running_costs: { infrastructure: '0', qa_operations: '0', ai: '0', third_party_apis: '0', security_testing: '0', maintenance: '0' },
  milestones: [{ name: 'Design', start_week: 1, end_week: 3 }, { name: 'Build', start_week: 3, end_week: 12 }],
};

function read(patch: Partial<SowRead> = {}): SowRead {
  return {
    expected_revision: 4, case_revision: 31, path: 'direct', path_label: 'Direct proposal', psl_layout: true, bid_document: null, stations: [], current_station: null, next_step: null, waiting: null,
    can_record: true, record_reason: null, scope: null, estimates: null, roles: [{ key: 'pm_ba', name: 'PM / BA' }], roles_problem: null, working_days: 20,
    running_cost_labels: [{ key: 'infrastructure', label: 'Infrastructure running cost' }, { key: 'qa_operations', label: 'QA running cost' }, { key: 'ai', label: 'AI cost' }],
    proposal_id: null, proposal_number: null, total: null, proposal_reason: 'No proposal is ready yet.', split: null, split_locked: false, suggested_billing_stages: [],
    overview: null, prepared_by: null, changes_asked: null, blockers: [], closure: null, sources: [], document_version_id: null, pdf_url: null, bid: null, can_prepare_bid_price: false, bid_outcome: null, ...patch,
  };
}
const ctx: LineContext = { workId: 77, caseId: '00000000-0000-4000-8000-000000000001', revision: 4, caseRevision: 31 };

afterEach(() => {
  cleanup();
  resetScopedWriteLocks();
});

describe('the line panel', () => {
  it('names the path and says the records, the total and what the line waits for', () => {
    const d = read({ path: 'rfp', path_label: 'Answering a client RFP', scope: SCOPE, estimates: ESTIMATES, total: '₦20,790,000', proposal_id: 12, proposal_number: 1, proposal_reason: null, split: { id: 9, ...AT, billing_stages: STAGES, price_level: 'standard' }, waiting: 'Bid outcome: the SOW is prepared once the bid is won.' });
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
  it('says Save the SOW overview before it is saved and Save changes after (7 Dec: the PM\u2019s turn ends at the save)', () => {
    const all = read({ scope: SCOPE, estimates: ESTIMATES, proposal_id: 12, proposal_reason: null });
    expect(sowCommands(all, ctx).find((c) => c.id === IDS.overview)!.label).toBe('Save the SOW overview');
    const saved = { ...all, overview: { id: 1, ...AT, brief: 'b', overview: 'o', objectives: [], source_ids: [], drafted_by_agent: true } } as SowRead;
    expect(sowCommands(saved, ctx).find((c) => c.id === IDS.overview)!.label).toBe('Save changes to the overview');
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
  it('estimates are people x days each, need days above 0 and weeks in order', () => {
    const form = estimatesForm(ESTIMATES, ['infrastructure', 'qa_operations', 'ai']);
    expect(estimatesHeld(form)).toBeNull();
    expect(estimatesBody(form).roles[0]).toEqual({
      role_key: 'pm_ba', people: 2, days_each: '50', reason: 'Runs the project', proposed_by: 'tola',
    });
    expect(totalDays(form.roles[0])).toBe('100');
    expect(totalDays({ people: '2', days_each: '12.5' })).toBe('25');
    expect(totalDays({ people: '3', days_each: '0.333' })).toBe('0.999');
    expect(totalDays({ people: '', days_each: '5' })).toBeNull();
    expect(estimatesHeld({ ...form, roles: [{ ...form.roles[0], days_each: '0' }] })).toContain('above 0');
    expect(estimatesHeld({ ...form, roles: [{ ...form.roles[0], people: '0' }] })).toContain('number of people');
    expect(estimatesHeld({ ...form, milestones: [{ name: 'Build', start_week: '5', end_week: '2' }] })).toContain('start week and an end week');
  });
  it('a row takes no proof: the confirmation is the record, and an older estimate with proof still reads', () => {
    const row = { ...NEW_ROLE, role_key: 'qa', people: '1', days_each: '10' };
    const form = { ...estimatesForm(null, ['infrastructure']), roles: [row], running_costs: { infrastructure: '0' } };
    expect(estimatesHeld(form)).toBeNull();
    expect(Object.keys(estimatesBody(form).roles[0]).sort()).toEqual(['days_each', 'people', 'proposed_by', 'reason', 'role_key']);
    expect(estimatesForm(ESTIMATES, ['ai']).roles[0]).toMatchObject({ role_key: 'pm_ba', people: '2', days_each: '50' });
  });
  it('an empty running cost blocks the confirmation: enter 0 if there is none', () => {
    const form = estimatesForm(ESTIMATES, ['infrastructure', 'qa_operations', 'ai']);
    expect(estimatesHeld({ ...form, running_costs: { ...form.running_costs, ai: '' } }, { ai: 'AI cost' })).toBe('AI cost: enter 0 if there is none.');
    expect(estimatesHeld({ ...form, running_costs: { ...form.running_costs, ai: '0' } })).toBeNull();
    expect(estimatesForm(null, ['ai']).running_costs).toEqual({ ai: '' });
  });
  it('Tola’s proposal fills the rows and only the running costs she could justify; the milestones stay', () => {
    const base = { ...estimatesForm(null, ['infrastructure', 'ai']), milestones: [{ name: 'Build', start_week: '1', end_week: '4' }] };
    const form = withEstimateDraft(base, { roles: [{ role_key: 'developer', people: 2, days_each: '45', reason: 'Two developers' }], running_costs: { infrastructure: '250000', ai: '' } });
    expect(form.roles).toHaveLength(1);
    expect(form.roles[0]).toMatchObject({ role_key: 'developer', people: '2', days_each: '45', proposed_by: 'tola' });
    expect(form.running_costs).toEqual({ infrastructure: '250000', ai: '' });
    expect(form.milestones).toHaveLength(1);
    expect(estimatesHeld(form, { ai: 'AI cost' })).toBe('AI cost: enter 0 if there is none.');
  });
  it('the indicative duration is the longest role’s days each in weeks at the card’s working days', () => {
    const rows = [{ people: '2', days_each: '45' }, { people: '1', days_each: '60' }];
    expect(indicativeWeeks(rows, 20)).toBe(12);
    expect(indicativeWeeks([{ people: '1', days_each: '21' }], 20)).toBe(5);
    expect(indicativeWeeks(rows, null)).toBeNull();
    expect(indicativeWeeks([], 20)).toBeNull();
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
    const d = read({ current_station: 'split', scope: SCOPE, estimates: ESTIMATES, proposal_id: 12, proposal_reason: null, split: { id: 9, ...AT, billing_stages: STAGES, price_level: 'standard' } });
    render(
      <ToastProvider>
        <SowActions readback={d} ctx={ctx} commands={sowCommands(d, ctx)} reload={async () => null} onAccessLost={() => undefined} />
      </ToastProvider>,
    );
    
    expect(screen.getAllByText('✓ Adds to 100%').length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('button', { name: /Save the billing split/ }));
    await vi.waitFor(() => expect(fetchStub.mock.calls.some(([r]) => r.method === 'POST')).toBe(true));
    const request = fetchStub.mock.calls.find(([r]) => r.method === 'POST')![0];
    expect(new URL(request.url).pathname).toBe('/api/v1/work/77/sow');
    expect(JSON.parse(await request.text())).toMatchObject({ action: 'billing_split', billing_stages: STAGES, predecessor_id: 9 });
    vi.unstubAllGlobals();
  });
  it('shows a fixed billing split once decisions have started', () => {
    const d = read({ current_station: 'split', scope: SCOPE, estimates: ESTIMATES, proposal_id: 12, proposal_reason: null, split: { id: 9, ...AT, billing_stages: STAGES, price_level: 'standard' }, split_locked: true });
    render(
      <ToastProvider>
        <SowActions readback={d} ctx={ctx} commands={sowCommands(d, ctx)} reload={async () => null} onAccessLost={() => undefined} />
      </ToastProvider>,
    );
    expect(screen.getByText(/billing split is fixed/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Add a billing step/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /Save the billing split/ })).toBeNull();
  });
  it('asks Tola again with the fresh version when the work moved on after the last save, says what is missing and shows PSL to confirm (finding 33)', async () => {
    const milestones = { kind: 'milestones', draft: { milestones: [{ name: 'Build', start_week: 1, end_week: 4 }], source_ids: [] }, sources: [] };
    const sent: Record<string, unknown>[] = [];
    const fetchStub = vi.fn<(request: Request) => Promise<Response>>(async (request) => {
      if (!request.url.endsWith('/draft')) return new Response('{}', { status: 201, headers: { 'Content-Type': 'application/json' } });
      const body = await request.json();
      sent.push(body);
      if (body.expected_revision === ctx.revision) return new Response(JSON.stringify({ code: 'conflict', message: 'This work changed since the page loaded.' }), { status: 409, headers: { 'Content-Type': 'application/json' } });
      return new Response(JSON.stringify(milestones), { status: 200, headers: { 'Content-Type': 'application/json' } });
    });
    vi.stubGlobal('fetch', fetchStub);
    setCsrfToken('t');
    const d = read({ scope: SCOPE, estimates: ESTIMATES, current_station: 'estimates' });
    const reload = vi.fn(async () => ({ revision: 999, case_revision: 888 }) as never);
    render(
      <ToastProvider>
        <SowActions readback={{ ...d, estimates: { ...ESTIMATES, milestones: [], running_costs: {} as never } }} ctx={ctx} commands={sowCommands(d, ctx)} reload={reload} onAccessLost={() => undefined} />
      </ToastProvider>,
    );
    expect(screen.getByText(/add them, or ask Tola to plan them/)).toBeTruthy();
    expect(screen.getAllByPlaceholderText('PSL to confirm').length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('button', { name: /Ask Tola to plan the milestones/ }));
    await vi.waitFor(() => expect(sent).toHaveLength(2));
    expect(reload).toHaveBeenCalledTimes(1);
    expect(sent[1]).toMatchObject({ expected_revision: 999, case_revision: 888, kind: 'milestones' });
    expect(screen.queryByText(/refresh this work/i)).toBeNull();
    vi.unstubAllGlobals();
  });
  it('asks Tola for the estimate, shows people, days each, total days and why, and confirms what the PM left', async () => {
    const draft = {
      kind: 'estimates',
      draft: { roles: [{ role_key: 'pm_ba', people: 2, days_each: '20', reason: 'Two for the modules' }], running_costs: { infrastructure: '250000', qa_operations: '', ai: '' }, source_ids: [], drafted_by_agent: true },
      sources: [],
    };
    const fetchStub = vi.fn<(request: Request) => Promise<Response>>(async (request) =>
      new Response(request.url.endsWith('/draft') ? JSON.stringify(draft) : '{}', { status: request.url.endsWith('/draft') ? 200 : 201, headers: { 'Content-Type': 'application/json' } }),
    );
    vi.stubGlobal('fetch', fetchStub);
    setCsrfToken('t');
    const d = read({ scope: SCOPE, current_station: 'estimates' });
    render(
      <ToastProvider>
        <SowActions readback={d} ctx={ctx} commands={sowCommands(d, ctx)} reload={async () => null} onAccessLost={() => undefined} />
      </ToastProvider>,
    );
    expect(screen.getByRole('button', { name: /Confirm estimate/ }).hasAttribute('disabled')).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: /Ask Tola to propose the estimate/ }));
    await screen.findByText('40 d');
    expect((screen.getByRole('textbox', { name: 'People' }) as HTMLInputElement).value).toBe('2');
    expect((screen.getByRole('textbox', { name: 'Days each' }) as HTMLInputElement).value).toBe('20');
    fireEvent.click(screen.getByRole('button', { name: 'Why?' }));
    expect(screen.getByText('Two for the modules')).toBeTruthy(); // Tola's reason, read in the row under the role (7 Dec 2026: no edit box)
    expect(screen.getByText('≈ 4 weeks')).toBeTruthy();
    expect(screen.getByText(/Longest role is 20 days/)).toBeTruthy();
    expect((screen.getByLabelText(/Cloud infrastructure|Infrastructure running cost/) as HTMLInputElement).value).toBe('250,000'); // grouped on screen; the body sent stays 250000
    expect(screen.getByRole('button', { name: /Confirm estimate/ }).hasAttribute('disabled')).toBe(true); // two running costs still empty
    for (const name of [/QA running cost/, /AI cost/]) fireEvent.change(screen.getByLabelText(name), { target: { value: '0' } });
    fireEvent.click(screen.getByRole('button', { name: /Confirm estimate/ }));
    const writes = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST' && !r.url.endsWith('/draft'));
    await vi.waitFor(() => expect(writes().length).toBe(1));
    const body = JSON.parse(await writes()[0][0].text());
    expect(body).toMatchObject({ action: 'estimates', running_costs: { infrastructure: '250000', qa_operations: '0', ai: '0' } });
    expect(body.roles[0]).toMatchObject({ role_key: 'pm_ba', people: 2, days_each: '20', reason: 'Two for the modules', proposed_by: 'tola' });
    expect(body.roles[0]).not.toHaveProperty('proof_evidence_id');
    vi.unstubAllGlobals();
  });
});
