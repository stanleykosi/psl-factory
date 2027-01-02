// @vitest-environment jsdom
// The three Finance lines on the FL4, FL5 and FL8 boards (14 Dec 2026): Fixed assets, Schedules and Cash forecast. The fetch stand-in serves the work
// item and its tracking (from the work mock's templates) and each line's own read in its live shape, and records the writes. The page draws what the
// read says and sends what the person pressed; the server checks every press again.
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { AddedRows, addedHeld, additionLimit } from '@/features/finance/forecast-stations/AddedRows';
import { forecastStationsAdapter } from '@/features/finance/forecast-stations/forecastStationsAdapter';
import { laidOver, rebaseAdded } from '@/features/finance/forecast-stations/drafts';
import { forecastStationCommands, plainHold, redraftPage, type ForecastRead, type Readback } from '@/features/finance/forecast-stations/model';
import { millions } from '@/features/finance/line-stations/common';
import { financeHeading } from '@/features/finance/line-stations/heading';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { POLL_MS } from '@/features/work-item/useWorkItem';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { workLive } from '../mock/work-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/9401', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const ID = 9401;
const CASE = '5b0c2f8e-3c1d-4e55-9a51-1c2d3e4f5a61';
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Bisi Ade', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
const HEADER = { entity: 'PSL Group', period: 'November 2026', finance_lead: 'Ada Okafor', preparer: 'Bisi Ade' };
const tokens = { expected_revision: 5, case_revision: 40 };

type Line = { line: string; panel: string; label: string; stations: [string, string][]; current: string; read: Record<string, unknown> };
const NOT_CHANGED = { changed: [], was_amount: null, was_expected_on: null, why: null };
const group = (count: number, unknown: number, total: string | null) => ({ count, known: count - unknown, unknown, known_total: total });

const LINES: Record<string, Line> = {
  ppe: {
    line: 'finance-ppe/v1',
    panel: 'ppe-stations',
    label: 'Fixed asset stations in order',
    stations: [['register', 'Register'], ['review_register', 'Review the register'], ['prepare', 'Schedule'], ['review', 'Review the schedule'], ['verify', 'Reviewed']],
    current: 'register',
    read: {
      ...tokens,
      stage: 'source_review',
      investigated: true,
      texts: {},
      header: HEADER,
      sent: null,
      register_review: null,
      schedule_review: null,
      register: {
        as_of: '2026-11-30',
        assets: 42,
        completeness: 'complete',
        opening_cost: '90000000.00',
        added: { count: 2, cost: '6300000.00', by_category: [{ category: 'Laptops', assets: 2, cost: '6300000.00' }] },
        disposed: { count: 0, cost: null },
        closing_cost: '96300000.00',
        control_cost: '96300000.00',
        ties: true,
        undated: [{ asset_id: 'FA-0107', category: 'Furniture' }],
      },
      schedule: null,
      rules: 'not_confirmed',
      hold: null,
      correction: null,
      reviewers: ['Adaeze Nwosu'],
      can_record: true,
      can_review: false,
    },
  },
  schedules: {
    line: 'finance-schedules/v1',
    panel: 'schedules-stations',
    label: 'Schedule stations in order',
    stations: [['inventory', 'Inventory'], ['ask', 'Ask the owners'], ['wait', 'Waiting for evidence'], ['review', 'Review'], ['verify', 'Verified'], ['export', 'Export']],
    current: 'inventory',
    read: {
      ...tokens,
      kind: 'inventory',
      holds: [],
      fixes: [],
      accounts: [],
      accounts_total: 0,
      no_postings: [],
      no_postings_total: 0,
      no_postings_words: 'No postings in QuickBooks this month',
      confirm: null,
      correction: null,
      stage: 'preparation',
      investigated: true,
      texts: {},
      header: HEADER,
      workbook: 'The workbook is attached',
      coverage: 'partial',
      schedules: [
        { key: 'Debtors ageing', purpose: 'Ages what clients owe.', feeds: ['Management accounts'], owner_id: null, owner: null, owner_named_in_workbook: false, needs: ['An owner'], restricted: false, request: null, reminded: false, delivery: null, reply: null },
        { key: 'Prepayments', purpose: 'Spreads what was paid ahead.', feeds: [], owner_id: 12, owner: 'Tunde Bello', owner_named_in_workbook: true, needs: [], restricted: false, request: null, reminded: false, delivery: null, reply: null },
      ],
      people: [{ id: 12, name: 'Tunde Bello', role: null }, { id: 13, name: 'Ngozi Eze', role: null }],
      inventory: null,
      requests: null,
      reminder: null,
      monthly_performance: { policy: 'undecided', recorded: null },
      rules: 'not_confirmed',
      review_hold: null,
      reviewers: ['Adaeze Nwosu'],
      can_record: true,
      can_review: false,
      links: 0,
      mine: [],
      replies: 0,
    },
  },
  forecast: {
    line: 'finance-forecast/v1',
    panel: 'forecast-stations',
    label: 'Cash forecast stations in order',
    stations: [['inputs', 'Money in and out'], ['opening', 'Opening cash'], ['review', 'Review the forecast'], ['versions', 'Internal and group versions'], ['actuals', 'Record the actuals'], ['roll', 'Roll forward']],
    current: 'inputs',
    read: {
      ...tokens,
      stage: 'source',
      audience: 'internal',
      investigated: true,
      texts: {},
      header: HEADER,
      inputs: {
        as_of: '2026-12-07',
        months: ['2026-12'],
        currency: 'NGN',
        entity: 'PSL Group',
        receivable: group(3, 1, '41000000.00'),
        other_inflow: group(1, 0, '2000000.00'),
        outflow: group(2, 0, '30500000.00'),
        commitments: { reported_commitment: group(1, 0, '20000000.00'), forecast_only: group(1, 0, '10500000.00') },
        money_in_known: '43000000.00',
        money_out_known: '30500000.00',
        net_known: '12500000.00',
        items: [
          { key: 'INV-0042', label: 'INV-0042', added: false, kind: 'receivable', owner: 'Harbourline Fresh Foods Ltd', amount: null, expected_on: '2026-12-18', original_due: '2026-12-10', commitment: 'none', uncertainty: null, ...NOT_CHANGED },
          { key: 'INV-0043', label: 'INV-0043', added: false, kind: 'receivable', owner: 'Kora Logistics', amount: '41000000.00', expected_on: '2026-12-20', original_due: '2026-12-15', commitment: 'none', uncertainty: null, ...NOT_CHANGED },
          { key: 'RENT-JAN', label: 'RENT-JAN', added: false, kind: 'outflow', owner: 'Landlord', amount: '30500000.00', expected_on: '2026-12-28', original_due: '2026-12-28', commitment: 'reported_commitment', uncertainty: null, ...NOT_CHANGED },
        ],
        openings: [{ account: 'GTBank operating', label: 'GTBank operating', amount: '18000000.00', observed_on: '2026-12-07', changed: false, was_amount: null, why: null }],
        opening_total: '18000000.00',
        accounts: ['GTBank operating'],
        inflows: 'complete',
        outflows: 'complete',
        omissions: [],
      },
      basis: null,
      asks: [],
      inputs_saved: null,
      opening_saved: null,
      review: null,
      method: 'not_confirmed',
      lowest: null,
      opening_cost: null,
      closing: null,
      weeks: [],
      lowest_week: null,
      release: { configured: false, roles: [], approvers: [], done: null, for_this_forecast: false, can_release: false, hold: 'PSL to confirm who approves the release of the forecast.' },
      roll: { done: null, start: null, weeks: null, can_roll: false, new_version: null, carried: 0 },
      changes: 0,
      unsettled: [],
      reviewers: [],
      can_record: true,
      can_review: false,
      can_actuals: false,
      receipts: 0,
      recipients: [],
      provisional: false,
      not_in: [],
      hold: null,
      internal_waits: null,
      in_books: [],
    },
  },
};

let current: Line;
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const writes = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST');
const item = () => {
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4101'), scenario: undefined, csrfOk: true, persona: 'finance_lead' }) as [number, Record<string, unknown>];
  return { ...template, id: ID, case_id: CASE, title: 'Finance line', line: current.line, state: 'waiting', status_label: 'Waiting', reference: null, output_url: null, tracking_url: `/api/v1/work/${ID}/tracking`, agent: null, blocker: null, revision: 5, case_revision: 40, actions: [], available_control: [], current_activity: null, tasks: [], panels: [{ key: current.panel, url: `/api/v1/work/${ID}/${current.panel}`, contract_path: `/api/v1/work/{work_id}/${current.panel}` }] };
};
const tracking = () => {
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4102/tracking'), scenario: undefined, csrfOk: true, persona: 'finance_lead' }) as [number, Record<string, unknown>];
  const at = current.stations.findIndex(([key]) => key === current.current);
  const stations = current.stations.map(([key, label], i) => ({ key, label, role: 'Finance', agent: false, status: i < at ? 'done' : i === at ? 'current' : 'todo' }));
  return { ...template, work_id: ID, line: { stations, current_station: current.current, closed: false, next_step: { text: 'Check Chidi’s work, then record it.', for_you: true, target: current.panel, button: 'Go to the page' } } };
};

beforeEach(() => {
  resetScopedWriteLocks();
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
    if (url.pathname === `/api/v1/work/${ID}`) return json(200, item());
    if (url.pathname === `/api/v1/work/${ID}/tracking`) return json(200, tracking());
    if (url.pathname === `/api/v1/work/${ID}/${current.panel}`) return json(200, current.read);
    if (current.panel === 'forecast-stations' && url.pathname === `/api/v1/work/${ID}/forecast`) {
      const { expected_revision, case_revision } = current.read;
      return json(200, { expected_revision, case_revision, review_roles: [], jobs: [], disclosure: null, result: null });
    }
    if (url.pathname.endsWith('/accounting-mappings/61')) return json(200, { id: 61, period: '2026-11', has_more_rows: false,
      rows: [{ origin: 'import', account: 'travel', account_name: 'Travel', report_line: 'opex', line_label: 'Operating expenses', unit: null, unit_label: 'Shared costs' }] });
    if (url.pathname.endsWith('/schedule-maps/confirmation')) return json(201, { confirmed: true });
    if (url.pathname.endsWith('/schedule-maps/drawing')) {
      // the read that follows offers the new draft with the ordinary confirmation
      current.read.confirm = { ...(current.read.confirm as Record<string, unknown>), label: 'Confirm the account maps for November 2026', redraw: false, said: null };
      return json(201, { drawn: true });
    }
    if (request.method === 'POST') return json(200, {});
    return json(404, { code: 'not_found', message: 'This record is unavailable.' });
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const open = async (which: keyof typeof LINES, wait: RegExp | string, patch: Record<string, unknown> = {}, at?: string) => {
  current = { ...LINES[which], current: at ?? LINES[which].current, read: { ...LINES[which].read, ...patch } };
  render(
    <ToastProvider>
      <LiveWorkItemView id={String(ID)} tab="overview" />
    </ToastProvider>,
  );
  await screen.findAllByText(wait);
  await screen.findAllByLabelText('Receipt');
};
const body = async (i = 0) => JSON.parse(await writes()[i][0].clone().text()) as Record<string, unknown>;

it('shows only the published BU totals and confirms the exact report without work revisions', async () => {
  current = { ...LINES.forecast, line: 'finance-bu/v1' };
  const report = { report_id: 72, period: '2026-11', currency: 'NGN', values: { 'BU-A': '220.00', 'BU-B': 30 }, receipt_id: null as number | null };
  const url = `/api/v1/work/${ID}`;
  fetchStub.mockImplementation(async request => {
    const path = new URL(request.url).pathname;
    if (path === url && request.method === 'GET') return json(200, {
      ...item(), title: 'Received aggregate report', revision: null, case_revision: null, tracking_url: null, proofs_url: null,
      state: report.receipt_id === null ? 'waiting' : 'verified', actions: [], panels: [], output_url: null, aggregate: report,
      tasks: [], screens: [], information: [], progress: null, available_control: [],
    });
    if (path === `${url}/aggregate-receipt` && request.method === 'POST') {
      report.receipt_id = 83;
      return json(200, { publication_id: 72, receipt_id: 83 });
    }
    return json(404, {});
  });
  render(<LiveWorkItemView id={String(ID)} tab="overview" />);
  const confirm = await screen.findByRole('button', { name: 'Confirm receipt' });
  expect(screen.getByRole('heading', { name: /Business unit totals for 2026-11/ })).toBeTruthy();
  expect(screen.getByText('Amount (NGN)')).toBeTruthy();
  expect(screen.getByRole('row', { name: /BU-A.*220.00/ })).toBeTruthy();
  expect(screen.getByRole('row', { name: /BU-B.*30.00/ })).toBeTruthy();
  expect(screen.getByText('Awaiting your receipt')).toBeTruthy();
  fireEvent.click(confirm);
  expect(await screen.findByText('Receipt confirmed (#83)')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Confirm receipt' })).toBeNull();
  expect(writes()[0][0].headers.get('X-CSRFToken')).toBe('t');
  expect(await body()).toEqual({ publication_id: 72 });
  expect(fetchStub.mock.calls.map(([r]) => [r.method, new URL(r.url).pathname])).toEqual([
    ['GET', url], ['POST', `${url}/aggregate-receipt`], ['GET', url],
  ]);
});

describe('the words the Finance pages use', () => {
  it('names the Finance Lead once, whatever the account is called', () => {
    const subtitle = (finance_lead: string) => financeHeading('finance-ppe/v1', { header: { ...HEADER, finance_lead }, investigated: true, texts: {} }, null, false).subtitle;
    expect(subtitle('Ada Okafor')).toContain('Finance Lead Ada Okafor');
    expect(subtitle('Finance Lead')).toMatch(/· Finance Lead$/);
    expect(subtitle('finance lead NG')).toMatch(/· finance lead NG$/);
  });

  it('says a hold in plain words and leaves a sentence that is already plain as it is', () => {
    expect(plainHold('Forecast sources, actuals, matches, date or policy changed; calculate and review current evidence'))
      .toBe('The figures or rules behind this forecast changed. Work it out again, then review it.');
    expect(plainHold('Some native binding is missing')).toBe('Something here has to be checked before this can be approved.');
    expect(plainHold('A matched actual was reversed. Undo the match first.')).toBe('A matched actual was reversed. Undo the match first.');
    expect(plainHold(null)).toBeNull();
  });

  it('a summary figure is cut from the exact string and unknown is never 0', () => {
    expect(millions('96300000.00')).toBe('₦96.3M');
    expect(millions('-12500000.00')).toBe('−₦12.5M');
    expect(millions(null)).toBe('Unknown');
  });
});

describe('FL4 Fixed assets', () => {
  it('draws the register check with its stations, header and the depreciation rules held as PSL to confirm', async () => {
    await open('ppe', /Chidi’s register check/);
    expect(screen.getByRole('list', { name: /Fixed asset stations in order/ })).toBeTruthy();
    expect(screen.getAllByText('Fixed assets').length).toBeGreaterThan(0);
    expect(screen.getAllByText(/PSL to confirm/).length).toBeGreaterThan(0);
    expect(screen.getByText('FA-0107')).toBeTruthy();
    expect(screen.getAllByText('₦96,300,000').length).toBeGreaterThan(0);
  });
  it('sends the register for review as the person’s own recorded step', async () => {
    await open('ppe', /Chidi’s register check/);
    fireEvent.click(screen.getByRole('button', { name: 'Send the register for review' }));
    await waitFor(() => expect(writes().length).toBe(1));
    expect(new URL(writes()[0][0].url).pathname).toBe(`/api/v1/work/${ID}/station-record`);
    expect(await body()).toMatchObject({ station: 'register', expected_revision: 5, case_revision: 40 });
  });
  it('holds the button with its reason while Chidi has not finished reading', async () => {
    await open('ppe', /Chidi/, { investigated: false });
    expect((screen.getByRole('button', { name: 'Send the register for review' }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getAllByText('Chidi has not finished reading the register.').length).toBeGreaterThan(0);
  });
  it('shows no send button to someone who may not record', async () => {
    await open('ppe', /Chidi’s register check/, { can_record: false });
    expect(screen.queryByRole('button', { name: 'Send the register for review' })).toBeNull();
  });
});

describe('Superseded Finance sources', () => {
  function staleSupplement(path: string) {
    const base = fetchStub.getMockImplementation()!;
    fetchStub.mockImplementation(async (request: Request) => new URL(request.url).pathname.endsWith(path)
      ? json(422, { code: 'action_unavailable', message: 'Superseded' }) : base(request));
  }

  it('can adopt the newer file register when the old assets read fails', async () => {
    staleSupplement('/assets');
    await open('ppe', /A newer register was recorded/, { correction: { register_id: 22, prior_id: null, ledger_id: null, newer_version: 3, notes: [] } });
    fireEvent.click(screen.getByRole('button', { name: 'Use register version 3' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await body()).toMatchObject({ line: 'finance-ppe/v1', source: { register_id: 22 } });
  });

  it('can correct a schedule even when the old parent is no longer current', async () => {
    staleSupplement('/finance-schedule');
    const source = { kind: 'income', parent_id: 46, evidence_id: 18, payload: null };
    await open('schedules', /The income schedule/, { kind: 'income', schedules: [], correction: { label: 'Use the newer records', source } });
    fireEvent.click(screen.getByRole('button', { name: 'Use the newer records' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await body()).toMatchObject({ line: 'finance-schedules/v1', source });
  });

  it.each(['review_rule_missing', 'reviewer_missing'])('explains %s in plain words', async (review_hold) => {
    await open('schedules', /Who reviews Finance work/, { stage: 'output_review', review_hold }, 'review');
    expect(screen.queryByText(review_hold)).toBeNull();
  });
});

describe('FL4 Fixed assets, a schedule held for want of an accounting note', () => {
  const HELD = {
    stage: 'calculation',
    hold: 'The schedule has to be compared with an accounting note, and none is chosen yet. Choose the accounting note to use.',
    correction: { register_id: 7, prior_id: null, ledger_id: null, newer_version: null, notes: [{ id: 31, label: 'Mapping notes for PSL Group, 3 Nov 2026' }] },
  };
  it('says why in plain words and lets the person choose the note, with a reason, as a correction', async () => {
    await open('ppe', /The schedule is held/, HELD, 'prepare');
    expect(screen.getAllByText(/none is chosen yet/).length).toBeGreaterThan(0);
    expect(screen.queryByText(/ledger_note_required/)).toBeNull();
    const press = screen.getByRole('button', { name: 'Use this accounting note' }) as HTMLButtonElement;
    expect(press.disabled).toBe(true);
    fireEvent.click(screen.getByRole('combobox', { name: 'Accounting note' }));
    fireEvent.click(screen.getByRole('option', { name: /Mapping notes for PSL Group/ }));
    fireEvent.change(screen.getByLabelText('Why this note'), { target: { value: 'The October mapping note' } });
    fireEvent.click(screen.getByRole('button', { name: 'Use this accounting note' }));
    await waitFor(() => expect(writes().length).toBe(1));
    expect(new URL(writes()[0][0].url).pathname).toBe(`/api/v1/work/${ID}/corrections`);
    expect(await body()).toMatchObject({ line: 'finance-ppe/v1', reason: 'The October mapping note', source: { register_id: 7, prior_id: null, ledger_id: 31 }, expected_revision: 5, case_revision: 40 });
  });
  it('offers no choice when the read offers none', async () => {
    await open('ppe', /The schedule is held/, { ...HELD, correction: null }, 'prepare');
    expect(screen.queryByRole('button', { name: 'Use this accounting note' })).toBeNull();
  });
});

describe('FL5 Schedules', () => {
  it('draws the inventory with each schedule, what it feeds and still needs, and the monthly performance decision unmade', async () => {
    await open('schedules', /Chidi’s schedule inventory/);
    expect(screen.getByRole('list', { name: /Schedule stations in order/ })).toBeTruthy();
    expect(screen.getByText('Debtors ageing')).toBeTruthy();
    expect(screen.getByText(/Still needs: An owner/)).toBeTruthy();
    expect(screen.getAllByText('PSL to confirm').length).toBeGreaterThan(0);
  });
  it('saves the inventory with the owner the person chose and the monthly choice', async () => {
    await open('schedules', /Chidi’s schedule inventory/);
    fireEvent.click(screen.getByRole('radio', { name: 'Handled separately' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save the inventory' }));
    await waitFor(() => expect(writes().length).toBe(1));
    expect(await body()).toMatchObject({ station: 'inventory', payload: { owners: { Prepayments: '12' }, monthly_performance: 'separate' } });
  });
  it('the second station sends what the person wrote, only for schedules with an owner', async () => {
    await open('schedules', /Chidi’s requests/, { inventory: { by: 'Bisi Ade', at: '2026-12-09T09:00:00Z', note: '' } }, 'ask');
    fireEvent.click(screen.getByRole('button', { name: /Send the 1 requests?/ }));
    await waitFor(() => expect(writes().length).toBe(1));
    const sent = (await body()) as { station: string; payload: { requests: { schedule: string; text: string }[] } };
    expect(sent.station).toBe('requests');
    expect(sent.payload.requests.map((r) => r.schedule)).toEqual(['Prepayments']);
  });
});

describe('FL5 Schedules, an income schedule', () => {
  it('draws the schedule’s own rows and says in plain words why it is held', async () => {
    const row = { key: 'timing', purpose: 'Treated as additive.', feeds: ['sales'], owner_id: null, owner: null, owner_named_in_workbook: false, needs: ['Row timing may repeat something already in the accounts.'], restricted: false, request: null, reminded: false, delivery: null, reply: null };
    await open('schedules', /The income schedule/, { kind: 'income', stage: 'source_correction', inventory: null, header: { ...HEADER, entity: 'synthetic-company', period: 'October 2026' }, holds: ['Row timing may repeat something already in the accounts. Keep it as a separate item, or merge it into the accounts.'], schedules: [row] });
    expect(screen.getAllByText(/Keep it as a separate item/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Treated as additive/).length).toBeGreaterThan(0);
    expect(screen.queryByText(/duplicate_unresolved/)).toBeNull();
    expect(screen.queryByRole('button', { name: 'Save the inventory' })).toBeNull();
  });
});

describe('FL5 Schedules, an income schedule that is held before it is prepared', () => {
  it('says each hold in plain words with the place that fixes it, never a rule key', async () => {
    const fixes = [{ text: 'The review of the account maps isn’t recorded for this month.', url: '/setup/rules/finance#management-accounts', where: 'Setup › Finance rules' },
      { text: 'PSL hasn’t set the source-total check yet (whether a source total is required and how big a difference is allowed).', url: '/setup/rules/finance#management-accounts', where: 'Setup › Finance rules › Management accounts' }];
    await open('schedules', /The income schedule/, { kind: 'income', stage: 'preparation', inventory: null, header: { ...HEADER, entity: 'synthetic-company', period: 'November 2026' }, holds: [], fixes, schedules: [] });
    expect(screen.getByText(/The review of the account maps isn’t recorded/)).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Setup › Finance rules' }).getAttribute('href')).toBe('/setup/rules/finance#management-accounts');
    expect(screen.getByText(/PSL hasn’t set the source-total check yet/)).toBeTruthy();
    expect(screen.queryByText(/D06\.|mapping #/)).toBeNull();
    expect(screen.getAllByText('HELD').length).toBeGreaterThan(0);
  });
});

describe('FL5 Schedules, holds you can act on', () => {
  const reviewed = { work_revision: 5, case_revision: 40, source_head_id: 9, mapping_id: 61, source_version: 3, review_fingerprint: 'c'.repeat(64) };
  const confirm = { ...reviewed, label: 'Confirm the account maps for November 2026', can: true, why: null, accounts: [], covers_maps: true, fingerprint: null, said: null };
  it('confirms the account maps from the held line and posts to the confirmation', async () => {
    await open('schedules', /The income schedule/, { kind: 'income', stage: 'preparation', inventory: null, header: { ...HEADER, entity: 'From QuickBooks', period: 'November 2026' }, holds: [], fixes: [], confirm, schedules: [] });
    expect((screen.getByRole('button', { name: confirm.label }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByText('Review the account mapping'));
    await screen.findByText('Travel');
    fireEvent.click(screen.getByRole('button', { name: confirm.label }));
    await waitFor(() => expect(writes().length).toBe(1));
    expect(writes()[0][0].url).toContain(`/api/v1/work/${ID}/schedule-maps/confirmation`);
    expect(await body()).toEqual(reviewed);
    await screen.findByText('Account maps confirmed.');
  });
  it('keeps a separate hold with the same account name and explains the disabled button', async () => {
    const names = ['Insurance', 'Staff training'];
    const why = 'The amount is not known. It is not counted as zero.';
    const heldAccounts = ['Insurance', 'Suspense'].map((account) => ({ account, why, where: 'Monthly Finance reports', url: '/finance/reports' }));
    const counted = { ...confirm, label: 'Count these 2 accounts as ₦0 and confirm the mapping', accounts: names, fingerprint: 'f'.repeat(64) };
    await open('schedules', /The income schedule/, { kind: 'income', stage: 'preparation', inventory: null, header: HEADER, holds: [], fixes: [], accounts: heldAccounts, accounts_total: 2, confirm: counted, schedules: [] });
    expect(screen.getByText('2 accounts had nothing posted this month, so their amounts can be ₦0.')).toBeTruthy();
    expect(screen.getAllByText('Insurance')).toHaveLength(2);
    expect(screen.getAllByText('Staff training')).toHaveLength(1);
    expect(screen.getByText('2 · not counted as zero')).toBeTruthy();
    expect(screen.getByText('Suspense')).toBeTruthy();
    const press = screen.getByRole('button', { name: counted.label }) as HTMLButtonElement;
    expect(press.disabled).toBe(true);
    expect(screen.getByText('Open the account mapping first.')).toBeTruthy();
    fireEvent.click(screen.getByText('Review the account mapping'));
    await screen.findByText('Travel');
    expect(press.disabled).toBe(false);
    expect(screen.queryByText('Open the account mapping first.')).toBeNull();
    // It names the mapping it is about to confirm, so it can still be read after a rule changed.
    const read = fetchStub.mock.calls.map(([r]) => new URL(r.url)).find((u) => u.pathname.endsWith('/accounting-mappings/61'));
    expect(read?.searchParams.get('confirming')).toBe(confirm.review_fingerprint);
  });
  it('requires fresh inspection after the server replaces a reviewed mapping', async () => {
    await open('schedules', /The income schedule/, { kind: 'income', stage: 'preparation', inventory: null, header: HEADER, holds: [], fixes: [], confirm, schedules: [] });
    expect(screen.getByText('1 reason')).toBeTruthy(); // the confirmation it waits for counts as a hold, never "Nothing"
    expect(screen.getByText('HELD')).toBeTruthy(); // and the badge says the same as the summary
    fireEvent.click(screen.getByText('Review the account mapping'));
    await screen.findByText('Travel');
    current.read.confirm = { ...confirm, review_fingerprint: 'd'.repeat(64) };
    fetchStub.mockResolvedValueOnce(json(409, { code: 'stale_version', message: 'Changed' }));
    fireEvent.click(screen.getByRole('button', { name: confirm.label }));
    await screen.findByText('Review the account mapping');
    expect(screen.queryByText('Travel')).toBeNull();
    expect((screen.getByRole('button', { name: confirm.label }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.queryByText('Account maps confirmed.')).toBeNull();
    expect(await body()).toEqual(reviewed);
  });
  const drawAgain = { ...confirm, label: 'Draw the mapping again', redraw: true, said: 'A finance rule changed the account mapping after it was drawn. Draw it again, then check it before you confirm it.' };
  const income = { kind: 'income', stage: 'preparation', inventory: null, header: HEADER, holds: [], fixes: [], schedules: [] };
  it('draws the mapping again first, confirms nothing, and asks for the new draft to be opened', async () => {
    await open('schedules', /The income schedule/, { ...income, confirm: drawAgain });
    const press = screen.getByRole('button', { name: drawAgain.label }) as HTMLButtonElement;
    expect(press.disabled).toBe(false);
    expect(screen.getByText(drawAgain.said)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /account mapping$/ })).toBeNull();
    expect(screen.queryByText('Open the account mapping first.')).toBeNull();
    fireEvent.click(press);
    const next = await screen.findByRole('button', { name: confirm.label });
    expect((next as HTMLButtonElement).disabled).toBe(true);
    expect(writes().map(([r]) => new URL(r.url).pathname)).toEqual([`/api/v1/work/${ID}/schedule-maps/drawing`]);
    expect(await body()).toEqual({});
    expect(await screen.findByText('The mapping is up to date. Check it, then confirm it.')).toBeTruthy();
  });
  it('says why the mapping cannot be drawn again, with no button', async () => {
    const why = 'The account maps are set for December 2026, not November 2026. Use them for November 2026 in Setup › Finance rules › Management accounts.';
    await open('schedules', /The income schedule/, { ...income, confirm: { ...drawAgain, can: false, why, where: { label: 'Open Setup › Finance rules', url: '/setup/rules/finance#management-accounts' }, said: 'The account mapping cannot be confirmed yet.' } });
    expect(screen.getByText(why, { exact: false })).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Open Setup › Finance rules' }).getAttribute('href')).toBe('/setup/rules/finance#management-accounts');
    expect(screen.queryByRole('button', { name: drawAgain.label })).toBeNull();
    expect(writes()).toHaveLength(0);
  });
  it('says in words who may confirm when this person may not, with no button', async () => {
    await open('schedules', /The income schedule/, { kind: 'income', stage: 'preparation', inventory: null, header: HEADER, holds: [], fixes: [], confirm: { ...confirm, can: false, why: 'Only the Finance Lead confirms them.' }, schedules: [] });
    expect(screen.queryByRole('button', { name: confirm.label })).toBeNull();
    expect(screen.getByText('Only the Finance Lead confirms them.')).toBeTruthy();
  });
  it('names each account that is not placed, with where it is fixed, and each row with its account and amount', async () => {
    const row = { key: 'S-1', purpose: 'Sales · −₦1,200 · A breakdown row.', feeds: [], owner_id: null, owner: null, owner_named_in_workbook: false, needs: [], restricted: false, request: null, reminded: false, delivery: null, reply: null };
    const accounts = [{ account: 'Travel', why: 'Not placed on a report line yet.', url: '/setup/rules/finance#management-accounts', where: 'Setup › Finance rules › Management accounts' }];
    await open('schedules', /The income schedule/, { kind: 'income', stage: 'preparation', inventory: null, header: HEADER, holds: [], fixes: [], accounts, accounts_total: 3, schedules: [row] });
    expect(screen.getByText('Travel')).toBeTruthy();
    expect(screen.getByText(/Not placed on a report line yet/)).toBeTruthy();
    expect(screen.getByText(/1 of 3/)).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Setup › Finance rules › Management accounts' }).getAttribute('href')).toBe('/setup/rules/finance#management-accounts');
    expect(screen.getByText(/Sales · −₦1,200 · A breakdown row\./)).toBeTruthy();
  });
});

describe('FL5 Schedules, accounts with no postings', () => {
  it('counts them as ₦0 and says why', async () => {
    await open('schedules', /The income schedule/, { kind: 'income', stage: 'preparation', inventory: null, header: HEADER, holds: [], fixes: [], accounts: [], accounts_total: 0, no_postings: [{ account: 'Training', basis: 'no_postings' }], no_postings_total: 1, schedules: [] });
    expect(screen.getByText('Training')).toBeTruthy();
    expect(screen.getByText(/₦0 · No postings in QuickBooks this month/)).toBeTruthy();
  });
  it('requires a new review when only the counting fingerprint changes', async () => {
    const confirm = { work_revision: 5, case_revision: 40, source_head_id: 9, mapping_id: 61, source_version: 3, review_fingerprint: 'c'.repeat(64),
      label: 'Count and confirm', can: true, accounts: ['Training'], covers_maps: false, fingerprint: 'f'.repeat(64) };
    await open('schedules', /The income schedule/, { kind: 'income', confirm, schedules: [] });
    fireEvent.click(screen.getByText('Review the account mapping'));
    await screen.findByText('Travel');
    current.read.confirm = { ...confirm, fingerprint: 'a'.repeat(64) };
    fetchStub.mockResolvedValueOnce(json(409, { code: 'stale_version', message: 'Changed' }));
    fireEvent.click(screen.getByRole('button', { name: confirm.label }));
    await screen.findByText('Review the account mapping');
    expect((screen.getByRole('button', { name: confirm.label }) as HTMLButtonElement).disabled).toBe(true);
    expect(await body()).toMatchObject({ fingerprint: confirm.fingerprint });
  });

  it('names the accounts before offering to count them as ₦0', async () => {
    const reviewed = { work_revision: 5, case_revision: 40, source_head_id: 9, mapping_id: 61, source_version: 3, review_fingerprint: 'c'.repeat(64) };
    const confirm = { ...reviewed, label: 'Count this account as ₦0 and confirm the mapping', can: true, why: null, accounts: ['Training'], covers_maps: false, fingerprint: 'f'.repeat(64) };
    await open('schedules', /The income schedule/, { kind: 'income', stage: 'preparation', inventory: null, header: HEADER, holds: [], fixes: [], confirm, schedules: [] });
    expect(screen.getByText('Training').parentElement?.textContent).toBe('Training · No postings in QuickBooks this month');
    fireEvent.click(screen.getByText('Review the account mapping'));
    await screen.findByText('Travel');
    fireEvent.click(screen.getByRole('button', { name: confirm.label }));
    await waitFor(() => expect(writes().length).toBe(1));
    expect(await body()).toEqual({ ...reviewed, fingerprint: confirm.fingerprint });
  });
});

describe('FL5 Schedules, the owners', () => {
  const asked = { by: 'Ada Okafor', at: '2026-12-11T09:00:00Z', note: '' };
  it('shows the delivery receipt and what each owner sent back while it waits', async () => {
    const schedules = [
      { key: 'Tax working', purpose: 'p', feeds: [], owner_id: 12, owner: 'Tunde Bello', owner_named_in_workbook: true, needs: [], restricted: false, request: 'Please send an example.', reminded: false,
        delivery: { to: 'Tunde Bello', at: '2026-12-11T09:00:00Z', seen_at: '2026-12-11T10:00:00Z', reminders: 0 }, reply: { by: 'Tunde Bello', at: '2026-12-11T11:00:00Z', note: 'Attached: tax example.', evidence_id: 7 } },
      { key: 'Loan schedule', purpose: 'p', feeds: [], owner_id: 13, owner: 'Ngozi Eze', owner_named_in_workbook: true, needs: [], restricted: false, request: 'Please send the file.', reminded: false,
        delivery: { to: 'Ngozi Eze', at: '2026-12-11T09:00:00Z', seen_at: null, reminders: 1 }, reply: null },
    ];
    await open('schedules', /Waiting for the owners’ evidence/, { schedules, inventory: asked, requests: asked, replies: 1 }, 'wait');
    expect(screen.getByText(/Attached: tax example/)).toBeTruthy();
    expect(screen.getByText(/not opened yet, reminded 1 time/)).toBeTruthy();
    expect(screen.getAllByText('Received').length).toBeGreaterThan(0);
  });
  it('an owner answers the request sent to them', async () => {
    const mine = [{ schedule: 'Loan schedule', text: 'Please send the file.', at: '2026-12-11T09:00:00Z', answered: false }];
    await open('schedules', /Waiting for the owners’ evidence/, { inventory: asked, requests: asked, mine, can_record: false }, 'wait');
    fireEvent.change(screen.getByLabelText('Your answer for Loan schedule'), { target: { value: 'Here it is.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send the evidence' }));
    await waitFor(() => expect(writes().length).toBe(1));
    expect(writes()[0][0].url).toContain('/schedule-reply');
    expect(await body()).toMatchObject({ schedule: 'Loan schedule', note: 'Here it is.' });
  });
});

describe('FL8 Cash forecast', () => {
  const ctx = { workId: ID, caseId: CASE, revision: 5, caseRevision: 40 };
  const ref = { key: 'forecast-stations', url: '' };
  const detail = { ...tokens, scenario_id: 1, run_id: 2, review_roles: ['Finance'], jobs: [], disclosure: null, result: { periods: [] } };
  const delivery = async (status: string) => {
    const serve = fetchStub.getMockImplementation()!;
    const jobs = [{ id: 41, status, receipt_ids: [], can_retry: true, can_operate: true }];
    fetchStub.mockImplementation(async req => req.url.endsWith('/forecast')
      ? json(200, { ...detail, jobs, observation: null, review_roles: [] }) : serve(req));
    await open('forecast', 'Delivery job 41', {}, 'versions');
    return within(screen.getByRole('region', { name: 'Delivery job 41' }));
  };

  it.each([['Retry', 'retry'], ['Cancel delivery', 'cancel']])('lets an operator use %s for a held delivery without an observation', async (label, operation) => {
    const job = await delivery('held');
    expect(job.queryByText('Record what happened')).toBeNull();
    fireEvent.click(job.getByRole('button', { name: label }));
    expect(writes()).toHaveLength(0);
    fireEvent.change(job.getByLabelText('Reason (needed)'), { target: { value: 'Checked the original delivery' } });
    fireEvent.click(job.getByRole('button', { name: `Confirm: ${label.toLowerCase()}` }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(new URL(writes()[0][0].url).pathname).toBe(`/api/v1/work/${ID}/forecast/lifecycle`);
    expect(await body()).toEqual({ ...tokens, action: 'operate', job_id: 41, operation, reason: 'Checked the original delivery' });
  });

  it('requires a recorded observation before operating an uncertain delivery', async () => {
    const job = await delivery('uncertain');
    for (const name of ['Retry', 'Cancel delivery']) {
      expect((job.getByRole('button', { name }) as HTMLButtonElement).disabled).toBe(true);
    }
    expect(writes()).toHaveLength(0);
    fireEvent.click(job.getByRole('radio', { name: /tell yet/ }));
    fireEvent.click(job.getByRole('button', { name: 'Record' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    const request = writes()[0][0];
    expect(new URL(request.url).pathname).toBe(`/api/v1/work/${ID}/forecast/observations`);
    expect(Object.fromEntries(await request.clone().formData())).toEqual({ expected_revision: '5', case_revision: '40', job_id: '41', outcome: 'unknown' });
  });

  it('uses distinct forecast evidence for each actuals action and closes a Matched row after reload', async () => {
    const serve = fetchStub.getMockImplementation()!;
    const choices = { actual: [{ id: 188, label: 'Actual statement' }], match: [{ id: 189, label: 'Match evidence' }] };
    let matched = false;
    fetchStub.mockImplementation(async req => {
      if (req.url.endsWith('/forecast')) {
        if (req.method === 'POST') {
          matched = (await req.clone().json()).action === 'match';
          return json(201, { record_id: 81 });
        }
        return json(200, { ...detail, evidence_choices: choices, review_roles: [], result: { currency: 'NGN', periods: [{ month: '2026-12' }] } });
      }
      if (req.url.endsWith('/forecast/actuals/2026-12')) return json(200, {
        ...tokens, scenario_id: 1, month: '2026-12', history: [], more_history: false, more_actuals: false, more_notes: false,
        actuals: [{ id: 5, verified: true, amount: '15', direction: 'inflow' }],
        rows: [{ key: 'INV-42', expected: '15', actual: matched ? '15' : null, status: matched ? 'Matched' : 'Awaiting match', notes: [] }],
      });
      return serve(req);
    });
    await open('forecast', 'Actuals by month', { can_actuals: true }, 'actuals');
    fireEvent.click(screen.getByRole('combobox', { name: 'Month' }));
    fireEvent.click(screen.getByRole('option', { name: '2026-12' }));
    const record = within(await screen.findByRole('region', { name: 'Record an actual' }));
    fireEvent.click(record.getByRole('combobox', { name: 'Evidence' }));
    expect(screen.queryByRole('option', { name: 'Match evidence' })).toBeNull();
    fireEvent.click(screen.getByRole('option', { name: 'Actual statement' }));
    fireEvent.click(record.getByRole('button', { name: 'Record actual' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await body()).toMatchObject({ action: 'actual', evidence_id: 188, lot_id: null });
    await waitFor(() => expect((screen.getByRole('button', { name: 'Match' }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole('button', { name: 'Match' }));
    const form = within(screen.getByRole('group', { name: 'Match INV-42' }));
    fireEvent.click(form.getByRole('combobox', { name: 'Actual' }));
    fireEvent.click(screen.getByRole('option', { name: /Actual 5/ }));
    fireEvent.change(form.getByLabelText('Amount'), { target: { value: '15' } });
    fireEvent.click(form.getByRole('combobox', { name: 'Evidence' }));
    expect(screen.queryByRole('option', { name: 'Actual statement' })).toBeNull();
    fireEvent.click(screen.getByRole('option', { name: 'Match evidence' }));
    fireEvent.click(form.getByRole('button', { name: 'Match actual' }));
    await screen.findByText('Matched');
    expect(await body(1)).toMatchObject({ action: 'match', evidence_id: 189, item_key: 'INV-42', actual_id: 5, amount: '15' });
    expect(screen.queryByRole('group', { name: 'Match INV-42' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Match' })).toBeNull();
    expect(fetchStub.mock.calls.some(([r]) => r.url.includes('/history'))).toBe(false);
  });

  it.each(['expected_revision', 'case_revision'] as const)('discards and reloads both reads on a different %s', async field => {
    const stale = { ...detail, [field]: 99 };
    const pair = { st: LINES.forecast.read, forecast: stale } as unknown as Readback;
    expect(forecastStationCommands(pair, ctx)).toEqual([]);
    let reads = 0;
    fetchStub.mockImplementation(async req => json(200, req.url.endsWith('/forecast') ? (++reads === 1 ? stale : detail) : pair.st));
    const currentPair = await forecastStationsAdapter.read(ref, ctx);
    expect(fetchStub).toHaveBeenCalledTimes(4);
    expect(forecastStationCommands(currentPair, ctx).some(c => c.id === 'forecast.review')).toBe(true);
    fetchStub.mockImplementation(async req => json(200, req.url.endsWith('/forecast') ? stale : pair.st));
    await expect(forecastStationsAdapter.read(ref, ctx)).rejects.toThrow(/changed while loading/);
  });

  it.each(['books', 'result', 'added label', 'disclosure'])('refuses malformed %s before creating decisions', async field => {
    const st = { ...LINES.forecast.read };
    if (field === 'books') st.in_books = [null];
    if (field === 'added label') st.inputs = { ...(st.inputs as object), items: [{ key: 'saved', added: true, label: null }] };
    const forecast = { ...detail, result: field === 'result' ? {} : detail.result };
    if (field === 'disclosure') Reflect.deleteProperty(forecast, 'disclosure');
    expect(forecastStationCommands({ st, forecast } as unknown as Readback, ctx)).toEqual([]);
    fetchStub.mockImplementation(async req => json(200, req.url.endsWith('/forecast') ? forecast : st));
    await expect(forecastStationsAdapter.read(ref, ctx)).rejects.toMatchObject({ status: 502 });
  });

  it('keeps inputs usable and withholds decisions when a weekly date is invalid', async () => {
    const weeks = [{ week: 1, from: '2026-12-07', to: 'N/A', closing: null }];
    await open('forecast', /Chidi’s read of money in and out/, { weeks });
    expect(screen.getByLabelText('RENT-JAN, amount')).toBeTruthy();
    const pair = { st: current.read, forecast: detail } as unknown as Readback;
    expect(forecastStationCommands(pair, ctx).map(c => c.id)).toEqual(['forecast-stations.inputs', 'forecast-stations.opening']);
  });

  it.each([
    ['complete', 2, 51, 'Complete'],
    ['publication', 0, null, 'Awaiting group review'],
    ['group_review', 0, 51, 'In review'],
    ['publication', 0, 51, 'Approved, awaiting delivery'],
    ['publication', 1, 51, 'Delivery in progress'],
  ] as const)('labels group delivery at %s with %i receipts and version %s', async (stage, receipts, version_id, expected) => {
      const serve = fetchStub.getMockImplementation()!;
      fetchStub.mockImplementation(async req => req.url.endsWith('/forecast')
        ? json(200, { ...detail, stage, audience: 'group', version_id, review_roles: [] }) : serve(req));
      await open('forecast', /Internal and group versions/, { stage, audience: 'group', receipts }, 'versions');
      expect(screen.getAllByText(expected).length).toBeGreaterThan(0);
      if (version_id === null) expect(screen.queryByText('Approved, awaiting delivery')).toBeNull();
      expect(screen.getByText('Group delivery receipts')).toBeTruthy();
      expect(screen.queryByText('Internal version')).toBeNull();
      if (stage !== 'group_review') expect(screen.queryByText('In review')).toBeNull();
    });

  it('submits an exact signed opening with eight decimals', async () => {
    await open('forecast', /Chidi’s opening cash/, { inputs_saved: { by: 'Ada', at: '2026-12-09T09:00:00Z', note: '' } }, 'opening');
    fireEvent.change(screen.getByLabelText('GTBank operating, balance'), { target: { value: '-75.12345678' } });
    fireEvent.change(screen.getByLabelText('GTBank operating, your reason'), { target: { value: 'Overdraft' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save the opening cash' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await body()).toMatchObject({ payload: { changes: [{ amount: '-75.12345678' }] } });
  });

  it('says the inputs were saved only when they were', async () => {
    await open('forecast', /Not checked yet/, { stage: 'review' }, 'review');
    expect(screen.queryByText(/saved the inputs and Chidi/)).toBeNull();
    cleanup();
    await open('forecast', /saved the inputs and Chidi/, { stage: 'review', inputs_saved: { by: 'Bisi Ade', at: '2026-12-09T09:00:00Z', note: '' } }, 'review');
    expect(screen.queryByText(/Not checked yet/)).toBeNull();
    expect(screen.getAllByText(/Inputs saved · /).length).toBeGreaterThan(0);
  });

  it('accepts eight decimal places on a forecast item without accepting a negative item', async () => {
    await open('forecast', /Chidi’s read of money in and out/);
    const field = screen.getByLabelText('RENT-JAN, amount');
    fireEvent.change(field, { target: { value: '-1' } });
    expect(screen.getByText('Negative amounts are not allowed.')).toBeTruthy();
    fireEvent.change(field, { target: { value: '0.12345678' } });
    fireEvent.change(screen.getByLabelText('RENT-JAN, your reason'), { target: { value: 'Exact rate' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save the inputs' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await body()).toMatchObject({ payload: { changes: [{ amount: '0.12345678' }] } });
  });
  it('draws the inputs with unknown amounts as Unknown, never 0', async () => {
    await open('forecast', /Chidi’s read of money in and out/);
    expect(screen.getByRole('list', { name: /Cash forecast stations in order/ })).toBeTruthy();
    expect(screen.getByText('INV-0042')).toBeTruthy();
    expect(screen.getAllByText('Unknown').length).toBeGreaterThan(0);
    expect(screen.getAllByText('₦10,500,000').length).toBeGreaterThan(0);
  });
  it('saves the inputs, then the opening cash, as recorded steps', async () => {
    await open('forecast', /Chidi’s read of money in and out/);
    fireEvent.click(screen.getByRole('button', { name: 'Save the inputs' }));
    await waitFor(() => expect(writes().length).toBe(1));
    expect(await body()).toMatchObject({ station: 'inputs', payload: { changes: [] } });
  });
  it('a changed amount shows what it was, needs a reason, recalculates the summary and is sent with the reason', async () => {
    await open('forecast', /Chidi’s read of money in and out/);
    fireEvent.change(screen.getByLabelText('RENT-JAN, amount'), { target: { value: '31,500,000' } });
    expect(screen.getByText(/Changed · was ₦30,500,000/)).toBeTruthy();
    expect(screen.getAllByText('₦9,500,000').length).toBeGreaterThan(0);
    const save = screen.getByRole('button', { name: 'Save the inputs' });
    expect((save as HTMLButtonElement).disabled || save.getAttribute('aria-disabled') === 'true').toBe(true);
    fireEvent.change(screen.getByLabelText('RENT-JAN, your reason'), { target: { value: 'The landlord raised it.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save the inputs' }));
    await waitFor(() => expect(writes().length).toBe(1));
    expect(await body()).toMatchObject({ station: 'inputs', payload: { changes: [{ key: 'RENT-JAN', amount: '31500000', why: 'The landlord raised it.' }] } });
  });
  it('an unknown amount stays Unknown and is left out of the totals until the person types one', async () => {
    await open('forecast', /Chidi’s read of money in and out/);
    expect((screen.getByLabelText('INV-0042, amount') as HTMLInputElement).value).toBe('');
    expect(screen.getAllByText('₦41,000,000').length).toBeGreaterThan(0);
  });
  it('holds the release and says PSL to confirm who approves when Setup names no approver', async () => {
    await open('forecast', /Internal and group versions/, { stage: 'publication', approval_current: true, review: { verdict: 'approve', role: 'Finance', by: 'Adaeze Nwosu', at: '2026-12-08T09:45:00Z', note: '' } }, 'versions');
    expect(screen.getAllByText(/PSL to confirm who approves the release of the forecast/).length).toBeGreaterThan(0);
    expect(screen.queryByText(/Approved by/)).toBeNull();
  });
  it('the approver of the release records it as their own step', async () => {
    const release = { configured: true, roles: ['Finance'], approvers: ['Ada Okafor'], done: null, for_this_forecast: false, can_release: true, hold: null };
    await open('forecast', /Internal and group versions/, { stage: 'publication', approval_current: true, release, review: { verdict: 'approve', role: 'Finance', by: 'Adaeze Nwosu', at: '2026-12-08T09:45:00Z', note: '' } }, 'versions');
    fireEvent.click(screen.getByRole('button', { name: 'Approve the internal release' }));
    await waitFor(() => expect(writes().length).toBe(1));
    expect(await body()).toMatchObject({ station: 'release' });
  });
  it('says why a forecast cannot be released, and offers no release', async () => {
    const hold = 'It can’t be released: the person who prepared its inputs no longer has access to do that.';
    const release = { configured: true, roles: ['Finance'], approvers: ['Ada Okafor'], done: null, for_this_forecast: false, can_release: false, hold };
    await open('forecast', /Internal and group versions/, { stage: 'publication', approval_current: true, release, review: { verdict: 'approve', role: 'Finance', by: 'Adaeze Nwosu', at: '2026-12-08T09:45:00Z', note: '' } }, 'versions');
    expect(screen.getByText(hold)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Approve the internal release' })).toBeNull();
  });
  it('draws the closing cash by week and leaves a week that cannot be known blank', async () => {
    const weeks = [
      { week: 1, from: '2026-12-07', to: '2026-12-13', inflow: '5', outflow: '2', closing: '10' },
      { week: 2, from: '2026-12-14', to: '2026-12-20', inflow: null, outflow: '1', closing: null },
    ];
    await open('forecast', /What you are reviewing/, { stage: 'review', weeks, lowest_week: { week: 1, closing: '10' } }, 'review');
    expect(screen.getByRole('img', { name: /Weekly closing cash\. Lowest: week 1/ })).toBeTruthy();
    expect(screen.getByText(/left blank/)).toBeTruthy();
  });
  it('rolls forward the items the person carries, each with its new date and reason', async () => {
    const roll = { done: null, start: null, weeks: null, can_roll: true, new_version: null, carried: 0 };
    const unsettled = [{ key: 'INV-0043', label: 'INV-0043', added: false, kind: 'receivable', residual: '4100000', expected_on: '2026-12-20', owner: 'Kora Logistics', rolled: 2, carry: null }];
    await open('forecast', /Roll to the next period|The roll to the next period/, { stage: 'complete', roll, unsettled, weeks: [{ week: 1, from: '2026-12-07', to: '2026-12-13', inflow: '0', outflow: '0', closing: '1' }] }, 'roll');
    fireEvent.click(screen.getByLabelText(/Carry forward/));
    fireEvent.change(screen.getByLabelText('INV-0043, new date'), { target: { value: '2027-01-29' } });
    fireEvent.change(screen.getByLabelText('INV-0043, your reason'), { target: { value: 'Paid in the January run.' } });
    expect(screen.getByText(/Changed · was/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Roll the items' }));
    await waitFor(() => expect(writes().length).toBe(1));
    expect(await body()).toMatchObject({ station: 'roll', payload: { start: '2026-12-14', weeks: 13, items: [{ key: 'INV-0043', new_date: '2027-01-29', why: 'Paid in the January run.' }] } });
  });
  it('holds the currency scope and the calculation chain as PSL to confirm on the opening cash', async () => {
    await open('forecast', /Chidi’s opening cash/, { inputs_saved: { by: 'Bisi Ade', at: '2026-12-09T09:00:00Z', note: '' } }, 'opening');
    expect(screen.getAllByText('PSL to confirm').length).toBeGreaterThan(0);
    expect(screen.getAllByText('₦18,000,000').length).toBeGreaterThan(0);
  });
});

describe('FL8 Cash forecast, the books and a forecast with gaps (24 Dec 2026)', () => {
  const owed = { key: '1200', account: 'Sample customers', balance: '7000', remaining: '7000', excess: false, direction: 'in', group: 'owed', note: null, added: false };
  const other = { key: '2300', account: 'Sample tax payable', balance: '900', remaining: '900', excess: false, direction: 'out', group: 'check', note: null, added: false };
  const linkedInputs = (amount: string) => ({ ...(LINES.forecast.read.inputs as Record<string, unknown>), items: [
    { added: true, key: 'added-1', book_key: owed.key, label: 'First part', kind: 'other_inflow', amount, expected_on: '2026-12-10', why: 'Part' },
  ] });

  it.each([4000, '4oops', '4,00', '-3', '7001', null, undefined])('blocks placement for an invalid or missing remainder (%j) even after another edit', async remaining => {
    await open('forecast', /Chidi’s read of money in and out/, { inputs: linkedInputs('3000'), in_books: [{ ...owed, remaining }] });
    const add = screen.getByRole('button', { name: 'Add Sample customers to the forecast' }) as HTMLButtonElement;
    expect(screen.getByText('Remaining amount unknown')).toBeTruthy();
    expect(add.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('First part, why'), { target: { value: 'Other edit' } });
    fireEvent.click(add);
    expect(add.disabled).toBe(true);
    expect(screen.queryByLabelText('Sample customers, amount')).toBeNull();
    expect(writes()).toHaveLength(0);
  });

  it('retains the independent invoice warning while correcting and recreating an excess', async () => {
    const warning = 'It may include the 1 invoice already in this forecast. Check before you add it.';
    const note = warning + ' The amount placed exceeds the book balance by ₦1000. Correct the linked rows.';
    await open('forecast', /Chidi’s read of money in and out/, { inputs: linkedInputs('8000'), in_books: [{ ...owed, remaining: '0', excess: true, note }] });
    const amount = screen.getByLabelText('First part, amount');
    fireEvent.change(amount, { target: { value: '3000' } });
    expect(screen.getByText(warning)).toBeTruthy();
    expect(screen.queryByText(/exceeds the book balance/)).toBeNull();
    expect(screen.getByText(/4,000.* remaining/)).toBeTruthy();
    fireEvent.change(amount, { target: { value: '9000' } });
    expect(screen.getByText(/invoice already in this forecast/)).toBeTruthy();
    expect(screen.getAllByText(/exceeds the book balance/)).toHaveLength(1);
  });

  it('restores the outstanding account and add action when a draft reverses direction', async () => {
    const inputs = { ...(LINES.forecast.read.inputs as Record<string, unknown>), items: [], receivable: group(0, 0, '0') };
    await open('forecast', /Chidi’s read of money in and out/, { inputs, in_books: [owed] });
    const add = () => screen.getByRole('button', { name: 'Add Sample customers to the forecast' }) as HTMLButtonElement;
    fireEvent.click(add());
    expect(screen.getByText('Added to this draft')).toBeTruthy();
    fireEvent.click(screen.getByRole('radio', { name: 'Money out' }));
    expect(screen.queryByText('Added to this draft')).toBeNull();
    expect(screen.getByText('In the books, not placed yet')).toBeTruthy();
    expect(screen.getByText('None placed')).toBeTruthy();
    expect(add().disabled).toBe(false);
    fireEvent.click(screen.getByRole('radio', { name: 'Money in' }));
    expect(add().disabled).toBe(true);
  });

  it('lists what the books show as owed, not as nothing owed, and fills the add-a-row form without a date', async () => {
    const inputs = { ...(LINES.forecast.read.inputs as Record<string, unknown>), items: [], receivable: group(0, 0, '0') };
    await open('forecast', /Chidi’s read of money in and out/, { inputs, in_books: [owed, other] });
    expect(screen.getByText('In the books, not placed yet')).toBeTruthy();
    expect(screen.getByText('Check whether any of this moves in these months')).toBeTruthy();
    expect(screen.getByText('None placed')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Add Sample customers to the forecast' }));
    expect((screen.getByLabelText('Sample customers, what it is') as HTMLInputElement).value).toBe('Sample customers');
    expect((screen.getByLabelText('Sample customers, expected date') as HTMLInputElement).value).toBe('');
    expect((screen.getByRole('button', { name: 'Add Sample customers to the forecast' }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText('Already added as a row.')).toBeTruthy();
    expect(screen.queryByText('In the books, not placed yet')).toBeNull();
    expect(screen.getByText('Placed in draft')).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Sample customers, amount'), { target: { value: '3000' } });
    expect(screen.getByText(/4,000.* remaining/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Sample customers, what it is'), { target: { value: 'Renamed' } });
    expect((screen.getByRole('button', { name: 'Add Sample customers to the forecast' }) as HTMLButtonElement).disabled).toBe(true);
    expect(writes()).toHaveLength(0);
  });
  it('prefills just the outstanding book amount and warns on excess', async () => {
    const inputs = linkedInputs('3000');
    await open('forecast', /Chidi’s read of money in and out/, { inputs, in_books: [{ ...owed, remaining: '4000', excess: false }] });
    fireEvent.click(screen.getByRole('button', { name: 'Add Sample customers to the forecast' }));
    const amount = screen.getByLabelText('Sample customers, amount') as HTMLInputElement;
    expect(amount.value.replaceAll(',', '')).toBe('4000');
    fireEvent.change(amount, { target: { value: '7000' } });
    expect(screen.getByText(/exceeds the book balance/)).toBeTruthy();
  });

  it.each([{}, { return: 'Finance', reject: null, approve: [null] }])('limits group calculation actions for malformed decisions %j', async decisions => {
    const forecast = { ...tokens, scenario_id: 1, run_id: 2, version_id: null, stage: 'review', review_roles: ['Finance'], audience: 'group',
      result: { periods: [] }, jobs: [], disclosure: null };
    const base = fetchStub.getMockImplementation()!;
    fetchStub.mockImplementation(async (request: Request) => new URL(request.url).pathname === `/api/v1/work/${ID}/forecast` ? json(200, forecast) : base(request));
    await open('forecast', /Reason, needed for every decision/, { decisions, stage: 'review', audience: 'group', can_review: true }, 'review');
    expect(screen.queryByRole('button', { name: 'Reject the forecast' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Approve the forecast' })).toBeNull();
  });

  it('omits reconciled amounts from outstanding balances and avoids None placed', async () => {
    const inputs = { ...(LINES.forecast.read.inputs as Record<string, unknown>), items: [] };
    await open('forecast', /Chidi’s read of money in and out/, { inputs, in_books: [{ ...owed, added: true }] });
    expect(screen.queryByText('None placed')).toBeNull();
    expect(screen.queryByText('In the books, not placed yet')).toBeNull();
  });
  it('does not present a stale approval or offer release', async () => {
    const review = { verdict: 'approve', role: 'Finance', by: 'Ada', at: '2026-12-08T09:45:00Z', note: '' };
    const release = { configured: true, roles: ['Finance'], approvers: ['Ada'], done: null, for_this_forecast: false, can_release: true, hold: null };
    await open('forecast', /Internal and group versions/, { stage: 'review', approval_current: false, release, review }, 'versions');
    expect(screen.queryByText('APPROVED')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Approve the internal release' })).toBeNull();
  });
  it('calls the approval provisional and lists what is not in', async () => {
    const not_in = [{ key: 'opening', what: 'Opening balance of a bank account', instead: 'Opening and closing cash are not in.', who: 'Finance Lead' }];
    await open('forecast', /What you are reviewing/, { stage: 'review', provisional: true, not_in }, 'review');
    expect(screen.getByText('PROVISIONAL')).toBeTruthy();
    expect(screen.getByText('Opening balance of a bank account')).toBeTruthy();
  });
});

describe('FL8 Cash forecast, a forecast Chidi drafted', () => {
  const inputs = () => LINES.forecast.read.inputs as Record<string, unknown>;
  const drafted = {
    basis: 'From 1 December 2026, using the balances at 30 November.',
    inputs: { ...inputs(), as_of: '2026-12-01', months: ['2026-12', '2027-01', '2027-02'], items: [], outflows: 'unknown', money_out_known: null },
  };
  it('says when it starts and that no planned payments are recorded, never ₦0', async () => {
    await open('forecast', /Chidi’s read of money in and out/, drafted);
    expect(screen.getAllByText(/From 1 December 2026, using the balances at 30 November/).length).toBeGreaterThan(0);
    expect(screen.getAllByText('Chidi has no record of planned payments yet').length).toBeGreaterThan(0);
    expect(screen.queryByText('₦0')).toBeNull();
  });
  it('adds a money-out row with an amount not known yet, holds until it is complete, and removes it', async () => {
    await open('forecast', /Chidi’s read of money in and out/, drafted);
    const save = () => screen.getByRole('button', { name: 'Save the inputs' }) as HTMLButtonElement;
    fireEvent.click(screen.getByRole('button', { name: 'Add a money in or money out row' }));
    expect(save().disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('added row 1, what it is'), { target: { value: 'Sample office rent' } });
    fireEvent.click(screen.getByLabelText('Not known yet'));
    const date = screen.getByLabelText('Sample office rent, expected date');
    fireEvent.change(date, { target: { value: '10 Dec 2026' } });
    fireEvent.blur(date);
    expect(screen.getAllByText('Give a reason for Sample office rent.').length).toBeGreaterThan(0);
    fireEvent.change(screen.getByLabelText('Sample office rent, why'), { target: { value: 'Due under the lease' } });
    fireEvent.click(save());
    await waitFor(() => expect(writes().length).toBe(1));
    expect(await body()).toMatchObject({ station: 'inputs', payload: { changes: [], added: [{ direction: 'out', what: 'Sample office rent', amount: null, expected_on: '2026-12-10', why: 'Due under the lease' }] } });
  });
  it.each([[0, 50], [99, 1], [100, 0]])('limits new rows with %i source rows', (base, limit) => {
    const onChange = vi.fn();
    const row = { id: 'row', key: null, direction: 'in' as const, what: 'Sales', unknown: false, amount: '1', expected_on: '2026-12-10', why: 'Confirmed' };
    const rows = Array.from({ length: limit }, (_, n) => ({ ...row, id: String(n) }));
    expect(additionLimit(base)).toBe(limit);
    expect(addedHeld([...rows, row], ['2026-12'], limit)).toMatch(/100 rows/);
    render(<AddedRows rows={rows} months={['2026-12']} currency="NGN" limit={limit} readOnly={false} onChange={onChange} />);
    const button = screen.getByRole('button', { name: 'Add a money in or money out row' });
    fireEvent.click(button);
    expect(onChange).not.toHaveBeenCalled();
  });

  it('uses the scenario currency for new rows and the live totals', async () => {
    await open('forecast', /Chidi’s read of money in and out/, { inputs: { ...drafted.inputs, currency: 'USD' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add a money in or money out row' }));
    fireEvent.change(screen.getByLabelText('added row 1, amount'), { target: { value: '125' } });
    expect(screen.getByText('USD')).toBeTruthy();
    expect(screen.getAllByText('USD 125').length).toBeGreaterThan(0);
    expect(screen.queryByText(/₦/)).toBeNull();
  });

  it.each(['inputs', 'opening', 'review'])('says on the %s station that the books changed, with the way to a fresh draft', async (at) => {
    await open('forecast', /The balances in the books changed after this draft was made/, { stage: 'review', hold: 'The balances in the books changed. Prepare the forecast from the corrected reading.' }, at);
    expect(screen.getAllByText('The balances in the books changed after this draft was made')).toHaveLength(1);
    expect(screen.getByRole('link', { name: 'Open the monthly page' }).getAttribute('href')).toMatch(/^\/finance\/reports\?period=\d{4}-\d{2}$/);
  });

  it('points at the month whose closing balances the forecast starts from', () => {
    const at = (as_of: string, hold: string | null = 'The balances in the books changed. Prepare the forecast from the corrected reading.') =>
      redraftPage({ hold, inputs: { as_of } } as ForecastRead);
    expect(at('2026-12-01')).toBe('/finance/reports?period=2026-11');
    expect(at('2027-01-01')).toBe('/finance/reports?period=2026-12');
    expect(at('2026-12-01', 'PSL to confirm.')).toBeNull();
    expect(at('2026-12-01', null)).toBeNull();
  });

  it('retains an amount and its reason when an unrelated case revision refreshes the page', async () => {
    await open('forecast', /Chidi’s read of money in and out/);
    fireEvent.change(screen.getByLabelText('RENT-JAN, amount'), { target: { value: '150' } });
    fireEvent.change(screen.getByLabelText('RENT-JAN, your reason'), { target: { value: 'New rent' } });
    current.read = { ...current.read, case_revision: 41 };
    fetchStub.mockResolvedValueOnce(json(409, { code: 'stale_version', message: 'Changed' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save the inputs' }));
    await waitFor(() => expect(fetchStub.mock.calls.filter(([r]) => r.url.endsWith('/forecast-stations')).length).toBeGreaterThan(1));
    await screen.findByDisplayValue('New rent');
    fireEvent.click(screen.getByRole('button', { name: 'Save the inputs' }));
    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(await body(1)).toMatchObject({ case_revision: 41, payload: { changes: [{ amount: '150', why: 'New rent' }] } });
  });

  it('keeps what was typed when someone else changed the same amount, says so, and sends it with the current revision', async () => {
    await open('forecast', /Chidi’s read of money in and out/);
    fireEvent.change(screen.getByLabelText('RENT-JAN, amount'), { target: { value: '150' } });
    fireEvent.change(screen.getByLabelText('RENT-JAN, your reason'), { target: { value: 'My rent' } });
    const items = inputs().items as { key: string; amount: string }[];
    current.read = { ...current.read, case_revision: 41, expected_revision: 6,
      inputs: { ...inputs(), items: items.map((i) => i.key === 'RENT-JAN' ? { ...i, amount: '275' } : i) } };
    fetchStub.mockResolvedValueOnce(json(409, { code: 'stale_version', message: 'Changed' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save the inputs' }));
    expect(await screen.findByText(/Someone else changed this to ₦275 while you were typing\. Yours is kept\./)).toBeTruthy();
    expect((screen.getByLabelText('RENT-JAN, amount') as HTMLInputElement).value).toBe('150');
    fireEvent.click(screen.getByRole('button', { name: 'Save the inputs' }));
    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(await body(1)).toMatchObject({ case_revision: 41, expected_revision: 6, payload: { changes: [{ key: 'RENT-JAN', amount: '150', why: 'My rent' }] } });
  });

  it.each(['scenario_id', 'version_id'] as const)('keeps the typed amount and reason when someone else’s save brings a new %s', async (field) => {
    const forecast = { ...tokens, scenario_id: 1, version_id: 2, review_roles: [], audience: 'internal', result: null, disclosure: null, jobs: [] };
    const base = fetchStub.getMockImplementation()!;
    fetchStub.mockImplementation(async (request: Request) => (new URL(request.url).pathname === `/api/v1/work/${ID}/forecast` ? json(200, forecast) : base(request)));
    await open('forecast', /Chidi’s read of money in and out/);
    fireEvent.change(screen.getByLabelText('RENT-JAN, amount'), { target: { value: '150' } });
    fireEvent.change(screen.getByLabelText('RENT-JAN, your reason'), { target: { value: 'Still mine' } });
    forecast[field] = 3;
    fetchStub.mockResolvedValueOnce(json(409, { code: 'stale_version', message: 'Changed' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save the inputs' }));
    expect((await screen.findByRole('alert')).textContent).toContain('This changed while you were working. Showing the latest version. Changed');
    expect((screen.getByLabelText('RENT-JAN, amount') as HTMLInputElement).value).toBe('150');
    expect(screen.getByDisplayValue('Still mine')).toBeTruthy();
  });

  it('keeps a removal of one’s own and another person’s new row when both are saved', async () => {
    const saved = { key: 'added-1', label: 'First row', added: true, kind: 'outflow', amount: '5', expected_on: '2026-12-09', why: 'Rent' };
    await open('forecast', /Chidi’s read of money in and out/, { inputs: { ...drafted.inputs, items: [saved] } });
    fireEvent.click(screen.getByRole('button', { name: 'Remove First row' }));
    current.read = { ...current.read, expected_revision: 6, inputs: { ...drafted.inputs, items: [saved, { ...saved, key: 'added-2', label: 'Their row' }] } };
    fetchStub.mockResolvedValueOnce(json(409, { code: 'stale_version', message: 'Changed' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save the inputs' }));
    await screen.findByLabelText('Their row, what it is');
    expect(screen.queryByLabelText('First row, what it is')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Save the inputs' }));
    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(((await body(1)).payload as { added: { key: string }[] }).added.map((r) => r.key)).toEqual(['added-2']);
  });

  const held = () => {
    const base = fetchStub.getMockImplementation()!;
    let answer!: (response: Response) => void;
    const promise = new Promise<Response>((resolve) => { answer = resolve; });
    fetchStub.mockImplementation(async (request: Request) => (request.method === 'POST' ? promise : base(request)));
    return (response: Response) => act(async () => answer(response));
  };
  const addRow = (what: string) => {
    fireEvent.click(screen.getByRole('button', { name: 'Add a money in or money out row' }));
    fireEvent.change(screen.getByLabelText('added row 1, what it is'), { target: { value: what } });
    fireEvent.change(screen.getByLabelText(`${what.trim()}, amount`), { target: { value: '750' } });
    const date = screen.getByLabelText(`${what.trim()}, expected date`);
    fireEvent.change(date, { target: { value: '10 Dec 2026' } });
    fireEvent.blur(date);
    fireEvent.change(screen.getByLabelText(`${what.trim()}, why`), { target: { value: 'Lease' } });
  };

  it('holds the boxes and the rows still while a save is on its way', async () => {
    await open('forecast', /Chidi’s read of money in and out/, drafted);
    addRow('Sample rent');
    const answer = held();
    fireEvent.click(screen.getByRole('button', { name: 'Save the inputs' }));
    expect((screen.getByLabelText('Sample rent, why') as HTMLInputElement).readOnly).toBe(true);
    expect((screen.getByLabelText('Sample rent, amount') as HTMLInputElement).readOnly).toBe(true);
    expect(screen.queryByRole('button', { name: 'Add a money in or money out row' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Remove Sample rent' })).toBeNull();
    await answer(json(200, {}));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Add a money in or money out row' })).toBeTruthy());
  });

  it('lets a save that may not have happened be pressed again once the page is read at the same revision', async () => {
    await open('forecast', /Chidi’s read of money in and out/);
    fetchStub.mockRejectedValueOnce(new TypeError('offline'));
    const save = () => screen.getByRole('button', { name: 'Save the inputs' }) as HTMLButtonElement;
    fireEvent.click(save());
    expect((await screen.findByRole('alert')).textContent).toContain('We couldn’t confirm that this happened.');
    await waitFor(() => expect(save().disabled).toBe(false));
    fireEvent.click(save());
    await waitFor(() => expect(writes()).toHaveLength(2));
  });

  const lostSave = async (answer: () => Promise<Response>) => {
    await open('forecast', /Chidi’s read of money in and out/);
    fireEvent.change(screen.getByLabelText('RENT-JAN, amount'), { target: { value: '150' } });
    fireEvent.change(screen.getByLabelText('RENT-JAN, your reason'), { target: { value: 'Still mine' } });
    const online = fetchStub.getMockImplementation()!;
    fetchStub.mockImplementation(async (request: Request) => {
      if (request.method === 'POST') return answer();
      throw new TypeError('offline');
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save the inputs' }));
    const again = await screen.findByRole('button', { name: 'Read the page again' });
    expect((screen.getByRole('button', { name: 'Save the inputs' }) as HTMLButtonElement).disabled).toBe(true);
    // still offline: nothing is lost and the way back stays
    fireEvent.click(again);
    await waitFor(() => expect((screen.getByRole('button', { name: 'Read the page again' }) as HTMLButtonElement).disabled).toBe(false));
    fetchStub.mockImplementation(online);
  };

  it('keeps the typing and can read the page again when both the save and the read failed', async () => {
    await lostSave(async () => { throw new TypeError('offline'); });
    expect(screen.getByRole('alert').textContent).toContain('We couldn’t confirm that this happened. What you typed is still here.');
    fireEvent.click(screen.getByRole('button', { name: 'Read the page again' }));
    await waitFor(() => expect((screen.getByRole('button', { name: 'Save the inputs' }) as HTMLButtonElement).disabled).toBe(false));
    expect(screen.queryByRole('button', { name: 'Read the page again' })).toBeNull();
    expect(screen.getByDisplayValue('Still mine')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Save the inputs' }));
    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(await body(1)).toMatchObject({ payload: { changes: [{ key: 'RENT-JAN', amount: '150', why: 'Still mine' }] } });
  });

  it('can read the page again when a save was accepted and could not be read back', async () => {
    await lostSave(async () => json(200, {}));
    expect(screen.getByRole('alert').textContent).toContain('This was accepted, but the page couldn’t be read again.');
    current.read = { ...current.read, expected_revision: 6 };
    fireEvent.click(screen.getByRole('button', { name: 'Read the page again' }));
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
    await waitFor(() => expect((screen.getByRole('button', { name: 'Save the inputs' }) as HTMLButtonElement).disabled).toBe(false));
  });

  const landed = (base: { amount: string | null; expected_on: string | null; why: string | null }, now: typeof base, typed: { amount?: string; expected_on?: string; why?: string }) =>
    laidOver({ base: { label: 'Rent', ...base }, ...typed }, now).theirs;
  const before = { amount: '300', expected_on: '2026-12-09', why: null };
  it.each([
    ['her own amount and reason, saved', { ...before, amount: '150.00', why: 'New rent' }, { amount: '150', why: 'New rent ' }, { amount: null, date: null, why: false }],
    ['her own date, saved', { ...before, expected_on: '2026-12-12', why: 'Later' }, { expected_on: '2026-12-12', why: 'Later' }, { amount: null, date: null, why: false }],
    ['another amount under hers', { ...before, amount: '275', why: 'Theirs' }, { amount: '150', why: 'Mine' }, { amount: 'mine', date: null, why: true }],
    ['another date under her amount and reason', { ...before, expected_on: '2026-12-12', why: 'Theirs' }, { amount: '150', why: 'Mine' }, { amount: null, date: 'reason', why: true }],
  ] as const)('tells her own save from a colleague’s: %s', (_, now, typed, theirs) => {
    expect(landed(before, now, typed)).toEqual(theirs);
  });

  it('does not call her own saved balance someone else’s when the answer was lost', async () => {
    const opening = (patch: Record<string, unknown>) => ({ ...inputs(), openings: [{ account: 'GTBank operating', label: 'GTBank operating', amount: '18000000.00', observed_on: '2026-12-07', changed: false, was_amount: null, why: null, ...patch }] });
    await open('forecast', /Chidi’s opening cash/, { inputs: opening({}), inputs_saved: { by: 'Ada', at: '2026-12-09T09:00:00Z', note: '' } }, 'opening');
    fireEvent.change(screen.getByLabelText('GTBank operating, balance'), { target: { value: '150' } });
    fireEvent.change(screen.getByLabelText('GTBank operating, your reason'), { target: { value: 'Statement' } });
    current.read = { ...current.read, expected_revision: 6, inputs: opening({ amount: '150.00', changed: true, was_amount: '18000000.00', why: 'Statement' }) };
    fetchStub.mockRejectedValueOnce(new TypeError('offline'));
    fireEvent.click(screen.getByRole('button', { name: 'Save the opening cash' }));
    expect((await screen.findByRole('alert')).textContent).toContain('We couldn’t confirm that this happened.');
    await waitFor(() => expect((screen.getByRole('button', { name: 'Save the opening cash' }) as HTMLButtonElement).disabled).toBe(false));
    expect(screen.queryByText(/Someone else changed/)).toBeNull();
  });

  const colleague = (patch: Record<string, unknown>) => {
    const items = inputs().items as { key: string }[];
    current.read = { ...current.read, expected_revision: 6, inputs: { ...inputs(), items: items.map((i) => (i.key === 'RENT-JAN' ? { ...i, ...patch } : i)) } };
    fetchStub.mockResolvedValueOnce(json(409, { code: 'stale_version', message: 'Changed' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save the inputs' }));
  };
  const changedRent = (amount: string, why: string) => ({ amount, why, changed: ['amount'], was_amount: '30500000.00' });

  it('says so when someone else changes the amount a typed reason explains', async () => {
    const items = (inputs().items as { key: string }[]).map((i) => (i.key === 'RENT-JAN' ? { ...i, ...changedRent('150', 'Old reason') } : i));
    await open('forecast', /Chidi’s read of money in and out/, { inputs: { ...inputs(), items } });
    fireEvent.change(screen.getByLabelText('RENT-JAN, your reason'), { target: { value: 'Why it is 150' } });
    colleague(changedRent('275', 'Why it is 275'));
    expect(await screen.findByText(/Someone else changed this to ₦275 while you were typing\. Your reason is kept\./)).toBeTruthy();
    expect(screen.getByDisplayValue('Why it is 150')).toBeTruthy();
  });

  it('says so when someone else changes only the reason being rewritten', async () => {
    const items = (inputs().items as { key: string }[]).map((i) => (i.key === 'RENT-JAN' ? { ...i, ...changedRent('150', 'Old reason') } : i));
    await open('forecast', /Chidi’s read of money in and out/, { inputs: { ...inputs(), items } });
    fireEvent.change(screen.getByLabelText('RENT-JAN, your reason'), { target: { value: 'My words' } });
    colleague(changedRent('150', 'Their words'));
    expect(await screen.findByText(/Someone else changed the reason to “Their words” while you were typing\. Yours is kept\./)).toBeTruthy();
    expect(screen.getByDisplayValue('My words')).toBeTruthy();
  });

  it('says so for a balance someone else changed under a typed reason', async () => {
    const opening = (amount: string, why: string) => ({ ...inputs(), openings: [{ account: 'GTBank operating', label: 'GTBank operating', amount, observed_on: '2026-12-07', changed: true, was_amount: '18000000.00', why }] });
    await open('forecast', /Chidi’s opening cash/, { inputs: opening('150', 'Old reason'), inputs_saved: { by: 'Ada', at: '2026-12-09T09:00:00Z', note: '' } }, 'opening');
    fireEvent.change(screen.getByLabelText('GTBank operating, your reason'), { target: { value: 'Why it is 150' } });
    current.read = { ...current.read, expected_revision: 6, inputs: opening('275', 'Why it is 275') };
    fetchStub.mockResolvedValueOnce(json(409, { code: 'stale_version', message: 'Changed' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save the opening cash' }));
    expect(await screen.findByText(/Someone else changed this to ₦275 while you were typing\. Your reason is kept\./)).toBeTruthy();
  });

  it('a row that was sent, saved and typed over stays one row, whatever spaces its name ended in', () => {
    const typed = { id: 'new-1', key: null, direction: 'out' as const, what: 'Sample rent ', amount: '750', unknown: false, expected_on: '2026-12-10', why: 'Lease' };
    const saved = { ...typed, id: 'added-1', key: 'added-1', what: 'Sample rent' };
    expect(rebaseAdded({ base: [], rows: [typed], notes: {} }, [saved]).rows).toEqual([saved]);
    const after = rebaseAdded({ base: [], rows: [{ ...typed, why: 'New lease' }], notes: {}, sent: [typed] }, [saved]);
    expect(after.rows.map((r) => [r.key, r.why])).toEqual([['added-1', 'New lease']]);
    expect(after.notes).toEqual({});
  });

  it('names the method’s limit in the box for an amount with more than eight decimals', async () => {
    await open('forecast', /Chidi’s read of money in and out/, { decimals: 2 });
    fireEvent.change(screen.getByLabelText('RENT-JAN, amount'), { target: { value: '100.123456789' } });
    expect(screen.getByText('Use at most 2 decimals.')).toBeTruthy();
    expect(screen.queryByText(/8 decimal/)).toBeNull();
  });

  it('judges a typed roll date against the weeks as they stand now', async () => {
    const roll = { done: null, start: null, weeks: null, can_roll: true, new_version: null, carried: 0 };
    const unsettled = [{ key: 'INV-0043', label: 'INV-0043', added: false, kind: 'receivable', residual: '4100000', expected_on: '2026-12-20', owner: 'Kora Logistics', rolled: 0, carry: null }];
    await open('forecast', /The roll to the next period/, { stage: 'complete', roll, unsettled, weeks: [{ week: 1, from: '2026-12-07', to: '2026-12-13', inflow: '0', outflow: '0', closing: '1' }] }, 'roll');
    fireEvent.click(screen.getByLabelText(/Carry forward/));
    fireEvent.change(screen.getByLabelText('New horizon, weeks'), { target: { value: '1' } });
    const date = screen.getByLabelText('INV-0043, new date') as HTMLInputElement;
    fireEvent.change(date, { target: { value: '29 Jan 2027' } });
    fireEvent.blur(date);
    fireEvent.change(screen.getByLabelText('INV-0043, your reason'), { target: { value: 'January run' } });
    expect(screen.getAllByText(/Choose a date from 14 December 2026 to 20 December 2026/).length).toBeGreaterThan(0);
    fireEvent.change(screen.getByLabelText('New horizon, weeks'), { target: { value: '13' } });
    expect(screen.queryByText(/Choose a date from/)).toBeNull();
    expect(date.value).toBe('29 Jan 2027');
    expect((screen.getByRole('button', { name: 'Roll the items' }) as HTMLButtonElement).disabled).toBe(false);
  });

  it('takes a row back out before saving', async () => {
    await open('forecast', /Chidi’s read of money in and out/, drafted);
    fireEvent.click(screen.getByRole('button', { name: 'Add a money in or money out row' }));
    fireEvent.click(screen.getByRole('button', { name: 'Remove added row 1' }));
    expect(screen.queryByLabelText('added row 1, what it is')).toBeNull();
    expect((screen.getByRole('button', { name: 'Save the inputs' }) as HTMLButtonElement).disabled).toBe(false);
  });
});

describe('FL8 Cash forecast, months nothing is recorded for', () => {
  const ask = 'No money out recorded for February 2027. Add a payment, or add ₦0 if you expect none.';
  const months = [['2026-12', '900', '100'], ['2027-01', null, null], ['2027-02', null, null]].map(([month, closing, outflow]) => ({ month, opening: null, inflow: null, outflow, closing }));
  it('shows Unknown in the month table with what Finance has to say, never ₦0', async () => {
    current = { ...LINES.forecast, current: 'review', read: { ...LINES.forecast.read, stage: 'review', inputs_saved: { by: 'A', at: '2026-12-01T09:00:00Z', note: '' }, opening_saved: { by: 'A', at: '2026-12-01T09:00:00Z', note: '' }, asks: [ask] } };
    const forecast = { ...tokens, work_id: ID, review_roles: [], audience: 'internal', result: { periods: months }, actuals: [], jobs: [], disclosure: null };
    const base = fetchStub.getMockImplementation()!;
    fetchStub.mockImplementation(async (request: Request) => (new URL(request.url).pathname === `/api/v1/work/${ID}/forecast` ? json(200, forecast) : base(request)));
    render(
      <ToastProvider>
        <LiveWorkItemView id={String(ID)} tab="overview" />
      </ToastProvider>,
    );
    expect((await screen.findAllByText(ask)).length).toBeGreaterThan(0);
    const table = screen.getByRole('table', { name: 'The months' });
    const january = within(table).getByRole('row', { name: /Jan 2027/ });
    expect(within(january).getAllByText('Unknown').length).toBe(4);
    expect(within(table).queryByText('₦0')).toBeNull();
  });
});

describe('the work page stays put while it is read again (29 Dec 2026)', () => {
  type Override = (path: string) => Response | Promise<Response> | null;
  let override: Override;
  let patched: Record<string, unknown>;
  beforeEach(() => {
    override = () => null;
    patched = {};
    const base = fetchStub.getMockImplementation()!;
    fetchStub.mockImplementation(async (request: Request) => {
      const path = new URL(request.url).pathname;
      const own = override(path);
      if (own) return own;
      if (path === `/api/v1/work/${ID}`) return json(200, { ...item(), ...patched });
      return base(request);
    });
    current = { ...LINES.forecast };
  });
  afterEach(() => vi.useRealTimers());

  const gets = (tail: string) => fetchStub.mock.calls.filter(([r]) => new URL(r.url).pathname === `/api/v1/work/${ID}${tail}`).length;
  const draw = () => render(<ToastProvider><LiveWorkItemView id={String(ID)} tab="overview" /></ToastProvider>);
  const held = () => {
    let answer!: (response: Response) => void;
    const promise = new Promise<Response>((resolve) => { answer = resolve; });
    return { promise, answer: async (response: Response) => act(async () => answer(response)) };
  };
  const watched = { current_activity: { label: 'Chidi is calculating', watching: true } };
  const poll = async () => act(async () => void (await vi.advanceTimersByTimeAsync(POLL_MS + 50)));

  it.each(['ppe', 'schedules', 'forecast'] as const)('reads each %s panel once when tracking answers after the item', async (which) => {
    current = { ...LINES[which] };
    const late = held();
    override = (path) => (path.endsWith('/tracking') ? late.promise.then((r) => r.clone()) : null);
    draw();
    await waitFor(() => expect(gets(`/${current.panel}`)).toBe(1));
    await late.answer(json(200, tracking()));
    await screen.findAllByLabelText('Receipt');
    await screen.findByRole('list', { name: new RegExp(current.label) });
    expect(gets(`/${current.panel}`)).toBe(1);
  });

  it('keeps the panel it has when the first tracking read fails', async () => {
    const late = held();
    override = (path) => (path.endsWith('/tracking') ? late.promise.then((r) => r.clone()) : null);
    draw();
    const amount = await screen.findByLabelText('RENT-JAN, amount', {}, { timeout: 8000 });
    fireEvent.change(amount, { target: { value: '150' } });
    await late.answer(json(503, { code: 'read_limited', message: 'x' }));
    expect(await screen.findByText(/couldn.t load where this work is held/i)).toBeTruthy();
    expect((screen.getByLabelText('RENT-JAN, amount') as HTMLInputElement).value).toBe('150');
    expect(gets('/forecast-stations')).toBe(1);
  }, 15_000);

  it('before the reads answer, names the line and draws a neutral row of stations, not the item’s title', async () => {
    override = (path) => (path.endsWith('/tracking') || path.endsWith('/forecast-stations') ? new Promise<Response>(() => undefined) : null);
    const view = draw();
    await waitFor(() => expect(gets('/forecast-stations')).toBe(1));
    expect(view.container.querySelector('h1')?.textContent).toBe('Cash forecast');
    expect(view.container.querySelector('.cmp-pagegate__body .cmp-pageskel__stations')).not.toBeNull();
    expect(screen.queryByText('CHIDI IS WORKING')).toBeNull();
  });

  it.each(['ppe', 'schedules', 'forecast'] as const)('keeps the %s item’s own title and turn tag on History, which never reads the panel', async (which) => {
    current = { ...LINES[which] };
    const view = render(<ToastProvider><LiveWorkItemView id={String(ID)} tab="history" /></ToastProvider>);
    expect(await screen.findByText('YOUR TURN')).toBeTruthy();
    expect(view.container.querySelector('h1')?.textContent).toBe(item().title);
    expect(gets(`/${current.panel}`)).toBe(0);
  });

  it('keeps typed rows, the stations and the title when a new revision arrives and tracking fails', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    patched = watched;
    draw();
    fireEvent.change(await screen.findByLabelText('RENT-JAN, amount'), { target: { value: '150' } });
    override = (path) => (path.endsWith('/tracking') ? json(503, { code: 'read_limited', message: 'x' }) : null);
    patched = { ...watched, revision: 6 };
    current.read = { ...current.read, expected_revision: 6 };
    await poll();
    expect(await screen.findByText(/couldn.t load where this work is held/i)).toBeTruthy();
    expect((screen.getByLabelText('RENT-JAN, amount') as HTMLInputElement).value).toBe('150');
    expect(screen.getByRole('list', { name: /Cash forecast stations in order/ })).toBeTruthy();
    expect(screen.queryByText('Your turn')).toBeNull();
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Cash forecast');
  });

  it('keeps saying why the work is stuck when a new revision arrives and tracking fails', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    patched = { ...watched, blocker: 'The bank file is missing.' };
    draw();
    await screen.findByLabelText('RENT-JAN, amount');
    override = (path) => (path.endsWith('/tracking') ? json(503, { code: 'read_limited', message: 'x' }) : null);
    patched = { ...patched, revision: 6 };
    current.read = { ...current.read, expected_revision: 6 };
    await poll();
    expect(await screen.findByText(/couldn.t load where this work is held/i)).toBeTruthy();
    expect(screen.getByText(/The bank file is missing\./)).toBeTruthy();
  });

  it('lets a slow panel read finish across polls, then reads once more; a new revision reads at once', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    patched = watched;
    const slow = held();
    let first = true;
    override = (path) => {
      if (!path.endsWith('/forecast-stations') || !first) return null;
      first = false;
      return slow.promise;
    };
    draw();
    await waitFor(() => expect(gets('/forecast-stations')).toBe(1));
    await poll();
    await poll();
    await poll();
    expect(gets('')).toBeGreaterThanOrEqual(4);
    expect(gets('/forecast-stations')).toBe(1);
    await slow.answer(json(200, current.read));
    expect(await screen.findByLabelText('RENT-JAN, amount')).toBeTruthy();
    await waitFor(() => expect(gets('/forecast-stations')).toBe(2));
    override = (path) => (path.endsWith('/forecast-stations') ? new Promise<Response>(() => undefined) : null);
    await poll();
    const before = gets('/forecast-stations');
    patched = { ...watched, revision: 6 };
    await poll();
    expect(gets('/forecast-stations')).toBe(before + 1);
  });

  it('leaves Save ready while the same revision is read again, and holds it for a new one', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    patched = watched;
    draw();
    const save = () => screen.getByRole('button', { name: 'Save the inputs' }) as HTMLButtonElement;
    await screen.findByRole('button', { name: 'Save the inputs' });
    await waitFor(() => expect(save().disabled).toBe(false));
    override = (path) => (path.endsWith('/forecast-stations') ? new Promise<Response>(() => undefined) : null);
    await poll();
    expect(save().disabled).toBe(false);
    patched = { ...watched, revision: 6 };
    await poll();
    expect(save().disabled).toBe(true);
  });

  it('does not restart a slow tracking read on each poll', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    patched = watched;
    const slow = held();
    let first = true;
    override = (path) => {
      if (!path.endsWith('/tracking') || !first) return null;
      first = false;
      return slow.promise;
    };
    draw();
    await waitFor(() => expect(gets('/tracking')).toBe(1));
    await poll();
    await poll();
    expect(gets('/tracking')).toBe(1);
    await slow.answer(json(200, tracking()));
    expect(await screen.findByRole('list', { name: /Cash forecast stations in order/ })).toBeTruthy();
    await waitFor(() => expect(gets('/tracking')).toBe(2));
  });
});

describe('Cash forecast, an approval that stays and a redraft (Dec 2026)', () => {
  const review = { verdict: 'approve', role: 'Finance', by: 'Adaeze Nwosu', at: '2026-12-08T09:45:00Z', note: '' };
  const why = 'It can’t be sent yet: a Setup rule changed since it was approved. Approve it again first.';
  const release = { configured: true, roles: ['Finance'], approvers: ['Ada Okafor'], done: null, for_this_forecast: false, can_release: false, hold: null };

  it('says why an approved forecast cannot be released yet', async () => {
    await open('forecast', /Internal and group versions/, { stage: 'publication', approval_current: true, approve_again: why, release, review }, 'versions');
    expect(screen.getAllByText(why).length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: 'Approve the internal release' })).toBeNull();
  });

  it('offers every line typed before a redraft, though they share a name', async () => {
    const rent = (key: string, expected_on: string) => ({ key, label: 'Sample rent', added: true, direction: 'out', book_key: null, amount: '250', expected_on, why: 'Under the sample lease', usable: true });
    await open('forecast', /Chidi’s read of money in and out/, { earlier: { openings: [], rows: [rent('added-1', '2026-12-10'), rent('added-2', '2027-01-10'), rent('added-3', '2027-02-10')] } });
    fireEvent.click(screen.getAllByRole('button', { name: 'Use Sample rent again' })[0]);
    expect(screen.getAllByRole('button', { name: 'Use Sample rent again' })).toHaveLength(2);
  });

  it('says why a sent forecast can no longer be rolled forward', async () => {
    const hold = 'This forecast was sent, but a Setup rule changed since. Start next month’s forecast from the monthly page.';
    const roll = { done: null, start: null, weeks: null, can_roll: false, new_version: null, carried: 0, hold };
    await open('forecast', /Roll to the next period|The roll to the next period/, { stage: 'complete', approval_current: true, roll, review }, 'roll');
    expect(screen.getAllByText(hold).length).toBeGreaterThan(0);
    expect(screen.queryByText('You can’t roll this forecast.')).toBeNull();
  });

  it('shows the last day to approve while it waits', async () => {
    await open('forecast', /What you are reviewing/, { stage: 'review', approve_by: '2027-01-31' }, 'review');
    expect(screen.getByText('31 January 2027')).toBeTruthy();
  });

  it('names each figure of a month, so that a phone can stack the month as a card', async () => {
    const serve = fetchStub.getMockImplementation()!;
    const result = { currency: 'NGN', periods: [{ month: '2026-12', opening: '100', inflow: '20', outflow: '30', closing: '90' }] };
    fetchStub.mockImplementation(async req => req.url.endsWith('/forecast')
      ? json(200, { ...tokens, review_roles: [], jobs: [], disclosure: null, result }) : serve(req));
    await open('forecast', /What you are reviewing/, { stage: 'review' }, 'review');
    const table = await screen.findByRole('table', { name: 'The months' });
    await waitFor(() => expect(table.querySelectorAll('td').length).toBe(4));
    expect(table.classList.contains('fls-table--stack')).toBe(true);
    expect([...table.querySelectorAll('td')].map((c) => c.getAttribute('data-label'))).toEqual(['Opening', 'In', 'Out', 'Closing']);
  });

  it('puts a row and an amount typed before a redraft into the draft only when Use again is pressed', async () => {
    const earlier = { openings: [], rows: [
      { key: 'added-1', label: 'Sample rent', added: true, direction: 'out', book_key: null, amount: '250', expected_on: '2026-12-10', why: 'Under the sample lease', usable: true },
      { key: 'RENT-JAN', label: 'RENT-JAN', added: false, direction: null, book_key: null, amount: '31500000', expected_on: null, why: 'The landlord raised it.', usable: true },
    ] };
    await open('forecast', /Chidi’s read of money in and out/, { earlier });
    expect(screen.queryByLabelText('Sample rent, amount')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Use Sample rent again' }));
    fireEvent.click(screen.getByRole('button', { name: 'Use RENT-JAN again' }));
    expect(screen.queryByRole('button', { name: 'Use Sample rent again' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Use RENT-JAN again' })).toBeNull();
    expect(writes()).toHaveLength(0);
    fireEvent.click(screen.getByRole('button', { name: 'Save the inputs' }));
    await waitFor(() => expect(writes().length).toBe(1));
    expect(await body()).toMatchObject({ payload: {
      changes: [{ key: 'RENT-JAN', amount: '31500000', why: 'The landlord raised it.' }],
      added: [{ direction: 'out', what: 'Sample rent', amount: '250', expected_on: '2026-12-10', why: 'Under the sample lease' }],
    } });
  });
});

describe('FL8 Cash forecast, typed work is never lost (1 Jan 2027)', () => {
  const saved = { by: 'Bisi Ade', at: '2026-12-09T09:00:00Z', note: '' };
  // the station on screen follows the station bar; the other stations' drafts stay in the page while one is shown
  const station = async (name: 'Money in and out' | 'Opening cash') => {
    fireEvent.click(screen.getByRole('button', { name: new RegExp(name) }));
    await screen.findByRole('button', { name: name === 'Opening cash' ? 'Save the opening cash' : 'Save the inputs' });
  };
  const serverAfterSave = (patch: Record<string, unknown>) => {
    const base = fetchStub.getMockImplementation()!;
    fetchStub.mockImplementation(async (request: Request) => {
      if (request.method === 'POST') current.read = { ...current.read, ...patch };
      return base(request);
    });
  };

  it('saving Money in and out leaves a balance and reason typed on Opening cash', async () => {
    await open('forecast', /Chidi’s read of money in and out/, { inputs_saved: saved });
    await station('Opening cash');
    fireEvent.change(screen.getByLabelText(/, balance$/), { target: { value: '175' } });
    fireEvent.change(screen.getByLabelText(/, your reason$/), { target: { value: 'Bank statement' } });
    await station('Money in and out');
    serverAfterSave({ expected_revision: 6, case_revision: 41, inputs_saved: { ...saved, at: '2026-12-09T11:00:00Z' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save the inputs' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    await station('Opening cash');
    expect((screen.getByLabelText(/, balance$/) as HTMLInputElement).value).toBe('175');
    expect(screen.getByDisplayValue('Bank statement')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Save the opening cash' }));
    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(await body(1)).toMatchObject({ case_revision: 41, expected_revision: 6, payload: { changes: [{ amount: '175', why: 'Bank statement' }] } });
  });

  it('saving Opening cash leaves a row typed on Money in and out', async () => {
    await open('forecast', /Chidi’s read of money in and out/, { inputs_saved: saved });
    fireEvent.click(screen.getByRole('button', { name: 'Add a money in or money out row' }));
    fireEvent.change(screen.getByLabelText('added row 1, what it is'), { target: { value: 'Sample generator' } });
    await station('Opening cash');
    serverAfterSave({ expected_revision: 6, case_revision: 41, opening_saved: saved });
    fireEvent.click(screen.getByRole('button', { name: 'Save the opening cash' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    await station('Money in and out');
    expect(screen.getByDisplayValue('Sample generator')).toBeTruthy();
  });

  it('refuses an amount with more decimals than the forecast method allows, naming the row, and never rounds it', async () => {
    await open('forecast', /Chidi’s read of money in and out/, { decimals: 2 });
    fireEvent.change(screen.getByLabelText('RENT-JAN, amount'), { target: { value: '100.125' } });
    fireEvent.change(screen.getByLabelText('RENT-JAN, your reason'), { target: { value: 'Tax share' } });
    expect(screen.getByText('Use at most 2 decimals.')).toBeTruthy();
    expect(screen.getByText('Use at most 2 decimals for RENT-JAN.')).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Save the inputs' }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByLabelText('RENT-JAN, amount') as HTMLInputElement).value).toBe('100.125');
    fireEvent.change(screen.getByLabelText('RENT-JAN, amount'), { target: { value: '100.130' } });
    expect((screen.getByRole('button', { name: 'Save the inputs' }) as HTMLButtonElement).disabled).toBe(false);
  });

  it('says why the forecast can’t be worked out instead of calculating', async () => {
    const why = 'The forecast can’t be worked out: use at most 2 decimals for Sample rent. Correct it in Money in and out and save.';
    await open('forecast', /Review the forecast/, { stage: 'calculate', inputs_saved: saved, opening_saved: saved, not_worked_out: why }, 'review');
    expect(screen.getByText(why)).toBeTruthy();
    expect(screen.queryByText('CALCULATING')).toBeNull();
    expect(screen.queryByText(/The forecast reviewer is told when it is ready/)).toBeNull();
    expect(screen.getByText('HELD')).toBeTruthy();
  });

  const week = (n: number, closing: string | null) => ({ week: n, from: `2027-01-${String(4 + 7 * (n - 1)).padStart(2, '0')}`, to: `2027-01-${String(10 + 7 * (n - 1)).padStart(2, '0')}`, inflow: null, outflow: null, closing });

  it('draws overdrawn weeks below the zero line and names them; unknown weeks stay blank', async () => {
    await open('forecast', /Closing cash by week/, { stage: 'review', inputs_saved: saved, opening_saved: saved,
      weeks: [week(1, '500'), week(2, '-500'), week(3, '-400'), week(4, null)], lowest_week: { week: 2, closing: '-500' } }, 'review');
    const chart = screen.getByRole('img', { name: /Weekly closing cash/ });
    expect(chart.getAttribute('aria-label')).toContain('Overdrawn: weeks 2 and 3.');
    const bars = [...chart.querySelectorAll('.fls-chart__bar')];
    expect(bars.map((b) => [!!b.querySelector('.fls-chart__up .fls-chart__fill'), !!b.querySelector('.fls-chart__down .fls-chart__fill')]))
      .toEqual([[true, false], [false, true], [false, true], [false, false]]);
    expect((bars[2].querySelector('.fls-chart__fill') as HTMLElement).style.height).toBe('80%');
    expect(screen.getByText(/Overdrawn: weeks 2 and 3\. These are drawn below the zero line\./)).toBeTruthy();
  });

  it('holds the roll for a horizon outside 1 to 13 weeks and marks a date outside the new period', async () => {
    const done = { by: 'Ada Okafor', at: '2026-12-09T09:00:00Z', note: '' };
    await open('forecast', /Unresolved items/, { stage: 'complete', inputs_saved: saved, opening_saved: saved, weeks: [week(1, '500')],
      release: { configured: true, roles: ['Finance'], approvers: [], done, for_this_forecast: true, can_release: false, hold: null },
      roll: { hold: null, done: null, start: null, weeks: null, can_roll: true, new_version: null, carried: 0 },
      unsettled: [{ key: 'r1', label: 'Sample rent', kind: 'outflow', residual: '40', expected_on: '2026-12-20', owner: 'finance', rolled: 0, carry: null }] }, 'roll');
    expect(screen.getByText('New horizon')).toBeTruthy();
    expect(screen.getByText('weeks, from 11 January 2027')).toBeTruthy();
    for (const weeks of ['0', '14', '99']) {
      fireEvent.change(screen.getByLabelText('New horizon, weeks'), { target: { value: weeks } });
      expect(screen.getByText('Choose between 1 and 13 weeks.')).toBeTruthy();
      expect((screen.getByRole('button', { name: 'Roll the items' }) as HTMLButtonElement).disabled).toBe(true);
    }
    fireEvent.change(screen.getByLabelText('New horizon, weeks'), { target: { value: '2' } });
    fireEvent.click(screen.getByRole('checkbox', { name: 'Carry forward' }));
    const date = screen.getByLabelText('Sample rent, new date');
    fireEvent.change(date, { target: { value: '2 Mar 2027' } });
    fireEvent.blur(date);
    fireEvent.change(screen.getByLabelText('Sample rent, your reason'), { target: { value: 'Later' } });
    expect(screen.getAllByText('Choose a date from 11 January 2027 to 24 January 2027.').length).toBeGreaterThan(0);
    expect((screen.getByRole('button', { name: 'Roll the items' }) as HTMLButtonElement).disabled).toBe(true);
  });
});
