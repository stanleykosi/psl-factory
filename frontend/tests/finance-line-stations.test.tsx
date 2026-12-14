// @vitest-environment jsdom
// The three Finance lines on the FL4, FL5 and FL8 boards (14 Dec 2026): Fixed assets, Schedules and Cash forecast. The fetch stand-in serves the work
// item and its tracking (from the work mock's templates) and each line's own read in its live shape, and records the writes. The page draws what the
// read says and sends what the person pressed; the server checks every press again.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { millions } from '@/features/finance/line-stations/common';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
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
      stage: 'preparation',
      investigated: true,
      texts: {},
      header: HEADER,
      workbook: 'The workbook is attached',
      coverage: 'partial',
      schedules: [
        { key: 'Debtors ageing', purpose: 'Ages what clients owe.', feeds: ['Management accounts'], owner_id: null, owner: null, owner_named_in_workbook: false, needs: ['An owner'], restricted: false, request: null, reminded: false },
        { key: 'Prepayments', purpose: 'Spreads what was paid ahead.', feeds: [], owner_id: 12, owner: 'Tunde Bello', owner_named_in_workbook: true, needs: [], restricted: false, request: null, reminded: false },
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
        items: [{ key: 'INV-0042', kind: 'receivable', owner: 'Harbourline Fresh Foods Ltd', amount: null, expected_on: '2026-12-18', original_due: '2026-12-10', commitment: 'none', uncertainty: null }],
        openings: [{ account: 'GTBank operating', amount: '18000000.00', observed_on: '2026-12-07' }],
        opening_total: '18000000.00',
        accounts: ['GTBank operating'],
        inflows: 'complete',
        outflows: 'complete',
        omissions: [],
      },
      inputs_saved: null,
      opening_saved: null,
      review: null,
      method: 'not_confirmed',
      lowest: null,
      opening_cost: null,
      closing: null,
      unsettled: [],
      reviewers: [],
      can_record: true,
      can_review: false,
      can_actuals: false,
      receipts: 0,
      recipients: [],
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

describe('the words the Finance pages use', () => {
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

describe('FL8 Cash forecast', () => {
  it('draws the inputs with unknown amounts as Unknown, never 0', async () => {
    await open('forecast', /Chidi’s read of money in and out/);
    expect(screen.getByRole('list', { name: /Cash forecast stations in order/ })).toBeTruthy();
    expect(screen.getByText('INV-0042')).toBeTruthy();
    expect(screen.getAllByText('Unknown').length).toBeGreaterThan(0);
    expect(screen.getAllByText('₦12,500,000').length).toBeGreaterThan(0);
  });
  it('saves the inputs, then the opening cash, as recorded steps', async () => {
    await open('forecast', /Chidi’s read of money in and out/);
    fireEvent.click(screen.getByRole('button', { name: 'Save the inputs' }));
    await waitFor(() => expect(writes().length).toBe(1));
    expect(await body()).toMatchObject({ station: 'inputs' });
  });
  it('holds the currency scope and the calculation chain as PSL to confirm on the opening cash', async () => {
    await open('forecast', /Chidi’s opening cash/, { inputs_saved: { by: 'Bisi Ade', at: '2026-12-09T09:00:00Z', note: '' } }, 'opening');
    expect(screen.getAllByText('PSL to confirm').length).toBeGreaterThan(0);
    expect(screen.getAllByText('₦18,000,000').length).toBeGreaterThan(0);
  });
});
