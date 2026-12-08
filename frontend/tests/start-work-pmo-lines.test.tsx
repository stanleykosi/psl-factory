// @vitest-environment jsdom
// F-139: Start work for the main PMO lines against the mock's real shapes: engagement (the oneOf), planning, the RFP response
// (nested payload and matrix rows) and commercial. Each body is exactly the served schema branch.
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { StartWorkDrawer } from '@/features/start-work/StartWorkDrawer';
import type { Line } from '@/features/start-work/types';

// @ts-expect-error plain ESM module without type declarations
import { resetStartLive, startLive } from '../mock/start-live.mjs';

const nav = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock('next/navigation', () => ({
  usePathname: () => '/my-work',
  useRouter: () => ({ push: nav.push, replace: vi.fn(), prefetch: vi.fn() }),
}));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const TOKEN = 'mock-csrf-pm';
let scenario: string | undefined;
let override: ((request: Request, url: URL) => Response | undefined) | undefined;
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const requests = () => fetchStub.mock.calls.map(([r]) => r);
const reads = (path: RegExp) => requests().filter((r) => path.test(new URL(r.url).pathname));
const bodies = async () => Promise.all(reads(/^\/api\/v1\/work$/).filter((r) => r.method === 'POST').map(async (r) => JSON.parse(await r.clone().text())));

beforeEach(() => {
  resetStartLive();
  scenario = undefined;
  override = undefined;
  nav.push.mockReset();
  setCsrfToken(TOKEN);
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    const custom = override?.(request, url);
    if (custom) return custom;
    if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 'fresh', signed_in: true, next_url: '/' });
    const post = request.method === 'POST';
    const rawBytes = post ? Buffer.from(await request.clone().arrayBuffer()) : undefined;
    const [status, body] = startLive({ method: request.method.toLowerCase(), url, raw: rawBytes?.toString('utf8') ?? '', rawBytes, contentType: request.headers.get('content-type'), scenario, csrfOk: request.headers.get('x-csrftoken') === TOKEN, persona: 'pm' });
    return json(status, body);
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  vi.unstubAllGlobals();
  setCsrfToken(null);
});


const served = (key: string) => (startLive({ method: 'get', url: new URL('http://m/api/v1/lines'), persona: 'pm' })[1] as { items: Line[] }).items.find((l) => l.key === key) as Line;
const CASE_1 = '00000000-0000-4000-8000-000000000001';
const CASE_2 = '00000000-0000-4000-8000-000000000002';

async function openLine(title: string, heading: string) {
  render(<StartWorkDrawer onClose={vi.fn()} />);
  const chooser = await screen.findByRole('dialog');
  fireEvent.click(await within(chooser).findByRole('radio', { name: new RegExp(title) }));
  fireEvent.click(within(chooser).getByRole('button', { name: 'Next' }));
  return screen.findByRole('dialog', { name: heading });
}
const option = async (label: string | RegExp) => fireEvent.click(await screen.findByRole('option', { name: label }));
async function choose(dialog: HTMLElement, name: string, label: string | RegExp) {
  fireEvent.click(within(dialog).getByRole('combobox', { name: new RegExp(`^${name}`) }));
  await option(label);
}

describe('the chooser', () => {
  it('offers all four lines as choices, not "Not available here yet"', async () => {
    render(<StartWorkDrawer onClose={vi.fn()} />);
    const chooser = await screen.findByRole('dialog');
    for (const title of ['Log an engagement', 'Plan a project', 'Prepare an RFP response', 'Prepare a commercial submission']) {
      expect(await within(chooser).findByRole('radio', { name: new RegExp(title) })).toBeTruthy();
    }
    expect(chooser.querySelector('.sw-unavailable[data-line^="engagement"], .sw-unavailable[data-line^="planning"], .sw-unavailable[data-line^="rfp-response"], .sw-unavailable[data-line^="commercial"]')).toBeNull();
  });
});

describe('planning and commercial', () => {
  it('planning sends exactly the packet and the reference', async () => {
    const dialog = await openLine('Plan a project', 'Plan a project');
    await choose(dialog, 'Project', 'Project 01');
    await choose(dialog, 'Planning packet', /planning_packet/);
    fireEvent.change(within(dialog).getByLabelText('Reference'), { target: { value: 'PLAN-1' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Start planning' }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith('/work/13902'));
    expect(await bodies()).toEqual([{ line: 'planning/v1', case_id: CASE_1, case_revision: 4, idempotency_key: expect.any(String), intake: { packet_id: 81 }, reference: 'PLAN-1' }]);
  });

  it('commercial sends exactly the revision and the reference', async () => {
    const dialog = await openLine('Prepare a commercial submission', 'Prepare a commercial submission');
    await choose(dialog, 'Project', 'Project 01');
    await choose(dialog, 'Commercial revision', '4 · #91');
    fireEvent.change(within(dialog).getByLabelText('Reference'), { target: { value: 'COM-1' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Start submission' }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith('/work/13904'));
    expect(await bodies()).toEqual([{ line: 'commercial/v1', case_id: CASE_1, case_revision: 4, idempotency_key: expect.any(String), intake: { head_id: 91 }, reference: 'COM-1' }]);
  });

  it('an empty source says there is nothing to start from yet', async () => {
    override = (_r, url) => (url.pathname.endsWith('/intake-sources') ? json(200, { case_revision: 4, fields: [], field: 'packet_id', items: [], next_before: null }) : undefined);
    const dialog = await openLine('Plan a project', 'Plan a project');
    await choose(dialog, 'Project', 'Project 01');
    fireEvent.click(within(dialog).getByRole('combobox', { name: /^Planning packet/ }));
    expect(await screen.findByText('Nothing to start from yet on this project.')).toBeTruthy();
  });

  it('names each missing control and sends nothing', async () => {
    const dialog = await openLine('Plan a project', 'Plan a project');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Start planning' }));
    const summary = await screen.findByRole('alert');
    for (const text of ['Project is required.', 'Planning packet is required.', 'Reference is required.']) expect(within(summary).getByText(text)).toBeTruthy();
    expect(await bodies()).toEqual([]);
  });

  it('a 422 on the packet is drawn under its control', async () => {
    override = (r, url) => (r.method === 'POST' && url.pathname === '/api/v1/work' ? json(422, { code: 'invalid', message: 'Check.', fields: [{ name: 'intake.packet_id', message: 'Choose a current packet.' }] }) : undefined);
    const dialog = await openLine('Plan a project', 'Plan a project');
    await choose(dialog, 'Project', 'Project 01');
    await choose(dialog, 'Planning packet', /planning_packet/);
    fireEvent.change(within(dialog).getByLabelText('Reference'), { target: { value: 'PLAN-1' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Start planning' }));
    expect((await within(dialog).findAllByText('Choose a current packet.')).length).toBeGreaterThan(0);
    expect(dialog.querySelector('#sw-field-packet_id')?.textContent).toContain('Choose a current packet.');
    expect(nav.push).not.toHaveBeenCalled();
  });
});

describe('engagement', () => {
  const CASE_5 = '00000000-0000-4000-8000-000000000005';
  it('a project with no engagement yet and no won bid: route and source record, no reference asked, and the body is the route branch', async () => {
    const dialog = await openLine('Log an engagement', 'Log an engagement');
    await choose(dialog, 'Project', 'Project 05');
    await waitFor(() => expect(within(dialog).getByRole('combobox', { name: /^Source record/ })).toBeTruthy());
    fireEvent.click(within(dialog).getByRole('combobox', { name: /^Route/ }));
    await option(/Route B/);
    await choose(dialog, 'Source record', /Engagement source, version 2/);
    expect(within(dialog).queryByRole('combobox', { name: /^Won bid decision/ })).toBeNull();
    expect(within(dialog).queryByLabelText('Reference')).toBeNull();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Start engagement' }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith('/work/13901'));
    expect(await bodies()).toEqual([{ line: 'engagement/v1', case_id: CASE_5, case_revision: 4, idempotency_key: expect.any(String), intake: { route: 'B', evidence_id: 50 } }]);
  });

  it('a project with exactly one won bid has it chosen: Route A, the decision in plain words and its source record, started with no typing', async () => {
    const dialog = await openLine('Log an engagement', 'Log an engagement');
    await choose(dialog, 'Project', 'Project 01');
    const won = await within(dialog).findByRole('combobox', { name: /^Won bid decision/ });
    expect(won.textContent).toContain('Won on 7 Dec 2026 · AMG-RFP-2026-015');
    expect(within(dialog).getByRole('combobox', { name: /^Route/ }).textContent).toContain('Route A');
    expect(within(dialog).getByRole('combobox', { name: /^Source record/ }).textContent).toContain('RFP outcome');
    expect(within(dialog).queryByLabelText('Reference')).toBeNull();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Start engagement' }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith('/work/13901'));
    expect(await bodies()).toEqual([{ line: 'engagement/v1', case_id: CASE_1, case_revision: 4, idempotency_key: expect.any(String), intake: { route: 'A', evidence_id: 44, rfp_disposition: 1 } }]);
  });

  it('a project with its engagement captured starts from it: the body is the capture branch', async () => {
    const dialog = await openLine('Log an engagement', 'Log an engagement');
    await choose(dialog, 'Project', 'Project 02');
    expect(await within(dialog).findByText(/ENG-0012/)).toBeTruthy();
    expect(within(dialog).queryByRole('combobox', { name: /^Route/ })).toBeNull();
    expect(within(dialog).queryByLabelText('Reference')).toBeNull();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Start engagement' }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith('/work/13901'));
    expect(await bodies()).toEqual([{ line: 'engagement/v1', case_id: CASE_2, case_revision: 7, idempotency_key: expect.any(String), intake: { capture_id: 12 } }]);
  });

  it('with nothing chosen names the route and the source record', async () => {
    const dialog = await openLine('Log an engagement', 'Log an engagement');
    await choose(dialog, 'Project', 'Project 05');
    await waitFor(() => expect(within(dialog).getByRole('combobox', { name: /^Source record/ })).toBeTruthy());
    fireEvent.click(within(dialog).getByRole('button', { name: 'Start engagement' }));
    const summary = await screen.findByRole('alert');
    for (const text of ['Route is required.', 'Source record is required.']) expect(within(summary).getByText(text)).toBeTruthy();
    expect(within(summary).queryByText('Reference is required.')).toBeNull();
    expect(await bodies()).toEqual([]);
  });

  it('an empty source list says there is nothing to start from yet', async () => {
    override = (_r, url) => (url.pathname.endsWith('/engagement-intake') ? json(200, { revision: 4, capture: null, sources: [], won_dispositions: [], won_bids: [], next_before: null }) : undefined);
    const dialog = await openLine('Log an engagement', 'Log an engagement');
    await choose(dialog, 'Project', 'Project 01');
    fireEvent.click(await within(dialog).findByRole('combobox', { name: /^Source record/ }));
    expect(await screen.findByText('No source records on this project to start from yet.')).toBeTruthy();
  });
});

describe('RFP response', () => {
  it('sends the nested payload exactly: null for the records left empty and one object per matrix row', async () => {
    const dialog = await openLine('Prepare an RFP response', 'Prepare an RFP response');
    await choose(dialog, 'Project', 'Project 01');
    await choose(dialog, 'Plan', /plan · 2/);
    fireEvent.click(within(dialog).getByRole('button', { name: 'Add a matrix row' }));
    fireEvent.change(within(dialog).getByLabelText('Requirement key'), { target: { value: 'R-1' } });
    await choose(dialog, 'Source record', /requirements · 2/);
    fireEvent.change(within(dialog).getByLabelText('Response'), { target: { value: 'We will.' } });
    fireEvent.click(within(dialog).getByRole('radio', { name: 'Needs clarification' }));
    fireEvent.change(within(dialog).getByLabelText('Reference'), { target: { value: 'RFP-1' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Start response' }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith('/work/13903'));
    expect(await bodies()).toEqual([
      {
        line: 'rfp-response/v1',
        case_id: CASE_1,
        case_revision: 4,
        idempotency_key: expect.any(String),
        intake: { payload: { response_evidence: null, public_terms: null, lessons: null, sources: { requirements: null, plan: 71, costing: null }, matrix: [{ key: 'R-1', evidence_id: 71, response: 'We will.', disposition: 'clarification' }] } },
        reference: 'RFP-1',
      },
    ]);
  });

  it('a started row is checked before sending, and removing it leaves an empty matrix', async () => {
    const dialog = await openLine('Prepare an RFP response', 'Prepare an RFP response');
    await choose(dialog, 'Project', 'Project 01');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Add a matrix row' }));
    fireEvent.change(within(dialog).getByLabelText('Reference'), { target: { value: 'RFP-1' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Start response' }));
    const summary = await screen.findByRole('alert');
    for (const text of ['Row 1 requirement key is required.', 'Row 1 source record is required.', 'Row 1 response is required.', 'Row 1 how it is handled is required.']) expect(within(summary).getByText(text)).toBeTruthy();
    expect(await bodies()).toEqual([]);
    fireEvent.click(within(dialog).getByRole('button', { name: 'Remove row 1' }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Start response' }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith('/work/13903'));
    expect((await bodies())[0].intake.payload.matrix).toEqual([]);
  });

  it('a 422 on a matrix row is drawn under that row’s control', async () => {
    override = (r, url) => (r.method === 'POST' && url.pathname === '/api/v1/work' ? json(422, { code: 'invalid', message: 'Check.', fields: [{ name: 'intake.payload.matrix.0.response', message: 'Too long.' }] }) : undefined);
    const dialog = await openLine('Prepare an RFP response', 'Prepare an RFP response');
    await choose(dialog, 'Project', 'Project 01');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Add a matrix row' }));
    fireEvent.change(within(dialog).getByLabelText('Requirement key'), { target: { value: 'R-1' } });
    await choose(dialog, 'Source record', /requirements · 2/);
    fireEvent.change(within(dialog).getByLabelText('Response'), { target: { value: 'x' } });
    fireEvent.click(within(dialog).getByRole('radio', { name: 'Addressed' }));
    fireEvent.change(within(dialog).getByLabelText('Reference'), { target: { value: 'RFP-1' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Start response' }));
    expect((await within(dialog).findAllByText('Too long.')).length).toBeGreaterThan(0);
    expect(dialog.querySelector('[data-field="matrix_0"]')?.textContent).toContain('Too long.');
  });
});

describe('the line forms', () => {
  it('are only drawn for the served shapes they were built from', () => {
    for (const key of ['engagement/v1', 'planning/v1', 'rfp-response/v1', 'commercial/v1']) expect(served(key)).toBeTruthy();
  });
});
