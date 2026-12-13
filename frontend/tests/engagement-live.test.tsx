// @vitest-environment jsdom
// F-97: the engagement (SCR-41) and planning (SCR-42) panels on the live work item, against the live-shaped mock (mock/engagement-live.mjs).
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import Ajv2020 from 'ajv/dist/2020';
import addFormats from 'ajv-formats';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { ENGAGEMENT_PATH, engagementLive, resetEngagementLive } from '../mock/engagement-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/4650', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Kemi Adebayo', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
let scenario: string | undefined;
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const posts = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST');
const sent = async () => Promise.all(posts().map(async ([r]) => ({ path: new URL(r.url).pathname, body: JSON.parse(await r.clone().text()) as Record<string, unknown> })));

beforeEach(() => {
  resetScopedWriteLocks();
  resetEngagementLive();
  scenario = undefined;
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
    if (!ENGAGEMENT_PATH.test(url.pathname)) {
      return json(404, { code: 'not_found', message: 'This record is unavailable.' });
    }
    const rawBytes = request.method === 'POST' ? Buffer.from(await request.clone().text()) : undefined;
    const [status, body] = engagementLive({ method: request.method.toLowerCase(), url, scenario, csrfOk: request.headers.get('X-CSRFToken') === 't', persona: 'finance_lead', rawBytes }) as [number, unknown];
    return json(status, body);
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const openStation = async (id: number) => {
  await open(id);
  await screen.findAllByLabelText('Receipt');
};
const open = async (id: number, wait: RegExp | string = /Project details|Departments/) => {
  render(
    <ToastProvider>
      <LiveWorkItemView id={String(id)} tab="overview" />
    </ToastProvider>,
  );
  await screen.findAllByText(wait);
};

describe('the contract and the mock agree', () => {
  const spec = JSON.parse(readFileSync(join(__dirname, '../../contracts/psl-factory.openapi.json'), 'utf8')) as { paths: Record<string, Record<string, object>> };
  const ajv = new Ajv2020({ allErrors: true, strict: false });
  addFormats(ajv);
  ajv.addSchema({ $id: 'spec', ...spec });
  const schemaOf = (path: string, method: string, status: string) => `spec#/paths/${path.replaceAll('/', '~1')}/${method}/responses/${status}/content/application~1json/schema`;
  const reply = (path: string, method = 'get', extra: object = {}) => engagementLive({ method, url: new URL(path, 'http://m.local'), scenario: undefined, csrfOk: true, persona: 'finance_lead', ...extra }) as [number, unknown];
  const CASE = '00000000-0000-4000-8000-000000004650';

  it('every read answers its operation’s 200 shape', () => {
    const reads: [string, string][] = [
      ['/api/v1/work/4650/engagement', '/api/v1/work/{work_id}/engagement'],
      ['/api/v1/work/4653/engagement', '/api/v1/work/{work_id}/engagement'],
      ['/api/v1/work/4654/engagement', '/api/v1/work/{work_id}/engagement'],
      [`/api/v1/projects/${CASE}/engagement-intake`, '/api/v1/projects/{case_id}/engagement-intake'],
      ['/api/v1/work/4655/planning-owner-requests', '/api/v1/work/{work_id}/planning-owner-requests'],
      ['/api/v1/projects/00000000-0000-4000-8000-000000004655/planning', '/api/v1/projects/{case_id}/planning'],
      ['/api/v1/projects/00000000-0000-4000-8000-000000004657/planning', '/api/v1/projects/{case_id}/planning'],
      ['/api/v1/projects/00000000-0000-4000-8000-000000004655/planning/source-clarifications', '/api/v1/projects/{case_id}/planning/source-clarifications'],
      ['/api/v1/work/4650', '/api/v1/work/{work_id}'],
      ['/api/v1/work/4655', '/api/v1/work/{work_id}'],
    ];
    for (const [url, path] of reads) {
      const [status, body] = reply(url);
      expect(status, url).toBe(200);
      const validate = ajv.compile({ $ref: schemaOf(path, 'get', '200') });
      expect(validate(body), `${url}: ${ajv.errorsText(validate.errors)}`).toBe(true);
    }
  });

  it('the four bodies the mock accepts are the contract’s four bodies, and the mock refuses what the contract refuses', () => {
    const validate = ajv.compile({ $ref: `spec#/paths/${'/api/v1/work/{work_id}/engagement'.replaceAll('/', '~1')}/post/requestBody/content/application~1json/schema` });
    const base = { expected_revision: 5, case_revision: 89 };
    const bodies = [
      { ...base, action: 'assign', key: 'k1', evidence_id: 50, role: 'PM', pm_id: 31 },
      { ...base, action: 'details', key: 'k2', evidence_id: 50, capture_id: 1, reference: 'R', plan_id: 47, checked: true, planned_start: null, contact_id: null },
      { ...base, action: 'register', key: 'k3', evidence_id: 50, role: 'PM', value: 'PSL-1', plan_id: 47, details_id: 9 },
      { ...base, action: 'reassess', capture_id: 1, reason: 'x' },
    ];
    for (const body of bodies) expect(validate(body), JSON.stringify(body)).toBe(true);
    for (const bad of [{ ...bodies[0], extra: 1 }, { ...bodies[1], checked: false }, { ...bodies[2], role: 'Boss' }, { ...bodies[3], reason: '' }, { ...bodies[0], key: undefined }]) {
      expect(validate(bad), JSON.stringify(bad)).toBe(false);
      const [status] = reply('/api/v1/work/4650/engagement', 'post', { rawBytes: Buffer.from(JSON.stringify(bad)) });
      expect(status, JSON.stringify(bad)).toBe(400);
    }
  });
});

describe('engagement reads (L04 boards)', () => {
  it('a registered engagement: three Done stations, the hand-off receipt, Open Planning, and no forms', async () => {
    await openStation(4653);
    const bar = screen.getByRole('list', { name: /Engagement stations in order/ });
    expect(within(bar).getAllByRole('listitem')).toHaveLength(3);
    expect(bar.textContent).toContain('Project details');
    expect(bar.textContent).toContain('Assign the PM');
    expect(bar.textContent).toContain('Registered');
    expect(within(bar).getAllByText('Done')).toHaveLength(3);
    expect(screen.getByText('Registered · Planning has started')).toBeTruthy();
    for (const line of ['Project record created', 'PM confirmed', 'Client contact saved', 'Planning work created']) expect(screen.getByText(line)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Open Planning' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /^(Confirm project details|Register the project|Check again)$/ })).toBeNull();
    expect(posts()).toHaveLength(0);
  });

  it('every station is clickable; a past one reads the record and offers nothing to change', async () => {
    await openStation(4653);
    fireEvent.click(within(screen.getByRole('list', { name: /Engagement stations in order/ })).getByRole('button', { name: /Project details/ }));
    const start = screen.getByLabelText('Planned start') as HTMLInputElement;
    expect(start.readOnly).toBe(true);
    expect(start.value).toBe('2026-12-01');
    expect((screen.getByLabelText('Project ID') as HTMLInputElement).value).toBe('PSL-DEMO-KORA');
    expect(screen.queryByRole('button', { name: 'Confirm project details' })).toBeNull();
    expect(screen.getByText(/Confirmed by Camala Chelsea/)).toBeTruthy();
    fireEvent.click(within(screen.getByRole('list', { name: /Engagement stations in order/ })).getByRole('button', { name: /Assign the PM/ }));
    expect(screen.getByText('Who runs this project')).toBeTruthy();
    expect(screen.queryByRole('radio', { name: 'Amaka Obi' })).toBeNull();
  });

  it('the PM already named: the Assign the PM station says so and offers nothing', async () => {
    await openStation(4658);
    const bar = screen.getByRole('list', { name: /Engagement stations in order/ });
    expect(within(bar).getByText('Skipped')).toBeTruthy();
    fireEvent.click(within(bar).getByRole('button', { name: /Assign the PM/ }));
    expect(screen.getByText('ALREADY NAMED · SKIPPED')).toBeTruthy();
    expect(screen.getAllByText('Camala Chelsea').length).toBeGreaterThan(0);
    expect(screen.queryByRole('radiogroup', { name: 'Project manager' })).toBeNull();
  });

  it('rows follow the row rules: Why? then × last, no source chips, no Keep / Edit / Remove buttons, the records behind Reference', async () => {
    await openStation(4658);
    expect(screen.queryByRole('button', { name: /^(Keep|Edit|Remove)$/ })).toBeNull();
    const row = screen.getByLabelText('Project ID').closest('.st-row')!;
    expect(row.querySelector('.sl-source__chip')).toBeNull();
    fireEvent.click(within(row as HTMLElement).getByRole('button', { name: 'Why? Project ID' }));
    expect(screen.getByText(/Tola captured from the engagement source/)).toBeTruthy();
    // a changed field carries one floating tag with what it was; it sits inside the field, never in a row of its own
    fireEvent.change(screen.getByLabelText('Project ID'), { target: { value: 'PSL-NEW' } });
    const tag = screen.getByText('Changed · was PSL-DEMO-KORA');
    expect(tag.className).toBe('st-was');
    expect(tag.parentElement?.className).toBe('st-row__field');
    fireEvent.click(screen.getByRole('button', { name: 'Back to all of Tola’s details' }));
    expect((screen.getByLabelText('Project ID') as HTMLInputElement).value).toBe('PSL-DEMO-KORA');
    fireEvent.click(screen.getByRole('button', { name: 'The engagement’s records' }));
    expect(screen.getByText('Route A · converted from a won bid')).toBeTruthy();
  });

  it('a held engagement shows the finding and offers nothing to press', async () => {
    await openStation(4654);
    expect(screen.getAllByText('The prior identity or planning handoff needs current-source review').length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: /^(Confirm project details|Register the project|Check again)$/ })).toBeNull();
  });
});

describe('engagement writes (L04 boards)', () => {
  it('the PM confirms the details and registers in one press when the PM is already named; the details travel in the same command', async () => {
    await openStation(4658);
    const press = screen.getByRole('button', { name: 'Confirm project details' }) as HTMLButtonElement;
    expect(press.disabled).toBe(true);
    expect(screen.getByText('Choose the planned start date.')).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Planned start'), { target: { value: '2026-12-01' } });
    fireEvent.change(screen.getByLabelText('Project description'), { target: { value: 'Track the fleet' } });
    expect(press.disabled).toBe(false);
    fireEvent.click(press);
    await waitFor(() => expect(posts()).toHaveLength(1));
    const [register] = await sent();
    expect(register.body).toMatchObject({ action: 'register', role: 'PM', value: 'PSL-DEMO-KORA', plan_id: 50, details_id: null, evidence_id: 50,
      details: { capture_id: 1, reference: 'PSL-DEMO-KORA', plan_id: 50, evidence_id: 50, checked: true, planned_start: '2026-12-01', contact_id: 12, brief: 'Track the fleet' } });
    await screen.findByText('Registered · Planning has started');
    expect(screen.getByRole('button', { name: 'Open Planning' })).toBeTruthy();
  });

  it('no primary contact yet: the PM adds it right here (name, title, email), the email is required, and no record is picked', async () => {
    await openStation(4660);
    const press = screen.getByRole('button', { name: 'Confirm project details' }) as HTMLButtonElement;
    fireEvent.change(screen.getByLabelText('Planned start'), { target: { value: '2026-12-01' } });
    fireEvent.change(screen.getByLabelText('Project description'), { target: { value: 'Track the fleet' } });
    expect(screen.getByText('Add the primary client contact: name, title and email.')).toBeTruthy();
    // finding 62: the client is read from the bid or SOW before any contact is recorded
    expect(screen.getByText('Kora Logistics')).toBeTruthy();
    expect(screen.queryByText(/client record first/)).toBeNull();
    expect(screen.queryByLabelText(/Record that shows/)).toBeNull();
    fireEvent.change(screen.getByLabelText('Client name'), { target: { value: 'Kora Logistics Ltd' } });
    fireEvent.change(screen.getByLabelText('Contact name'), { target: { value: 'Funmi Adeyemi' } });
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Head of supply' } });
    expect(screen.getByText('Add the contact’s email. Registering the project needs it.')).toBeTruthy();
    expect(press.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'funmi@example.invalid' } });
    expect(press.disabled).toBe(false);
    fireEvent.click(press);
    await waitFor(() => expect(posts()).toHaveLength(1));
    const [register] = await sent();
    expect(register.body).toMatchObject({ action: 'register', details: { contact_id: null, contact: { client_name: 'Kora Logistics Ltd', name: 'Funmi Adeyemi', role: 'Head of supply', email: 'funmi@example.invalid' } } });
  });

  it('assign the PM, confirm the details, register: each body is the contract’s, and each result is told from the re-read', async () => {
    await openStation(4650);
    fireEvent.click(within(screen.getByRole('list', { name: /Engagement stations in order/ })).getByRole('button', { name: /Assign the PM/ }));
    const press = screen.getByRole('button', { name: 'Assign the PM' }) as HTMLButtonElement;
    expect(press.disabled).toBe(true);
    expect(screen.getByText('Choose the project manager.')).toBeTruthy();
    fireEvent.click(screen.getByRole('radio', { name: 'Amaka Obi' }));
    fireEvent.click(screen.getByRole('radio', { name: 'PMO Lead' }));
    fireEvent.click(screen.getByRole('button', { name: 'Assign Amaka as PM' }));
    await waitFor(() => expect(posts()).toHaveLength(1));
    const [assign] = await sent();
    expect(assign.path).toBe('/api/v1/work/4650/engagement');
    expect(assign.body).toMatchObject({ action: 'assign', expected_revision: 5, case_revision: 89, evidence_id: 50, role: 'PMO Lead', pm_id: 32 });
    expect(assign.body.key).toMatch(/^[0-9a-f-]{36}$/);
    expect(Object.keys(assign.body).sort()).toEqual(['action', 'case_revision', 'evidence_id', 'expected_revision', 'key', 'pm_id', 'role']);

    // the assigned PM is shown, and Project details is now the reader's
    await screen.findByText(/The PM is recorded/);
    fireEvent.click(within(screen.getByRole('list', { name: /Engagement stations in order/ })).getByRole('button', { name: /Project details/ }));
    await screen.findByRole('button', { name: 'Confirm project details' });
    fireEvent.change(screen.getByLabelText('Planned start'), { target: { value: '2026-12-01' } });
    fireEvent.change(screen.getByLabelText('Project description'), { target: { value: 'Track the fleet' } });
    fireEvent.click(screen.getByRole('button', { name: 'Confirm project details' }));
    await screen.findByRole('button', { name: 'Register the project' });
    const details = (await sent())[1].body;
    expect(details).toMatchObject({ action: 'details', expected_revision: 6, case_revision: 90, capture_id: 1, reference: 'PSL-DEMO-KORA', brief: 'Track the fleet', plan_id: 44, evidence_id: 50, checked: true, planned_start: '2026-12-01', contact_id: 12 });

    fireEvent.click(screen.getByRole('radio', { name: 'Head of PMO' }));
    fireEvent.click(screen.getByRole('button', { name: 'Register the project' }));
    await screen.findByText('Registered · Planning has started');
    const register = (await sent())[2].body;
    expect(register).toMatchObject({ action: 'register', expected_revision: 7, case_revision: 91, role: 'Head of PMO', value: 'PSL-DEMO-KORA', plan_id: 44, details_id: 9, evidence_id: 50 });
    expect(screen.queryByRole('button', { name: 'Register the project' })).toBeNull();
  });

  it('check again sends its reason and the capture, with no key and no checked box', async () => {
    await openStation(4651);
    fireEvent.click(screen.getByRole('button', { name: 'Check again' }));
    expect(posts()).toHaveLength(0);
    fireEvent.change(screen.getByLabelText('Why'), { target: { value: 'The client changed the start date.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Check again' }));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect((await sent())[0].body).toEqual({ action: 'reassess', expected_revision: 5, case_revision: 89, capture_id: 1, reason: 'The client changed the start date.' });
    await screen.findAllByText('Checked again; nothing changed.');
  });

  it('register is offered, with its role, when the details are recorded', async () => {
    await openStation(4652);
    expect((screen.getByRole('button', { name: 'Register the project' }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText('Choose the role you are acting in.')).toBeTruthy();
  });

  it('a 409 shows the lasting notice and the latest version, and sends nothing more', async () => {
    scenario = 'w409';
    await openStation(4650);
    fireEvent.click(within(screen.getByRole('list', { name: /Engagement stations in order/ })).getByRole('button', { name: /Assign the PM/ }));
    fireEvent.click(screen.getByRole('radio', { name: 'Tunde Bello' }));
    fireEvent.click(screen.getByRole('radio', { name: 'PMO Lead' }));
    fireEvent.click(screen.getByRole('button', { name: 'Assign Tunde as PM' }));
    await screen.findByText(/This changed while you were working\. Showing the latest version\./);
    expect(posts()).toHaveLength(1);
    expect(screen.queryByText(/The project manager is recorded/)).toBeNull();
  });

  it('a 422 says what the server said and records nothing', async () => {
    scenario = 'w422';
    await openStation(4650);
    fireEvent.click(within(screen.getByRole('list', { name: /Engagement stations in order/ })).getByRole('button', { name: /Assign the PM/ }));
    fireEvent.click(screen.getByRole('radio', { name: 'Tunde Bello' }));
    fireEvent.click(screen.getByRole('radio', { name: 'PMO Lead' }));
    fireEvent.click(screen.getByRole('button', { name: 'Assign Tunde as PM' }));
    await screen.findByText(/The request was not accepted\./);
    expect(screen.getByText(/Choose a current source\./)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Assign Tunde as PM' })).toBeTruthy();
  });
});

describe('the phone page', () => {
  it('draws the compact station bar with its "n of N" list, each station a tap target, and the sticky action bar', async () => {
    vi.stubGlobal('matchMedia', (q: string) => ({ matches: q.includes('max-width'), media: q, addEventListener: () => {}, removeEventListener: () => {} }));
    await openStation(4658);
    const bar = screen.getByRole('region', { name: 'Stations' });
    expect(within(bar).getAllByRole('button', { name: /^Station 0\d,/ })).toHaveLength(3);
    expect(within(bar).getByText('1 of 3')).toBeTruthy();
    // a station is one tap away, and the sticky bar holds the one action
    fireEvent.click(within(bar).getByRole('button', { name: /Station 03/ }));
    expect(screen.getByText('Registered · Planning starts when you register')).toBeTruthy();
    const sticky = screen.getByRole('region', { name: 'Your action' });
    expect(within(sticky).getByRole('button', { name: 'Register the project' })).toBeTruthy();
  });
});

describe('planning reads (SCR-42)', () => {
  // 10 Dec 2026 (L05): the plan's records sit behind the station page's Reference link
  const records = async () => fireEvent.click(await screen.findByRole('button', { name: 'The plan’s records' }));
  it('each department with its status and estimate; unknown effort is not zero, not applicable is not unknown', async () => {
    await open(4655);
    await records();
    const row = (name: string) => screen.getByRole('cell', { name }).closest('tr')!;
    expect(row('Engineering').textContent).toContain('Changed from costing');
    expect(row('Engineering').textContent).toContain('42.5 person-days');
    expect(row('QA').textContent).toContain('Effort unknown');
    expect(row('QA').textContent).not.toMatch(/person-days|\b0\b/);
    expect(row('QA').textContent).toContain('Unknown');
    expect(row('Security').textContent).toContain('Not applicable');
    expect(row('Product').textContent).toContain('Waiting for an estimate');
    expect(row('Infrastructure').textContent).toContain('8.0 person-days');
  });

  it('what is holding it, who receives each request, the department’s waiting request, readiness and the review', async () => {
    await open(4655);
    await records();
    expect(screen.getByText(/Where the client data must be stored is not yet settled\./)).toBeTruthy();
    expect(screen.getByText(/The scope source names a different product than the PRD\./)).toBeTruthy();
    expect(screen.getByText(/Nobody is set to receive the Product request\./)).toBeTruthy();
    expect(screen.getByText('Nobody set to receive it')).toBeTruthy();
    expect(screen.getByText('Source access held')).toBeTruthy();
    expect(screen.getByText(/REQ-0077 · scope breakdown/)).toBeTruthy();
    expect(screen.getByText('Kora delivery dossier, version 1')).toBeTruthy();
    expect(screen.getByText('Not reviewed yet')).toBeTruthy();
    expect(screen.getByText('new costing')).toBeTruthy();
    // 9 Dec (D-243): the plan station's writes are the PM's own plan changes and Confirm plan; nothing records for a department.
    const station = document.getElementById('station-plan') as HTMLElement;
    for (const button of within(station).getAllByRole('button')) expect(button.textContent?.trim()).toMatch(/^(Confirm plan|Why\?|The plan’s records|Close|Add a phase|−|\+|)$/);
  });

  it('a packet the person cannot read says so; the department’s own requests still draw', async () => {
    await open(4656, /isn’t available to you here/);
    expect(screen.getAllByText('The planning packet isn’t available to you here.').length).toBeGreaterThan(0);
    expect(within(document.body).queryByText('Departments')).toBeTruthy();
  });

  it('no department asked yet says so', async () => {
    await open(4657, /No department has been asked/);
    expect(screen.getByText('Not prepared yet')).toBeTruthy();
  });
});
