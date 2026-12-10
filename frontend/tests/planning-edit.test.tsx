// @vitest-environment jsdom
// L05 Plan station, the PM's changes (10 Dec 2026): phases as rows to reorder, rename and step; dates recompute from the planned start;
// "Changed · was …" floats on the field; Save and Confirm send the revision. The fetch stand-in is the engagement/planning mock itself.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { basePhases, changesFromTola, milestoneFacts, phaseRows, stageCheck, stageSummary, type Schedule } from '@/features/engagement/planningModel';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { ENGAGEMENT_PATH, engagementLive, resetEngagementLive } from '../mock/engagement-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/4655', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Camala Chelsea', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
// eslint-disable-next-line @typescript-eslint/no-explicit-any
let reshape: ((path: string, body: any) => unknown) | null = null;
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const WHY = ['UI/UX and PM/BA hold 40 of the 243 team days.', 'Developer and Senior Developer hold 110 of the 243 team days.', 'No team days are tied to pilot, so Tola allows 1 week (PSL to confirm).', 'Rollout is the last phase.'];
const tola = (origin: number, phase: string, weeks: number, stage: number | null) => ({ origin, phase, milestone: phase, weeks, stage, why: WHY[origin] });
const SCHEDULE: Schedule = {
  planned_start: '2027-01-11',
  weeks: 12,
  milestones: [{ name: 'Designs approved', start_week: 1, end_week: 2 }, { name: 'App and dashboard working', start_week: 3, end_week: 8 }, { name: 'Pilot live', start_week: 9, end_week: 9 }, { name: 'Rollout complete', start_week: 10, end_week: 12 }],
  billing_stages: [{ name: 'Contract signed', percent: '30', trigger: 'SOW signed', amount: '₦8,580,000' }, { name: 'Pilot live', percent: '40', trigger: 'Pilot live', amount: '₦11,440,000' }, { name: 'Full rollout', percent: '30', trigger: 'Go-live / Full rollout', amount: '₦8,580,000' }],
  sow_total: '₦28,600,000',
  initial_stage: 0,
  tola_phases: [tola(0, 'Designs approved', 2, null), tola(1, 'App and dashboard working', 6, null), tola(2, 'Pilot live', 1, 1), tola(3, 'Rollout complete', 3, 2)],
  planned_milestones: [],
  confirmed: null,
  agreed: null,
  handed_at: null,
};
const sent = async () => Promise.all(fetchStub.mock.calls.filter(([r]) => r.method === 'POST').map(async ([r]) => ({ path: new URL(r.url).pathname, body: JSON.parse(await r.clone().text()) as Record<string, unknown> })));
const phoneWidth = () => vi.stubGlobal('matchMedia', (q: string) => ({ matches: q.includes('max-width'), media: q, addEventListener: () => {}, removeEventListener: () => {} }));

beforeEach(() => {
  reshape = null;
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
    return json(status, reshape && request.method === 'GET' ? reshape(url.pathname, body) : body);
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


const row = (name: string) => screen.getByRole('group', { name });
const field = (name: string, label: string) => within(row(name)).getByRole('textbox', { name: label }) as HTMLInputElement;
const type = (name: string, label: string, value: string) => fireEvent.change(field(name, label), { target: { value } });
const more = (name: string) => fireEvent.click(within(row(name)).getByRole('button', { name: 'More weeks' }));
const receipt = () => screen.getByLabelText('Receipt');
const PLAN = '/api/v1/projects/00000000-0000-4000-8000-000000004655/planning';
const phases = (...rest: Array<[number | null, string, string, number]>) => rest.map(([origin, phase, milestone, weeks]) => ({ origin, phase, milestone, weeks, stage: origin === null ? null : SCHEDULE.tola_phases[origin].stage, why: origin === null ? '' : WHY[origin] }));
const TOLA = phases([0, 'Designs approved', 'Designs approved', 2], [1, 'App and dashboard working', 'App and dashboard working', 6], [2, 'Pilot live', 'Pilot live', 1], [3, 'Rollout complete', 'Rollout complete', 3]);
const order = () => screen.getAllByRole('group').map((g) => g.getAttribute('aria-label')).filter((n) => /approved|working|live|complete/.test(n ?? ''));

describe('the plan model', () => {
  it('Tola’s plan is her phases, laid end to end; a phase’s weeks move every date after it', () => {
    expect(basePhases(SCHEDULE)).toEqual(TOLA);
    const longer = TOLA.map((p, i) => (i === 1 ? { ...p, weeks: 7 } : p));
    const [designs, build, pilot] = phaseRows(SCHEDULE, longer);
    expect([designs.starts, designs.due, build.starts, build.due, pilot.starts, pilot.due]).toEqual(['2027-01-11', '2027-01-22', '2027-01-25', '2027-03-12', '2027-03-15', '2027-03-19']);
    expect(pilot.stage).toEqual({ name: 'Pilot live', percent: '40' });
    expect(milestoneFacts(SCHEDULE, longer)).toEqual({ weeks: 13, pilot: '2027-03-19', rollout: '2027-04-09' });
    expect(milestoneFacts(SCHEDULE, TOLA)).toEqual({ weeks: 12, pilot: '2027-03-12', rollout: '2027-04-02' });
  });

  it('an added phase carries no billing stage and renaming keeps the stage its phase carries', () => {
    const edited = [...TOLA.slice(0, 2), { ...TOLA[2], phase: 'Go live', milestone: 'Live with depots' }, { origin: null, phase: 'Training', milestone: 'Staff trained', weeks: 1, stage: null, why: '' }, TOLA[3]];
    const rows = phaseRows(SCHEDULE, edited);
    expect(rows[2].stage).toEqual({ name: 'Pilot live', percent: '40' });
    expect(rows[3].stage).toBeNull();
    expect(changesFromTola(edited, TOLA, SCHEDULE)).toEqual(['renamed from Pilot live, milestone was Pilot live.', 'Added Training, 1 week.']);
  });

  it('the billing stages against the SOW: each stage once, the SOW-signing one on no milestone, adding up to 100%', () => {
    expect(stageCheck(SCHEDULE, TOLA)).toEqual({ placed: 3, of: 3, problems: [], matches: true });
    expect(stageSummary(SCHEDULE, stageCheck(SCHEDULE, TOLA))).toBe('₦28,600,000 matches the SOW');
    const unplaced = stageCheck(SCHEDULE, TOLA.map((p) => (p.stage === 1 ? { ...p, stage: null } : p)));
    expect([unplaced.placed, unplaced.problems, unplaced.matches]).toEqual([2, ['“Pilot live” is not on any milestone.'], false]);
    const twice = stageCheck(SCHEDULE, TOLA.map((p) => (p.stage === null ? { ...p, stage: 1 } : p)));
    expect(twice.problems).toContain('“Pilot live” is on two milestones.');
    expect(stageCheck({ ...SCHEDULE, billing_stages: SCHEDULE.billing_stages.map((b) => (b.name === 'Full rollout' ? { ...b, percent: '20' } : b)) }, TOLA).problems).toEqual(['The billing stages add up to 90%, not 100% of the SOW.']);
    expect(stageCheck({ ...SCHEDULE, billing_stages: [], initial_stage: null }, TOLA).matches).toBe(false);
  });

  it('no planned start means no dates, never a guessed one', () => {
    expect(phaseRows({ ...SCHEDULE, planned_start: null }, TOLA).map((r) => [r.starts, r.due])).toEqual([[null, null], [null, null], [null, null], [null, null]]);
  });
});

describe('Tola’s plan · change anything', () => {
  it('steps the weeks: the dates after it move, a Changed tag floats on the field, and the summary says what moved', async () => {
    await open(4655);
    expect(row('App and dashboard working').textContent).toContain('25 Jan');
    more('App and dashboard working');
    expect(field('App and dashboard working', 'Weeks').value).toBe('7');
    // the next phase starts a week later
    expect(row('Pilot live').textContent).toContain('15 Mar');
    expect(row('Pilot live').textContent).toContain('19 Mar');
    // the tag is on the changed phase only, inside the field's own box (it never takes a column of its own)
    const tag = within(row('App and dashboard working')).getByText('Changed · was 6 weeks');
    expect(tag.className).toBe('st-was');
    expect(tag.parentElement?.className).toContain('st-edit__phase');
    expect(within(row('Pilot live')).queryByText(/Changed/)).toBeNull();
    // the summary
    const sum = receipt();
    expect(within(sum).getByText('was 12')).toBeTruthy();
    expect(within(sum).getByText(/13 wks/)).toBeTruthy();
    expect(within(sum).getByText('was 12 Mar')).toBeTruthy();
    expect(within(sum).getByText(/19 Mar/)).toBeTruthy();
    expect(within(sum).getByText('was 2 Apr')).toBeTruthy();
    expect(within(sum).getByText('3 of 3')).toBeTruthy();
    expect(within(sum).getByText('₦28,600,000 matches the SOW')).toBeTruthy();
    expect(within(sum).getByText(/Changed from Tola/i)).toBeTruthy();
    expect(within(sum).getByText(/App and dashboard working is 7 weeks; Tola had 6\./)).toBeTruthy();
    expect(screen.getByText('1 CHANGE')).toBeTruthy();
  });

  it('Confirm plan saves the PM’s version first, then confirms that exact plan with the new revision', async () => {
    await open(4655);
    more('App and dashboard working');
    type('Pilot live', 'Milestone', 'Pilot with the first depots');
    fireEvent.click(screen.getByRole('button', { name: 'Confirm plan' }));
    await screen.findByText('Did the client agree the plan?');
    expect(await sent()).toEqual([
      { path: PLAN, body: { action: 'save_plan', packet_id: 55, revision: 89, phases: phases([0, 'Designs approved', 'Designs approved', 2], [1, 'App and dashboard working', 'App and dashboard working', 7], [2, 'Pilot live', 'Pilot with the first depots', 1], [3, 'Rollout complete', 'Rollout complete', 3]) } },
      { path: PLAN, body: { action: 'confirm_plan', packet_id: 55, revision: 90 } },
    ]);
  });

  it('Save my changes writes the revision and keeps the page on the plan, showing who saved it and when', async () => {
    await open(4655);
    expect(screen.queryByRole('button', { name: 'Save my changes' })).toBeNull();
    type('Designs approved', 'Phase', 'Design and setup');
    expect(within(row('Design and setup')).getByText('Changed · was “Designs approved”')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Save my changes' }));
    await waitFor(() => expect(within(receipt()).getByText(/Your changes are saved, version 1 by Camala Chelsea/)).toBeTruthy());
    expect((await sent()).map((w) => w.body.action)).toEqual(['save_plan']);
    // what the PM saved stays the plan on the page; Tola's plan is still what it is compared with
    expect(within(row('Design and setup')).getByText('Changed · was “Designs approved”')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Save my changes' })).toBeNull();
    expect(screen.queryByText('Did the client agree the plan?')).toBeNull();
  });

  it('a blank name or weeks holds the button and says why; nothing is sent', async () => {
    await open(4655);
    type('Pilot live', 'Phase', '   ');
    expect((screen.getByRole('button', { name: 'Confirm plan' }) as HTMLButtonElement).disabled).toBe(true);
    expect(within(receipt()).getByText('Name every phase and its milestone.')).toBeTruthy();
    type('New phase', 'Phase', 'Pilot live');
    fireEvent.change(within(row('Pilot live')).getByRole('textbox', { name: 'Weeks' }), { target: { value: '' } });
    expect((screen.getByRole('button', { name: 'Confirm plan' }) as HTMLButtonElement).disabled).toBe(true);
    expect(within(receipt()).getByText('Weeks are a whole number from 1 to 52.')).toBeTruthy();
    expect((await sent()).length).toBe(0);
  });

  it('the first row is the initial payment, read only: Contract signed, 30%, already due', async () => {
    await open(4655);
    const initial = row('Contract signed');
    expect(initial.textContent).toContain('Contract signed (invoice stage, already due)');
    expect(initial.textContent).toContain('Contract signed · 30% · already due');
    expect(within(initial).queryByRole('combobox')).toBeNull();
    expect(initial.nextElementSibling?.getAttribute('aria-label')).toBe('Designs approved');
    // no phase's dropdown offers it
    const options = within(row('Designs approved')).getAllByRole('option').map((o) => o.textContent);
    expect(options).toEqual(['None', 'Pilot live · 40%', 'Full rollout · 30%']);
  });

  it('moves a billing stage to another milestone with the dropdown: it leaves the first, the summary stays 3 of 3, and the date follows', async () => {
    await open(4655);
    const stage = (name: string) => within(row(name)).getByRole('combobox', { name: 'Billing stage' }) as HTMLSelectElement;
    expect([stage('Designs approved').value, stage('Pilot live').value, stage('Rollout complete').value]).toEqual(['', '1', '2']);
    fireEvent.change(stage('App and dashboard working'), { target: { value: '1' } });
    expect([stage('App and dashboard working').value, stage('Pilot live').value]).toEqual(['1', '']);
    expect(within(receipt()).getByText('3 of 3')).toBeTruthy();
    expect(within(row('App and dashboard working')).getByText(/Changed · was None/)).toBeTruthy();
    // the pilot go-live is the due date of the milestone that holds "Pilot live"
    expect(within(receipt()).getByText('was 12 Mar')).toBeTruthy();
    expect(within(receipt()).getByText(/5 Mar/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Confirm plan' }));
    await screen.findByText('Did the client agree the plan?');
    const [save] = await sent();
    expect((save.body.phases as Array<{ stage: number | null }>).map((p) => p.stage)).toEqual([null, 1, null, 2]);
  });

  it('a stage left on no milestone holds Confirm with the reason and sends nothing', async () => {
    await open(4655);
    fireEvent.change(within(row('Pilot live')).getByRole('combobox', { name: 'Billing stage' }), { target: { value: '' } });
    expect(within(receipt()).getByText('2 of 3')).toBeTruthy();
    expect(within(receipt()).getAllByText('“Pilot live” is not on any milestone.').length).toBeGreaterThan(0);
    expect((screen.getByRole('button', { name: 'Confirm plan' }) as HTMLButtonElement).disabled).toBe(true);
    expect((await sent()).length).toBe(0);
  });

  it('Add a phase puts a new row at the end, cursor in it; it has no billing stage and is sent with no Costing origin', async () => {
    await open(4655);
    fireEvent.click(screen.getByRole('button', { name: 'Add a phase' }));
    const added = row('New phase');
    expect(within(added).getByText('New')).toBeTruthy();
    expect(document.activeElement).toBe(field('New phase', 'Phase'));
    expect(added.textContent).toContain('None');
    expect((screen.getByRole('button', { name: 'Confirm plan' }) as HTMLButtonElement).disabled).toBe(true);
    type('New phase', 'Phase', 'Training');
    type('Training', 'Milestone', 'Staff trained');
    expect(row('Training').textContent).toContain('5 Apr');
    fireEvent.click(screen.getByRole('button', { name: 'Confirm plan' }));
    await screen.findByText('Did the client agree the plan?');
    const [save] = await sent();
    expect((save.body.phases as unknown[]).at(-1)).toEqual({ origin: null, phase: 'Training', milestone: 'Staff trained', weeks: 1, stage: null, why: '' });
  });

  it('× strikes a phase through with Put back last; it leaves the dates and the save', async () => {
    await open(4655);
    fireEvent.click(within(row('Designs approved')).getByRole('button', { name: 'Remove Designs approved' }));
    expect(within(row('Designs approved')).getByRole('button', { name: 'Put back' })).toBe(row('Designs approved').lastElementChild);
    expect(within(receipt()).getByText(/Removed Designs approved\./)).toBeTruthy();
    // the build moves up two weeks
    expect(row('App and dashboard working').textContent).toContain('11 Jan');
    fireEvent.click(screen.getByRole('button', { name: 'Confirm plan' }));
    await screen.findByText('Did the client agree the plan?');
    const [save] = await sent();
    expect((save.body.phases as Array<{ origin: number }>).map((p) => p.origin)).toEqual([1, 2, 3]);
  });

  it('removing the phase that carries a billing stage holds Confirm: the stage must be placed on another milestone first', async () => {
    await open(4655);
    fireEvent.click(within(row('Pilot live')).getByRole('button', { name: 'Remove Pilot live' }));
    expect(within(receipt()).getAllByText('“Pilot live” is not on any milestone.').length).toBeGreaterThan(0);
    expect((screen.getByRole('button', { name: 'Confirm plan' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('Put back and the way back to Tola’s phases undo the changes', async () => {
    await open(4655);
    fireEvent.click(within(row('Pilot live')).getByRole('button', { name: 'Remove Pilot live' }));
    fireEvent.click(within(row('Pilot live')).getByRole('button', { name: 'Put back' }));
    expect(within(row('Pilot live')).getByRole('button', { name: 'Remove Pilot live' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Back to all of Tola/ })).toBeNull();
    more('Designs approved');
    fireEvent.click(screen.getByRole('button', { name: 'Add a phase' }));
    fireEvent.click(screen.getByRole('button', { name: /Back to all of Tola’s phases/ }));
    expect(screen.queryByText(/Changed ·/)).toBeNull();
    expect(screen.queryByRole('group', { name: 'New phase' })).toBeNull();
    expect(within(receipt()).getByText('Nothing yet. Click into any phase to change it.')).toBeTruthy();
  });

  it('reorders by the arrow keys on the handle and by dragging it; the dates follow the new order', async () => {
    await open(4655);
    const grip = (name: string) => within(row(name)).getByRole('button', { name: new RegExp(`^Move ${name}`) });
    fireEvent.keyDown(grip('Rollout complete'), { key: 'ArrowUp' });
    expect(order()).toEqual(['Designs approved', 'App and dashboard working', 'Rollout complete', 'Pilot live']);
    expect(within(receipt()).getByText(/The order is changed\./)).toBeTruthy();
    // drag Designs approved onto the last row
    fireEvent.dragStart(grip('Designs approved'));
    fireEvent.drop(row('Pilot live'));
    expect(order()).toEqual(['App and dashboard working', 'Rollout complete', 'Pilot live', 'Designs approved']);
    expect(row('App and dashboard working').textContent).toContain('11 Jan');
    fireEvent.click(screen.getByRole('button', { name: 'Confirm plan' }));
    await screen.findByText('Did the client agree the plan?');
    const [save] = await sent();
    expect((save.body.phases as Array<{ origin: number }>).map((p) => p.origin)).toEqual([1, 3, 2, 0]);
  });

  it('Why? is Tola’s reason with the numbers, and an added phase says Tola did not plan it', async () => {
    await open(4655);
    fireEvent.click(within(row('App and dashboard working')).getByRole('button', { name: 'Why? App and dashboard working' }));
    expect(screen.getByText(/Developer and Senior Developer hold 110 of the 243 team days\./)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Add a phase' }));
    fireEvent.click(within(row('New phase')).getByRole('button', { name: 'Why? New phase' }));
    expect(screen.getByText(/You added this phase\. Tola did not plan it/)).toBeTruthy();
  });

  it('a refused save keeps what the PM typed and says so; the confirmation is not sent', async () => {
    await open(4655);
    type('Pilot live', 'Phase', 'Pilot with depots');
    const through = fetchStub.getMockImplementation() as (request: Request) => Promise<Response>;
    fetchStub.mockImplementation(async (request: Request) => (request.method === 'POST' ? json(422, { code: 'validation_failed', message: 'The plan runs up to 52 weeks.' }) : through(request)));
    fireEvent.click(screen.getByRole('button', { name: 'Confirm plan' }));
    await within(receipt()).findByText(/The plan runs up to 52 weeks\./);
    expect(field('Pilot with depots', 'Phase').value).toBe('Pilot with depots');
    expect((await sent()).map((w) => w.body.action)).toEqual(['save_plan']);
  });
});

describe('the phone page', () => {
  beforeEach(phoneWidth);

  it('each phase is a card of labelled fields with the stepper, and the sticky bar carries the build length', async () => {
    await open(4655);
    more('Designs approved');
    const card = row('Designs approved');
    expect([...card.querySelectorAll('[data-label]')].map((c) => c.getAttribute('data-label'))).toEqual(['Phase', 'Weeks', 'Starts', 'Milestone', 'Due', 'Billing stage']);
    expect(within(card).getByText('Changed · was 2 weeks')).toBeTruthy();
    const sticky = screen.getByRole('region', { name: 'Your action' });
    expect(within(sticky).getByText('Build length')).toBeTruthy();
    expect(within(sticky).getByText('13 wks')).toBeTruthy();
    expect(within(sticky).getByRole('button', { name: 'Confirm plan' })).toBeTruthy();
  });
});

describe('Baseline agreed: the client’s title and date', () => {
  const toBaseline = async () => {
    await open(4655);
    fireEvent.click(screen.getByRole('button', { name: 'Confirm plan' }));
    await screen.findByText('Did the client agree the plan?');
  };

  it('shows the title and the date from the client’s recorded response, read only', async () => {
    await toBaseline();
    expect(within(screen.getByRole('group', { name: 'Their title' })).getByText('Operations Director')).toBeTruthy();
    expect(within(screen.getByRole('group', { name: 'Date agreed' })).getByText('9 Dec 2026')).toBeTruthy();
    expect(screen.queryByRole('textbox', { name: 'Their title' })).toBeNull();
    expect(within(receipt()).getByText('Pilot go-live')).toBeTruthy();
    expect(screen.queryByRole('radio', { name: /Asked for changes/ })).toBeNull();
  });

  it('says PSL to confirm where the record holds neither', async () => {
    reshape = (path, body) => (path.endsWith('/planning') && body.baseline ? { ...body, baseline: { ...body.baseline, signer_title: null, agreed_on: null } } : body);
    await toBaseline();
    expect(within(screen.getByRole('group', { name: 'Their title' })).getByText('PSL to confirm')).toBeTruthy();
    expect(within(screen.getByRole('group', { name: 'Date agreed' })).getByText('PSL to confirm')).toBeTruthy();
  });

  it('after the PM’s changes the baseline lists the PM’s plan, not Costing’s', async () => {
    await open(4655);
    type('Pilot live', 'Milestone', 'Pilot with depots');
    fireEvent.click(screen.getByRole('button', { name: 'Confirm plan' }));
    await screen.findByText('Did the client agree the plan?');
    expect(screen.getByText('Pilot with depots')).toBeTruthy();
    expect(screen.queryByText('Pilot live')).toBeNull();
  });
});
