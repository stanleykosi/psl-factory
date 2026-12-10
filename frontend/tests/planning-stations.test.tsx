// @vitest-environment jsdom
// L05 Planning on the station boards (10 Dec 2026): Plan, Baseline agreed, Hand off to delivery. The fetch stand-in is the engagement/planning
// mock itself (mock/engagement-live.mjs), so the reads and the two writes (confirm the plan, agree the baseline) are its own shapes.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { dayWords, invoiceRows, phaseRows, type Schedule } from '@/features/engagement/planningModel';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { ENGAGEMENT_PATH, engagementLive, resetEngagementLive } from '../mock/engagement-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/4655', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Camala Chelsea', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const sent = async () => Promise.all(fetchStub.mock.calls.filter(([r]) => r.method === 'POST').map(async ([r]) => ({ path: new URL(r.url).pathname, body: JSON.parse(await r.clone().text()) as Record<string, unknown> })));
const phoneWidth = () => vi.stubGlobal('matchMedia', (q: string) => ({ matches: q.includes('max-width'), media: q, addEventListener: () => {}, removeEventListener: () => {} }));

beforeEach(() => {
  resetScopedWriteLocks();
  resetEngagementLive();
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
    if (!ENGAGEMENT_PATH.test(url.pathname)) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
    const rawBytes = request.method === 'POST' ? Buffer.from(await request.clone().text()) : undefined;
    const [status, body] = engagementLive({ method: request.method.toLowerCase(), url, scenario: undefined, csrfOk: request.headers.get('X-CSRFToken') === 't', persona: 'finance_lead', rawBytes }) as [number, unknown];
    return json(status, body);
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const open = async (id: number, wait: RegExp | string = /Tola’s plan/) => {
  render(
    <ToastProvider>
      <LiveWorkItemView id={String(id)} tab="overview" />
    </ToastProvider>,
  );
  await screen.findAllByText(wait);
  await screen.findAllByLabelText('Receipt');
};
const bar = () => screen.getByRole('list', { name: /Planning stations in order/ });

describe('the plan table from Tola’s phases', () => {
  const phase = (origin: number, name: string, weeks: number, stage: number | null) => ({ origin, phase: name, milestone: name, weeks, stage, why: '' });
  const schedule: Schedule = {
    planned_start: '2027-01-11',
    weeks: 6,
    milestones: [
      { name: 'Designs approved', start_week: 1, end_week: 2 },
      { name: 'Pilot live', start_week: 3, end_week: 6 },
    ],
    billing_stages: [
      { name: 'Contract signed', percent: '30', trigger: 'SOW signed', amount: null },
      { name: 'Pilot live', percent: '70', trigger: 'Pilot live', amount: null },
    ],
    sow_total: null,
    initial_stage: 0,
    tola_phases: [phase(0, 'Designs approved', 2, null), phase(1, 'Pilot live', 4, 1)],
    planned_milestones: [],
    confirmed: null,
    agreed: null,
    handed_at: null,
  };
  const phases = schedule.tola_phases;

  it('a milestone starts on the Monday of its first week and is due on the Friday of its last; its billing stage is the one its phase carries', () => {
    const [invoice] = invoiceRows(schedule);
    const [first, second] = phaseRows(schedule, phases);
    expect([invoice.name, invoice.invoiceOnly, invoice.starts, invoice.due, invoice.stage]).toEqual(['Contract signed', true, null, null, { name: 'Contract signed', percent: '30' }]);
    expect([first.weeks, first.starts, first.due, first.stage]).toEqual([2, '2027-01-11', '2027-01-22', null]);
    expect([second.weeks, second.starts, second.due, second.stage]).toEqual([4, '2027-01-25', '2027-02-19', { name: 'Pilot live', percent: '70' }]);
    expect(dayWords('2027-01-22')).toBe('22 Jan');
    expect(dayWords('2027-01-22', true)).toBe('22 Jan 2027');
  });

  it('no planned start means no dates, never a guessed one', () => {
    const rows = phaseRows({ ...schedule, planned_start: null }, phases);
    expect(rows.map((r) => [r.starts, r.due])).toEqual([[null, null], [null, null]]);
  });

  it('no stage due at the SOW signing means no initial row', () => {
    expect(invoiceRows({ ...schedule, initial_stage: null })).toEqual([]);
  });
});

describe('Plan, then Baseline agreed, then Hand off to delivery', () => {
  it('Plan draws Costing’s milestones as rows, and confirming moves the page to the baseline', async () => {
    await open(4655);
    expect(within(bar()).getAllByRole('listitem')).toHaveLength(3);
    for (const name of ['Plan', 'Baseline agreed', 'Hand off to delivery']) expect(bar().textContent).toContain(name);
    expect(within(bar()).getByText('Your turn')).toBeTruthy();
    const row = (name: string) => screen.getByRole('group', { name });
    expect(row('Designs approved').textContent).toContain('11 Jan');
    expect(row('Designs approved').textContent).toContain('22 Jan');
    expect(row('Pilot live').textContent).toContain('8 Mar');
    expect(row('Pilot live').textContent).toContain('Pilot live · 40%');
    expect(row('Contract signed').textContent).toContain('Contract signed (invoice stage, already due)');
    // the summary
    const receipt = screen.getByLabelText('Receipt');
    expect(within(receipt).getByText('12 wks')).toBeTruthy();
    expect(within(receipt).getByText('₦28,600,000 matches the SOW')).toBeTruthy();
    expect(within(receipt).getByText('3 of 3')).toBeTruthy();
    // the PM changes the plan in place (planning-edit.test.tsx); there are no Keep / Edit buttons
    expect(screen.queryByRole('button', { name: /^Keep$|^Edit$/ })).toBeNull();
    // nothing was changed, so confirming sends only the confirmation
    fireEvent.click(screen.getByRole('button', { name: 'Confirm plan' }));
    await screen.findByText('Did the client agree the plan?');
    expect(await sent()).toEqual([{ path: '/api/v1/projects/00000000-0000-4000-8000-000000004655/planning', body: { action: 'confirm_plan', packet_id: 55, revision: 89 } }]);
    expect(within(bar()).getAllByText('Done')).toHaveLength(1);
  });

  it('rows follow the row rules: × is last after Why?, no source chips, the reason is Tola’s, nothing shifts when it opens', async () => {
    await open(4655);
    const row = screen.getByRole('group', { name: 'Pilot live' });
    expect(row.lastElementChild?.getAttribute('aria-label')).toBe('Remove Pilot live');
    expect(row.lastElementChild?.previousElementSibling?.textContent).toBe('Why?');
    expect(row.querySelector('.sl-source__chip')).toBeNull();
    const before = row.className;
    fireEvent.click(within(row).getByRole('button', { name: 'Why? Pilot live' }));
    expect(screen.getByText(/No team days are tied to pilot, so Tola allows 1 week \(PSL to confirm\)\./)).toBeTruthy();
    expect(row.className).toBe(before);
  });

  it('a person who cannot confirm the plan reads the milestones and gets nothing to change', async () => {
    await open(4659, /Baseline agreed · delivery has the plan/);
    fireEvent.click(within(bar()).getByRole('button', { name: /^01.*Plan/ }));
    const row = screen.getByRole('group', { name: 'Pilot live' });
    expect(row.textContent).toContain('Pilot live · 40%');
    expect(row.lastElementChild?.textContent).toBe('Why?');
    expect(screen.queryByRole('textbox', { name: 'Phase' })).toBeNull();
    expect(screen.queryByRole('button', { name: /Add a phase|^Remove/ })).toBeNull();
    fireEvent.click(within(row).getByRole('button', { name: 'Why? Pilot live' }));
    expect(screen.getByText(/The plan is confirmed; a later change goes through Request a change\./)).toBeTruthy();
  });

  it('Baseline agreed: the button says what is missing, then records the method, signer and the two places, and the page moves to the hand-off', async () => {
    await open(4655);
    fireEvent.click(screen.getByRole('button', { name: 'Confirm plan' }));
    await screen.findByText('Did the client agree the plan?');
    const record = screen.getByRole('button', { name: 'Record baseline agreed' });
    expect((record as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText('Choose how the client agreed.')).toBeTruthy();
    // Tola’s proposal and what it rests on are shown; the signer is filled from Costing
    expect(screen.getAllByText('Costing and SOW approved').length).toBeGreaterThan(0);
    expect((screen.getByLabelText('Who agreed') as HTMLInputElement).value).toBe('Dominion Obafemi');
    // a signed copy asks where in the document; agreed by email asks for nothing more (the signed SOW in Costing is the place)
    fireEvent.click(screen.getByRole('radio', { name: 'Signed copy (PDF)' }));
    fireEvent.change(screen.getByLabelText('SOW signed at'), { target: { value: 'SOW, page 9' } });
    expect((screen.getByRole('button', { name: 'Record baseline agreed' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole('radio', { name: 'Agreed by email' }));
    expect(screen.queryByLabelText('SOW signed at')).toBeNull();
    expect(screen.queryByLabelText('PRD signed at')).toBeNull();
    await waitFor(() => expect((screen.getByRole('button', { name: 'Record baseline agreed' }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole('button', { name: 'Record baseline agreed' }));
    await screen.findByText(/Baseline agreed · delivery has the plan|Hand off to delivery · when/);
    const writes = await sent();
    expect(writes[1].body).toEqual({ action: 'agree_baseline', revision: 90, method: 'email', sow_locator: '', prd_locator: '', signer_name: 'Dominion Obafemi' });
    expect(within(bar()).getAllByText('Done')).toHaveLength(2);
    // what the product cannot do yet is not drawn: no proof upload, title, date or "asked for changes" here
    expect(screen.queryByRole('radio', { name: /Asked for changes/ })).toBeNull();
  });

  it('every station is clickable; a past one reads the record and offers nothing to change', async () => {
    await open(4659, /Baseline agreed · delivery has the plan/);
    expect(within(bar()).getAllByText('Done')).toHaveLength(3);
    // the hand-off receipt
    expect(screen.getByText('Baseline locked')).toBeTruthy();
    expect(screen.getByText('Delivery record created')).toBeTruthy();
    expect(screen.getByText(/Version 3 · Agreed by Funmi Adeyemi \(Ibadan Dairies\), recorded by Camala Chelsea/)).toBeTruthy();
    fireEvent.click(within(bar()).getByRole('button', { name: /^01.*Plan/ }));
    expect(screen.getByText('CONFIRMED')).toBeTruthy();
    expect(screen.getByText(/Confirmed by Camala Chelsea/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Confirm plan' })).toBeNull();
    fireEvent.click(within(bar()).getByRole('button', { name: /^02.*Baseline agreed/ }));
    expect(screen.getByText(/Agreed by Funmi Adeyemi \(Ibadan Dairies\), recorded by Camala Chelsea/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Record baseline agreed' })).toBeNull();
    expect(screen.queryByLabelText('Who agreed')).toBeNull();
    expect((await sent()).length).toBe(0);
  });

  it('a plan with no milestones says so and offers no confirm button the PM cannot use', async () => {
    await open(4657, /No plan has been drafted/);
    expect(screen.queryByRole('button', { name: 'Confirm plan' })).toBeNull();
  });
});

describe('the phone page', () => {
  beforeEach(phoneWidth);

  it('the compact station bar, each milestone as a card of labelled values, and the sticky Confirm plan', async () => {
    await open(4655);
    const segs = document.querySelector('.st-phonebar__segs') as HTMLElement;
    expect(within(segs).getAllByRole('button')).toHaveLength(3);
    expect(segs.getAttribute('aria-label')).toBe('Planning stations in order, 1 of 3: Plan');
    const row = screen.getByRole('group', { name: 'Designs approved' });
    expect([...row.querySelectorAll('[data-label]')].map((c) => c.getAttribute('data-label'))).toEqual(['Phase', 'Weeks', 'Starts', 'Milestone', 'Due', 'Billing stage']);
    expect(row.lastElementChild?.getAttribute('aria-label')).toBe('Remove Designs approved');
    const sticky = screen.getByRole('region', { name: 'Your action' });
    expect(within(sticky).getByRole('button', { name: 'Confirm plan' })).toBeTruthy();
    expect(within(sticky).getByText('Build length')).toBeTruthy();
  });
});
