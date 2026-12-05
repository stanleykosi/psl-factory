// @vitest-environment jsdom
// 5 Dec 2026: the client SOW in PSL's layout on the costing work: what the panel says, what stops the save (billing stages
// adding up to 100%, out of scope, milestones by week), the save body and the form that sends it.
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { EMPTY_FORM, formFrom, formHeld, hundredths, IDS, payload, sowCommands, sowSections, stagesTotal, type SowInputs, type SowRead } from '@/features/costing/sow';
import { SowActions } from '@/features/costing/SowActions';
import type { LineContext } from '@/features/workspace/adapter';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

const STAGES = [
  { name: 'Upfront', percent: '30', trigger: 'Before commencement' },
  { name: 'Before UAT', percent: '40', trigger: 'Before User Acceptance Testing (UAT)' },
  { name: 'Go-live', percent: '30', trigger: 'Upon go-live' },
];
const T = (title: string) => ({ title, description: `${title}: what the client receives.` });
const INPUTS: SowInputs = {
  id: 9, recorded_by: 'Ada Obi', recorded_at: '2026-12-05T09:00:00Z', brief: 'A brief.', overview: 'An overview.',
  objectives: [T('Design')], design_deliverables: [T('UX')], development_deliverables: [], modules: [T('Learning')],
  milestones: [{ name: 'Design', start_week: 1, end_week: 3 }, { name: 'Build', start_week: 3, end_week: 12 }],
  billing_stages: STAGES, out_of_scope: ['Native apps'], source_ids: [4], drafted_by_agent: true,
};

function read(patch: Partial<SowRead> = {}): SowRead {
  return {
    expected_revision: 4, case_revision: 31, proposal_id: 12, proposal_number: 1, inputs: null, can_record: true, record_reason: null,
    stages_locked: false, blockers: [], total: '₦20,790,000', psl_layout: true, sources: [], document_version_id: null, pdf_url: null, ...patch,
  };
}
const ctx: LineContext = { workId: 77, caseId: '00000000-0000-4000-8000-000000000001', revision: 4, caseRevision: 31 };

afterEach(() => {
  cleanup();
  resetScopedWriteLocks();
});

describe('the SOW panel', () => {
  it('says the total, billing structure, duration and what still stops the SOW', () => {
    const s = JSON.stringify(sowSections(read({ inputs: INPUTS, blockers: ['Add the organisation’s office address in Setup.'] })));
    expect(s).toContain('₦20,790,000');
    expect(s).toContain('30% Upfront · 40% Before UAT · 30% Go-live');
    expect(s).toContain('12 weeks');
    expect(s).toContain('drafted by Tola');
    expect(s).toContain('office address in Setup');
  });
  it('keeps an unknown total unknown', () => {
    expect(JSON.stringify(sowSections(read({ total: null })))).toContain('Unknown');
  });
  it('offers the save only to the PM, naming the details it replaces', () => {
    expect(sowCommands(read({ can_record: false }), ctx)).toEqual([]);
    const [save] = sowCommands(read({ inputs: INPUTS }), ctx);
    expect(save.id).toBe(IDS.save);
    const body = save.body({ brief: 'x' });
    expect(body).toMatchObject({ proposal_id: 12, predecessor_id: 9, expected_revision: 4, case_revision: 31, brief: 'x' });
    expect(body).not.toHaveProperty('action');
    expect(typeof body.operation_key).toBe('string');
  });
});

describe('the SOW details are checked before sending', () => {
  it('billing stages must add up to exactly 100%', () => {
    expect(hundredths('12.5')).toBe(1250);
    expect(hundredths('1.005')).toBeNull();
    expect(stagesTotal(STAGES)).toEqual({ text: 'Adds up to 100%', exact: true });
    expect(stagesTotal(STAGES.slice(0, 2))?.text).toBe('Adds up to 70% (must be 100%)');
    const form = formFrom(INPUTS);
    expect(formHeld(form)).toBeNull();
    expect(formHeld({ ...form, billing_stages: STAGES.slice(1) })).toBe('Adds up to 70% (must be 100%).');
    expect(formHeld({ ...form, out_of_scope: ' \n ' })).toBe('List what is out of scope, one item per line.');
    expect(formHeld({ ...form, milestones: [{ name: 'Build', start_week: '5', end_week: '2' }] })).toContain('start week and an end week');
    expect(formHeld(EMPTY_FORM)).toBe('Write the one-line brief for the cover.');
  });
  it('a draft from Tola keeps the stages already typed and the save sends whole weeks', () => {
    const draft = { ...INPUTS, billing_stages: [] };
    const form = formFrom(draft, STAGES);
    expect(form.billing_stages).toEqual(STAGES);
    expect(payload(form).milestones).toEqual([{ name: 'Design', start_week: 1, end_week: 3 }, { name: 'Build', start_week: 3, end_week: 12 }]);
    expect(payload(form).out_of_scope).toEqual(['Native apps']);
  });
});

describe('the form', () => {
  it('saves the PM’s details to the SOW route', async () => {
    const fetchStub = vi.fn<(request: Request) => Promise<Response>>(async () => new Response('{}', { status: 201, headers: { 'Content-Type': 'application/json' } }));
    vi.stubGlobal('fetch', fetchStub);
    setCsrfToken('t');
    const d = read({ inputs: INPUTS });
    render(
      <ToastProvider>
        <SowActions readback={d} ctx={ctx} commands={sowCommands(d, ctx)} reload={async () => null} onAccessLost={() => undefined} />
      </ToastProvider>,
    );
    expect(screen.getByRole('button', { name: /Ask Tola to draft/ })).toBeTruthy();
    expect(screen.getByText('Adds up to 100%')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /Save the SOW details/ }));
    await vi.waitFor(() => expect(fetchStub).toHaveBeenCalled());
    const request = fetchStub.mock.calls[0][0];
    expect(new URL(request.url).pathname).toBe('/api/v1/work/77/sow');
    expect(JSON.parse(await request.text())).toMatchObject({ billing_stages: STAGES, out_of_scope: ['Native apps'], predecessor_id: 9 });
    vi.unstubAllGlobals();
  });
  it('fixes the billing stages once approvals have started', () => {
    const d = read({ inputs: INPUTS, stages_locked: true });
    render(
      <ToastProvider>
        <SowActions readback={d} ctx={ctx} commands={sowCommands(d, ctx)} reload={async () => null} onAccessLost={() => undefined} />
      </ToastProvider>,
    );
    expect(screen.getByText(/billing stages are fixed/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Add billing stage/ })).toBeNull();
  });
});
