// @vitest-environment jsdom
import { cleanup, fireEvent, renderHook, screen, waitFor, within, render as plainRender, type RenderResult } from '@testing-library/react';
import type { ReactElement } from 'react';
import { ToastProvider } from '@/components';
import { readFileSync } from 'node:fs';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { setCsrfToken } from '@/api/client';
import { MonthHub, type HubItem } from '@/features/finance/reports/MonthHub';
import { clearReportHistory, compare, useChanges } from '@/features/finance/reports/seen';
import type { Month } from '@/features/finance/reports/service';
const render = (ui: ReactElement): RenderResult => plainRender(ui, { wrapper: ToastProvider });

const nav = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock('next/navigation', () => ({ usePathname: () => '/', useRouter: () => nav }));

type Hub = NonNullable<Month['hub']>;
const base: HubItem = { key: 'ledger', kind: 'input', title: 'Ledger checks', state: 'ready', state_label: 'Ready', tone: 'positive', text: '',
  work_id: null, station: null, finished: null, ask: null, needs: null, review: null, progress: null, why: null, action: null, holds: [],
  start: null, edition: null, reading: null };
const item = (over: Partial<HubItem>): HubItem => ({ ...base, ...over });
const hub = (over: Partial<Hub> = {}): Hub => ({
  books: { state: 'ready', provider: 'QuickBooks', company: 'PSL Group · Lagos', message: '', checked_at: '2026-12-15T09:12:00Z', through: '2026-11-30', accounts: 141, entries: 282, complete: true },
  headline: { tone: 'danger', label: '2 inputs missing' },
  changes: [{ who: 'Adaeze Nwosu', what: 'reviewed the ledger checks', at: '2026-12-12T14:05:00Z' }, { who: 'Bisi Ade', what: 'started the fixed asset schedule', at: '2026-12-11T16:40:00Z' }],
  inputs: [
    item({ key: 'ledger', title: 'Ledger checks', text: 'Trial balance checked. Reviewed by Adaeze Nwosu, 4 Dec 11:10. Prepared by Bisi Ade.', work_id: 4,
      action: { kind: 'open', label: 'Open', url: '/work/4', enabled: true, why: null, report: null } }),
    item({ key: 'ppe', title: 'Fixed asset schedule', state: 'not_started', state_label: 'Not started', tone: 'neutral', text: 'Chidi has what it needs to start.',
      start: { where: 'Opens Fixed asset schedule, station 1 of 5, Prepare.' }, action: { kind: 'start', label: 'Prepare it', url: null, enabled: true, why: null, report: null } }),
    item({ key: 'schedules', title: 'Schedules', state: 'not_started', state_label: 'Not started', tone: 'neutral', text: 'Chidi has what it needs to start.',
      start: { where: 'Opens Schedules, station 1 of 5, Prepare.' }, action: { kind: 'start', label: 'Prepare the schedules', url: null, enabled: true, why: null, report: null } }),
    item({ key: 'payroll', title: 'Payroll costs', state: 'waiting_hr', state_label: 'Waiting on HR', tone: 'info', text: 'HR starts this from Start work. Not started yet.',
      ask: { name: 'Funke Adebayo', role: 'HR', also: [], asked: null }, action: { kind: 'remind', label: 'Remind HR', url: null, enabled: true, why: null, report: null } }),
  ],
  reports: [
    item({ key: 'accounts', kind: 'report', title: 'Management accounts', state: 'waiting_inputs', state_label: 'Waiting on inputs', tone: 'neutral',
      text: 'Needs the fixed asset schedule and the schedules.', progress: { ready: 1, total: 3 }, holds: ['Fixed asset schedule', 'Schedules'],
      why: 'The accounts need the fixed asset schedule (for depreciation) and the schedules.' }),
    item({ key: 'units', kind: 'report', title: 'Business-unit report', state: 'waiting_inputs', state_label: 'Waiting on inputs', tone: 'neutral', progress: { ready: 0, total: 2 } }),
    item({ key: 'receivables', kind: 'report', title: 'Receivables report', state: 'ready_to_start', state_label: 'Ready to start', tone: 'info',
      action: { kind: 'report', label: 'Prepare the report', url: null, enabled: true, why: null, report: 0 } }),
    item({ key: 'forecast', kind: 'report', title: 'Cash forecast', state: 'ready_to_start', state_label: 'Ready to start', tone: 'info', text: 'Starts from the checked ledger balances.',
      action: { kind: 'start', label: 'Start the forecast', url: null, enabled: true, why: null, report: null } }),
  ],
  ready: { inputs: 1, reports: 0 }, setting: 'finance-month-hub/v1', ...over,
});
/** Board 2: the fixed asset register is missing, so the schedule's own panel opens under a glance at the month. */
const missing = (value: Hub): Hub => ({ ...value, inputs: value.inputs.map((i): HubItem => i.key !== 'ppe' ? i : item({ key: 'ppe', title: 'Fixed asset schedule', state: 'not_started', state_label: 'Not started', tone: 'neutral',
      text: 'No register for November yet. Chidi needs it to work out depreciation.', why: 'Chidi does not guess depreciation.',
      needs: { title: 'A fixed asset register for November 2026', text: 'There is no fixed asset register for November 2026 yet.',
        items: [{ state: 'missing', title: 'A fixed asset register for November 2026', text: 'What PSL owns.' }], where: null, choices: [], upload: { label: 'Add the fixed asset register', accept: ['.json'] },
        stations: [{ label: 'Register', role: 'you or a Finance preparer', status: 'current' }, { label: 'Review the register', role: 'someone else', status: 'todo' }] },
      action: { kind: 'upload', label: 'Add the fixed asset register', url: '#mh-needs', enabled: true, why: null, report: null } }) ) });
const props = (value: Hub) => ({ scope: 'case-1', period: '2026-11', hub: value, monthName: 'November 2026', onReport: vi.fn(), onBooks: vi.fn(), reload: vi.fn() });
const reply = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });

beforeEach(() => setCsrfToken('test-token'));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); nav.push.mockReset(); setCsrfToken(null); });

it('compares only within the same verified viewer, workspace and period until sign-out', () => {
  const earlier = hub();
  earlier.inputs[0].state_label = 'Earlier status';
  const open = (viewer?: string, scope = 'case-1', month = '2026-11', data = hub()) => {
    const view = renderHook(() => useChanges(viewer, scope, month, data));
    view.unmount();
    return view.result.current;
  };
  expect(open('A', 'case-1', '2026-11', earlier)).toEqual([]);
  expect(JSON.stringify({ ...localStorage })).not.toContain('Earlier status');
  expect(open('B')).toEqual([]);
  expect(open()).toEqual([]);
  expect(open('A', 'case-2')).toEqual([]);
  expect(open('A', 'case-1', '2026-12')).toEqual([]);
  expect(open('A')[0].before).toBe('Earlier status');
  clearReportHistory();
  expect(Object.keys(sessionStorage).some(key => key.startsWith('psl.finance.hub.'))).toBe(false);
});

it('shows what Chidi read, four inputs and four reports with one action each', () => {
  render(<MonthHub {...props(hub())} />);
  expect(screen.getByRole('heading', { name: /What Chidi read from QuickBooks/ })).toBeTruthy();
  expect(screen.getByText('141 accounts')).toBeTruthy();
  expect(screen.getByText('282 entries')).toBeTruthy();
  expect(screen.getByRole('heading', { name: /Inputs this month/ }).textContent).toContain('1 of 4 ready');
  expect(screen.getByRole('heading', { name: /Reports this month/ }).textContent).toContain('0 of 4 ready');
  for (const title of ['Ledger checks', 'Fixed asset schedule', 'Schedules', 'Payroll costs', 'Management accounts', 'Business-unit report', 'Receivables report', 'Cash forecast']) {
    const card = screen.getByRole('article', { name: title });
    // one primary action per item: at most one button or link that acts
    expect(within(card).queryAllByRole('button').length + within(card).queryAllByRole('link').length).toBeLessThanOrEqual(1);
  }
  expect(within(screen.getByRole('article', { name: 'Ledger checks' })).getByRole('link', { name: 'Open' }).getAttribute('href')).toBe('/work/4');
  const accounts = screen.getByRole('article', { name: 'Management accounts' });
  expect(within(accounts).getByText('Waiting on inputs')).toBeTruthy();
  expect(within(accounts).getByRole('img', { name: '1 of 3 inputs ready' })).toBeTruthy();
  expect(within(screen.getByRole('article', { name: 'Payroll costs' })).getByText('Ask Funke Adebayo')).toBeTruthy();
  expect(screen.getByText(/Chidi · why is Management accounts waiting/)).toBeTruthy();
  expect(document.body.textContent).not.toMatch(/evidence_id|work_id|\bid:/);
});

it('shrinks the month to a glance while an item needs the person, with the missing record named', () => {
  render(<MonthHub {...props(missing(hub()))} />);
  expect(screen.getByRole('heading', { name: 'This month at a glance' })).toBeTruthy();
  expect(screen.queryByRole('heading', { name: /What Chidi read from/ })).toBeNull();
  const cell = screen.getByRole('article', { name: 'Fixed asset schedule' });
  expect(within(cell).getByText('Missing · see below')).toBeTruthy();
  expect(within(screen.getByRole('article', { name: 'Management accounts' })).getByText('Held by the fixed asset schedule')).toBeTruthy();
  expect(within(cell).queryAllByRole('button')).toHaveLength(0);
});

it('keeps each input\u2019s own button in the glance, so the ledger starts while the register is missing', async () => {
  const fetcher = vi.fn(async () => reply({ work_id: 9, url: '/work/9', created: true }));
  vi.stubGlobal('fetch', fetcher);
  const value = missing(hub());
  value.inputs = value.inputs.map((i): HubItem => i.key !== 'ledger' ? i : item({ key: 'ledger', title: 'Ledger checks', state: 'not_started', state_label: 'Not started', tone: 'neutral',
    action: { kind: 'start', label: 'Check the ledger', url: null, enabled: true, why: null, report: null } }));
  render(<MonthHub {...props(value)} />);
  expect(screen.getByRole('heading', { name: 'This month at a glance' })).toBeTruthy();
  const tile = screen.getByRole('article', { name: 'Ledger checks' });
  fireEvent.click(within(tile).getByRole('button', { name: 'Check the ledger' }));
  await waitFor(() => expect(nav.push).toHaveBeenCalledWith('/work/9'));
  expect(new URL((fetcher.mock.calls[0] as unknown as [Request])[0].url).pathname).toBe('/api/v1/finance/reports/case-1/month/2026-11/hub/ledger/start');
  // the item shown in the open panel below keeps its button there only
  expect(within(screen.getByRole('article', { name: 'Fixed asset schedule' })).queryAllByRole('button')).toHaveLength(0);
});

it('says what is needed and adds the file right there, never an id field', async () => {
  const fetcher = vi.fn(async (r: Request) => new URL(r.url).pathname.endsWith('/source') ? reply({ source: 'r7' }, 201) : reply({ work_id: 9, url: '/work/9', created: true }));
  vi.stubGlobal('fetch', fetcher);
  render(<MonthHub {...props(missing(hub()))} />);
  expect(screen.getByRole('heading', { name: /Fixed asset schedule · what Chidi needs/ })).toBeTruthy();
  expect(screen.getAllByText('A fixed asset register for November 2026').length).toBeGreaterThan(0);
  expect(screen.getByText('Missing')).toBeTruthy();
  expect(screen.getByRole('heading', { name: 'What happens next' })).toBeTruthy();
  expect(screen.queryByRole('textbox')).toBeNull();
  const input = document.querySelector('input[type=file]') as HTMLInputElement;
  fireEvent.change(input, { target: { files: [new File(['{}'], 'register.json', { type: 'application/json' })] } });
  await waitFor(() => expect(nav.push).toHaveBeenCalledWith('/work/9'));
  const paths = fetcher.mock.calls.map(c => new URL((c as unknown as [Request])[0].url).pathname);
  expect(paths).toEqual(['/api/v1/finance/reports/case-1/month/2026-11/hub/ppe/source', '/api/v1/finance/reports/case-1/month/2026-11/hub/ppe/start']);
  expect(await (fetcher.mock.calls[1] as unknown as [Request])[0].json()).toEqual({ source: 'r7' });
});

it('lists several matching sources with who added them and starts from the one chosen', async () => {
  const fetcher = vi.fn(async () => reply({ work_id: 9, url: '/work/9', created: true }));
  vi.stubGlobal('fetch', fetcher);
  const value = missing(hub());
  const ppe = value.inputs[1];
  ppe.needs = { ...ppe.needs!, title: 'Choose the fixed asset schedule source for November 2026', text: 'More than one record matches November 2026. Choose the one to use.', items: [], upload: null,
    choices: [{ ref: 'r1', title: 'Fixed asset register for November 2026, version 1', at: '2026-12-10T09:00:00Z', by: 'Bisi Ade' },
              { ref: 'r2', title: 'Fixed asset register for November 2026, version 2', at: '2026-12-11T10:30:00Z', by: 'Ada Okafor' }] };
  ppe.action = { kind: 'pick', label: 'Choose the source', url: '#mh-needs', enabled: true, why: null, report: null };
  render(<MonthHub {...props(value)} />);
  expect(screen.getByText(/Added by Bisi Ade/)).toBeTruthy();
  const start = screen.getByRole('button', { name: 'Prepare the fixed asset schedule' });
  expect((start as HTMLButtonElement).disabled || start.getAttribute('aria-disabled') === 'true').toBe(true);
  fireEvent.click(screen.getByRole('radio', { name: /version 2/ }));
  fireEvent.click(screen.getByRole('button', { name: 'Prepare the fixed asset schedule' }));
  await waitFor(() => expect(nav.push).toHaveBeenCalledWith('/work/9'));
  expect(await (fetcher.mock.calls[0] as unknown as [Request])[0].json()).toEqual({ source: 'r2' });
});

it('starts the forecast from the selected report source', async () => {
  const fetcher = vi.fn(async () => reply({ work_id: 9, url: '/work/9', created: true }));
  vi.stubGlobal('fetch', fetcher);
  const value = hub();
  const forecast = value.reports.find(r => r.key === 'forecast')!;
  forecast.needs = { title: 'Choose a forecast', text: 'Choose a source.', items: [], upload: null, where: null, stations: [],
    choices: ['First', 'Second'].map((title, i) => ({ ref: 'f' + (i + 1), title, at: '2026-12-10T09:00:00Z', by: 'Bisi Ade' })) };
  forecast.action = { kind: 'pick', label: 'Choose the source', url: '#mh-needs-forecast', enabled: true, why: null, report: null };
  render(<MonthHub {...props(value)} />);
  expect(document.getElementById('mh-needs-forecast')).toBeTruthy();
  fireEvent.click(screen.getByRole('radio', { name: /Second/ }));
  fireEvent.click(screen.getByRole('button', { name: 'Prepare the cash forecast' }));
  await waitFor(() => expect(nav.push).toHaveBeenCalledWith('/work/9'));
  const request = (fetcher.mock.calls[0] as unknown as [Request])[0];
  expect(request.url).toContain('/hub/forecast/start');
  expect(await request.json()).toEqual({ source: 'f2' });
});

it('drafts the mapping from the books, then Finance confirms it in the panel', async () => {
  const fetcher = vi.fn(async (r: Request) => new URL(r.url).pathname.endsWith('/prepare') ? reply({ prepared: ['Account mapping'] }) : reply({ mapping_id: 12 }));
  vi.stubGlobal('fetch', fetcher);
  const value = hub();
  const schedules = value.inputs[2];
  schedules.text = 'Chidi read the books from QuickBooks (15 Dec 09:12). Chidi drafts the account mapping from them for Finance to confirm.';
  schedules.action = { kind: 'prepare', label: 'Draft the mapping', url: null, enabled: true, why: null, report: null };
  const p = props(value);
  const { unmount } = render(<MonthHub {...p} />);
  fireEvent.click(within(screen.getByRole('article', { name: 'Schedules' })).getByRole('button', { name: 'Draft the mapping' }));
  await waitFor(() => expect(p.reload).toHaveBeenCalled());
  expect(new URL((fetcher.mock.calls[0] as unknown as [Request])[0].url).pathname).toBe('/api/v1/finance/reports/case-1/month/2026-11/hub/schedules/prepare');
  expect(nav.push).not.toHaveBeenCalled();
  unmount();
  schedules.state = 'needs_you'; schedules.state_label = 'Confirm the mapping';
  schedules.needs = { title: 'Confirm the account mapping for November 2026', text: 'Chidi drafted the account mapping. 1 account is not mapped.', choices: [], upload: null, where: null,
    items: [{ state: 'finance', title: 'travel', text: 'Not mapped. Finance to confirm.' }], stations: [{ label: 'Prepare', role: 'Finance', status: 'current' }],
    mapping: { mapping_id: 11, source_version: 4, review_fingerprint: 'a'.repeat(64), total: 2, unmapped: 1, absent: [], absent_total: 0, rows: [{ account: 'travel', line: null, unit: null }, { account: 'sales', line: 'Revenue', unit: 'SaaS' }] } };
  schedules.action = { kind: 'confirm', label: 'Confirm the account mapping', url: '#mh-needs', enabled: true, why: null, report: null };
  render(<MonthHub {...p} />);
  expect(screen.getByText('Finance to confirm')).toBeTruthy();
  expect(screen.getByText('Chidi drafted the mapping.')).toBeTruthy();
  // the drafted mapping can be read before it is confirmed: unmapped accounts say so, placed ones show their line and unit
  fireEvent.click(screen.getByText('See the 2 accounts Chidi mapped'));
  const drafted = within(screen.getByRole('table', { name: 'The mapping Chidi drafted' }));
  expect(drafted.getByText('Not mapped. Finance to confirm.')).toBeTruthy();
  expect([drafted.getByText('Revenue'), drafted.getByText('SaaS')]).toHaveLength(2);
  fireEvent.click(screen.getByRole('button', { name: 'Confirm the account mapping' }));
  await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(2));
  const submitted = fetcher.mock.calls[1][0];
  expect(new URL(submitted.url).pathname).toBe('/api/v1/finance/reports/case-1/month/2026-11/hub/schedules/confirm');
  expect(await submitted.json()).toEqual({ mapping_id: 11, source_version: 4, review_fingerprint: 'a'.repeat(64) });
});

it('draws the mapping again from the card after a rule change, and confirms nothing', async () => {
  const fetcher = vi.fn(async (r: Request) => reply({ drawn: new URL(r.url).pathname.endsWith('/redraw') }, 201));
  vi.stubGlobal('fetch', fetcher);
  const value = hub();
  const schedules = value.inputs[2];
  schedules.state = 'needs_you'; schedules.state_label = 'Mapping changed';
  schedules.text = 'A finance rule changed the account mapping after it was drawn. Draw it again, then check it before you confirm it.';
  schedules.action = { kind: 'redraw', label: 'Draw the mapping again', url: null, enabled: true, why: null, report: null };
  const p = props(value);
  render(<MonthHub {...p} />);
  fireEvent.click(within(screen.getByRole('article', { name: 'Schedules' })).getByRole('button', { name: 'Draw the mapping again' }));
  await waitFor(() => expect(p.reload).toHaveBeenCalled());
  expect(fetcher.mock.calls.map(([r]) => new URL(r.url).pathname)).toEqual(['/api/v1/finance/reports/case-1/month/2026-11/hub/schedules/redraw']);
  expect(await screen.findByText('The mapping is up to date. Check it, then confirm it.')).toBeTruthy();
});

it('says who may confirm the mapping when the person may not', () => {
  const value = hub();
  const schedules = value.inputs[2];
  schedules.needs = { title: 'Confirm the account mapping', text: 'Chidi drafted the account mapping.', choices: [], upload: null, where: null, items: [], stations: [] };
  schedules.action = { kind: 'confirm', label: 'Confirm the account mapping', url: '#mh-needs', enabled: false, why: 'Only a Finance reviewer named in the Finance rules confirms the mapping.', report: null };
  render(<MonthHub {...props(value)} />);
  const confirm = screen.getAllByRole('button', { name: /Confirm the account mapping/ }).at(-1)!;
  expect((confirm as HTMLButtonElement).disabled || confirm.getAttribute('aria-disabled') === 'true').toBe(true);
  expect(document.body.textContent).toContain('Only a Finance reviewer named in the Finance rules confirms the mapping.');
});

it('lists the register rows Chidi could not read and stays on the page after the file is added', async () => {
  const fetcher = vi.fn(async () => reply({ source: 'r8', unread: 1 }, 201));
  vi.stubGlobal('fetch', fetcher);
  const value = missing(hub());
  value.inputs[1].needs!.upload = { label: 'Add the fixed asset register', accept: ['.xlsx', '.csv', '.pdf', '.json'] };
  const p = props(value);
  const { unmount } = render(<MonthHub {...p} />);
  expect((document.querySelector('input[type=file]') as HTMLInputElement).accept).toContain('.xlsx');
  fireEvent.change(document.querySelector('input[type=file]') as HTMLInputElement, { target: { files: [new File(['x'], 'register.xlsx')] } });
  await waitFor(() => expect(p.reload).toHaveBeenCalled());
  expect(fetcher).toHaveBeenCalledTimes(1);
  expect(nav.push).not.toHaveBeenCalled();
  expect(await screen.findByText(/1 row could not be read/)).toBeTruthy();
  unmount();
  const read = hub();
  read.inputs[1].reading = { file: 'register.xlsx', read: 2, unread: [{ row: 3, text: 'Generator,Plant,about 2m,2026-08-01', reason: 'The cost is not clear.' }] };
  render(<MonthHub {...props(read)} />);
  const card = within(screen.getByRole('article', { name: 'Fixed asset schedule' }));
  expect(card.getByText('Read from register.xlsx: 2 rows.')).toBeTruthy();
  expect(card.getAllByText('Couldn’t read').length).toBeGreaterThan(0);
  expect(card.getByText('The cost is not clear.')).toBeTruthy();
});

it('lists what just changed, who and when', () => {
  render(<MonthHub {...props(hub())} />);
  const list = screen.getByRole('heading', { name: 'What just changed' }).closest('aside')!;
  expect(list.textContent).toContain('Adaeze Nwosu reviewed the ledger checks');
  expect(within(list).getAllByRole('listitem')).toHaveLength(2);
});

it('starts a line for the month and opens its work page', async () => {
  const fetcher = vi.fn(async () => reply({ work_id: 9, url: '/work/9', created: true }));
  vi.stubGlobal('fetch', fetcher);
  const p = props(hub());
  render(<MonthHub {...p} />);
  fireEvent.click(within(screen.getByRole('article', { name: 'Schedules' })).getByRole('button', { name: 'Prepare the schedules' }));
  await waitFor(() => expect(nav.push).toHaveBeenCalledWith('/work/9'));
  const request = (fetcher.mock.calls[0] as unknown as [Request])[0];
  expect(new URL(request.url).pathname).toBe('/api/v1/finance/reports/case-1/month/2026-11/hub/schedules/start');
  expect(request.method).toBe('POST');
  expect(request.headers.get('X-CSRFToken')).toBe('test-token');
  expect(p.reload).toHaveBeenCalled();
});

it('reminds HR and says who was asked', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => reply({ sent: ['Funke Adebayo'] })));
  render(<MonthHub {...props(hub())} />);
  fireEvent.click(screen.getByRole('button', { name: 'Remind HR' }));
  expect(await screen.findByText('Reminder sent to Funke Adebayo.')).toBeTruthy();
});

it('opens a report through the report-first flow', () => {
  const p = props(hub());
  render(<MonthHub {...p} />);
  fireEvent.click(screen.getByRole('button', { name: 'Prepare the report' }));
  expect(p.onReport).toHaveBeenCalledWith('receivables', 0);
  fireEvent.click(screen.getByRole('button', { name: 'See what Chidi found' }));
  expect(p.onBooks).toHaveBeenCalled();
});

it('names the reviewer to a reviewer and tells the preparer they cannot review their own work', () => {
  const review = (you: boolean) => hub({ reports: [item({ key: 'accounts', kind: 'report', title: 'Management accounts', state: you ? 'with_other' : 'ready_to_review',
    state_label: you ? 'With Adaeze Nwosu' : 'Ready to review', tone: 'info', text: 'Prepared by Ada Okafor',
    review: { preparer: 'Ada Okafor', prepared_at: '2026-12-10T16:20:00Z', you_prepared: you, reviewers: ['Adaeze Nwosu'], can_review: !you, reviewer_names: ['Adaeze Nwosu', 'Bisi Ade'],
      message: you ? 'You prepared this on 10 Dec, so you can’t review it. Adaeze Nwosu can review it.' : 'Records Adaeze Nwosu and the time. Opens Management accounts, station 3 of 8, Review.' },
    action: you ? { kind: 'remind', label: 'Remind Adaeze', url: null, enabled: true, why: null, report: null }
      : { kind: 'review', label: 'Review the management accounts', url: '/work/8', enabled: true, why: null, report: null } })] });
  const { unmount } = render(<MonthHub {...props(review(true))} />);
  expect(screen.getAllByText(/you can’t review it/).length).toBeGreaterThan(0);
  expect(screen.getAllByRole('button', { name: 'Remind Adaeze' }).length).toBeGreaterThan(0);
  expect(screen.getByRole('heading', { name: /Who reviews · not the preparer/ })).toBeTruthy();
  unmount();
  render(<MonthHub {...props(review(false))} />);
  expect(screen.getAllByRole('link', { name: 'Review the management accounts' })[0].getAttribute('href')).toBe('/work/8');
  expect(screen.getByText('Your turn · reviewer')).toBeTruthy();
});

it('lets the Finance Lead review her own work, with a plain note', () => {
  const value = hub({ reports: [item({ key: 'accounts', kind: 'report', title: 'Management accounts', state: 'ready_to_review', state_label: 'Ready to review', tone: 'info',
    text: 'Prepared by Ada Okafor',
    review: { preparer: 'Ada Okafor', prepared_at: '2026-12-10T16:20:00Z', you_prepared: true, reviewers: ['Ada Okafor'], can_review: true, reviewer_names: ['Ada Okafor'],
      message: 'You prepared this. As Finance Lead you can also approve it. Records Ada Okafor and the time. Opens Management accounts, station 3 of 8, Review.' },
    action: { kind: 'review', label: 'Review the management accounts', url: '/work/8', enabled: true, why: null, report: null } })] });
  render(<MonthHub {...props(value)} />);
  expect(screen.getAllByRole('link', { name: 'Review the management accounts' })[0].getAttribute('href')).toBe('/work/8');
  expect(screen.getByText('Your turn · reviewer')).toBeTruthy();
  expect(screen.getByRole('heading', { name: 'Who reviews' })).toBeTruthy();
  expect(screen.queryByText(/Cannot review your own work/)).toBeNull();
  expect(screen.getByText('As Finance Lead you can also approve it')).toBeTruthy();
  expect(screen.getAllByText(/You prepared this. As Finance Lead you can also approve it./).length).toBeGreaterThan(0);
  expect(screen.queryByText(/The reviewer has to be a different person/)).toBeNull();
});

it('points to Setup → Your team when no one else can review', () => {
  const value = hub({ reports: [item({ key: 'accounts', kind: 'report', title: 'Management accounts', state: 'attention', state_label: 'Needs a second person', tone: 'warning',
    review: { preparer: 'Ada Okafor', prepared_at: '2026-12-10T16:20:00Z', you_prepared: true, reviewers: [], can_review: false, reviewer_names: [],
      message: 'No one else on the Finance team can review this. Invite a Finance member in Setup → Your team.' },
    action: { kind: 'setup', label: 'Setup → Your team', url: '/setup/your-team', enabled: true, why: null, report: null } })] });
  render(<MonthHub {...props(value)} />);
  expect(screen.getAllByRole('link', { name: 'Setup → Your team' })[0].getAttribute('href')).toBe('/setup/your-team');
});

it('lays the cards out four across on a desktop and one by one on a phone', () => {
  const css = readFileSync('src/features/finance/reports/hub.css', 'utf8').replace(/\s+/g, '');
  expect(css).toContain('.mh-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr))');
  expect(css).toMatch(/@media\(max-width:560px\)\{\.mh-grid\{grid-template-columns:minmax\(0,1fr\)\}\}/);
  expect(css).toMatch(/\.mh-cell>a,\.mh-cell>button\{[^}]*min-height:44px/);
  expect(css).not.toMatch(/border-left|border-inline-start/);
});

it('says what changed since the month was last read, on the card and as before and now', () => {
  const before = compare({}, hub());
  expect(before).toEqual([]);
  const earlier = { ppe: { plain: 'Not started', full: 'Not started' }, accounts: { plain: '0 of 3 inputs ready', full: '0 of 3 inputs ready, waiting on Fixed asset schedule and Schedules' } };
  const changes = compare(earlier, hub());
  expect(changes.map(c => [c.key, c.before])).toEqual([['accounts', '0 of 3 inputs ready']]);
  render(<MonthHub {...props(hub())} changes={[{ key: 'ppe', title: 'Fixed asset schedule', before: 'Not started', now: 'Ready, reviewed by Adaeze Nwosu' }]} />);
  expect(within(screen.getByRole('article', { name: 'Fixed asset schedule' })).getByText('Just now')).toBeTruthy();
  expect(screen.getByText('Before and now')).toBeTruthy();
  expect(screen.getByText('Before · Not started')).toBeTruthy();
  expect(screen.getByText('Now · Ready, reviewed by Adaeze Nwosu')).toBeTruthy();
});

it('shows each person their part in the review of a report', () => {
  const value = hub({ reports: [item({ key: 'accounts', kind: 'report', title: 'Management accounts', state: 'ready_to_review', state_label: 'Ready to review', tone: 'info', progress: { ready: 3, total: 3 },
    review: { preparer: 'Ada Okafor', prepared_at: '2026-12-10T16:20:00Z', you_prepared: false, reviewers: ['Adaeze Nwosu'], can_review: true, reviewer_names: ['Adaeze Nwosu', 'Bisi Ade'], message: 'Records Adaeze Nwosu and the time.' },
    action: { kind: 'review', label: 'Review the management accounts', url: '/work/8', enabled: true, why: null, report: null } })] });
  render(<MonthHub {...props(value)} you="Adaeze Nwosu" />);
  expect(screen.getByText(/The figures are ready\./)).toBeTruthy();
  expect(screen.getByText('Cannot review their own work')).toBeTruthy();
  expect(screen.getByText('Your decision is needed')).toBeTruthy();
  expect(screen.getByText('Could also review')).toBeTruthy();
});

it('links each rule PSL confirms straight to its Setup section, with no file to add', () => {
  const value = hub();
  const ledger = value.inputs[0];
  const where = '/setup/rules/finance#ledger-sources';
  Object.assign(ledger, { state: 'not_started', state_label: 'Not started', tone: 'neutral', work_id: null,
    text: 'Chidi has read the books for November 2026, but cannot make the ledger reading from them until these are set.' });
  ledger.needs = { title: 'A ledger reading for November 2026', text: ledger.text, choices: [], upload: null, where: { label: 'Open Setup › Finance rules', url: where },
    items: [{ state: 'confirm', title: 'The ledger check rules', text: 'Set them in Setup › Finance rules › Ledger sources.', url: where }],
    stations: [{ label: 'Check a transaction', role: 'You', status: 'current' }, { label: 'Review the check', role: 'Funke Adebayo (not you)', status: 'todo' }] };
  ledger.action = { kind: 'where', label: 'Set it in Setup › Finance rules', url: where, enabled: true, why: null, report: null };
  render(<MonthHub {...props(value)} />);
  expect(screen.getByRole('link', { name: 'The ledger check rules' }).getAttribute('href')).toBe(where);
  expect(screen.getAllByRole('link', { name: 'Set it in Setup › Finance rules' }).every((a) => a.getAttribute('href') === where)).toBe(true);
  expect(screen.getByText('Funke Adebayo (not you)')).toBeTruthy();
  expect(screen.queryByText(/Add the ledger reading/)).toBeNull();
  expect(document.body.textContent).not.toMatch(/\bthe the\b|\bBU\b|\bPPE\b/);
});

it('shows each input’s own needs panel when two inputs need the person, and the schedules confirm works (21 Dec 2026)', async () => {
  const fetcher = vi.fn(async () => reply({ mapping_id: 12 }));
  vi.stubGlobal('fetch', fetcher);
  const value = missing(hub());
  const schedules = value.inputs[2];
  schedules.state = 'needs_you'; schedules.state_label = 'Confirm the mapping';
  schedules.needs = { title: 'Confirm the account mapping for November 2026', text: 'Chidi drafted the account mapping.', choices: [], upload: null, where: null, items: [], stations: [],
    mapping: { mapping_id: 11, source_version: 4, review_fingerprint: 'a'.repeat(64), total: 0, unmapped: 0, absent: [], absent_total: 0, rows: [] } };
  schedules.action = { kind: 'confirm', label: 'Confirm the account mapping', url: '#mh-needs-schedules', enabled: true, why: null, report: null };
  render(<MonthHub {...props(value)} />);
  const ppe = document.getElementById('mh-needs-ppe')!;
  const sched = document.getElementById('mh-needs-schedules')!;
  expect(within(ppe).getByText(/Fixed asset schedule · what Chidi needs/)).toBeTruthy();
  expect(within(sched).getByText(/Schedules · what Chidi needs/)).toBeTruthy();
  expect(within(screen.getByRole('article', { name: 'Schedules' })).getByText('Confirm the mapping · see below')).toBeTruthy();
  fireEvent.click(screen.getByText('See the 0 accounts Chidi mapped'));
  fireEvent.click(within(sched.closest('.mh-split') as HTMLElement).getByRole('button', { name: 'Confirm the account mapping' }));
  await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(1));
  expect(new URL((fetcher.mock.calls[0] as unknown as [Request])[0].url).pathname).toBe('/api/v1/finance/reports/case-1/month/2026-11/hub/schedules/confirm');
});

it('says when the forecast starts beside its one button, and offers none while it cannot start', () => {
  const card = (over: Partial<HubItem>) => hub({ reports: [item({ key: 'forecast', kind: 'report', title: 'Cash forecast', ...over })] });
  const view = render(<MonthHub {...props(card({ state: 'ready_to_start', state_label: 'Ready to start', text: 'From 1 December 2026, using the balances at 30 November.',
    action: { kind: 'start', label: 'Start the forecast', url: null, enabled: true, why: null, report: null } }))} />);
  const open = screen.getByRole('article', { name: 'Cash forecast' });
  expect(within(open).getByText('From 1 December 2026, using the balances at 30 November.')).toBeTruthy();
  expect(within(open).getByRole('button', { name: 'Start the forecast' })).toBeTruthy();
  view.unmount();
  render(<MonthHub {...props(card({ state: 'not_started', state_label: 'Not started', text: 'This forecast can start on 1 January 2027, from the balances at the end of December.' }))} />);
  const later = screen.getByRole('article', { name: 'Cash forecast' });
  expect(within(later).getByText(/can start on 1 January 2027/)).toBeTruthy();
  expect(within(later).queryAllByRole('button').length + within(later).queryAllByRole('link').length).toBe(0);
});

it('requires another review after polling changes the fingerprint and loads every imported account', async () => {
  const value = hub();
  const schedules = value.inputs[2];
  const mapping = { mapping_id: 7, source_version: 1, review_fingerprint: 'a'.repeat(64), total: 61, unmapped: 0, absent: [], absent_total: 0, rows: [] };
  schedules.needs = { title: 'Review', text: 'Check the mapping', choices: [], upload: null, where: null, items: [], stations: [], mapping };
  schedules.action = { kind: 'confirm', label: 'Confirm the account mapping', url: null, enabled: true, why: null, report: null };
  const fetcher = vi.fn(async (request: Request) => {
    const offset = Number(new URL(request.url).searchParams.get('after_row'));
    return reply({ id: 7, period: '2026-11', has_more_rows: offset === 0,
      rows: Array.from({ length: offset === 0 ? 60 : 1 }, (_, i) => ({ origin: 'import', account: 'qbo-' + (i + offset + 1), account_name: 'Account ' + (i + offset + 1), report_line: 'revenue', line_label: 'Sales', unit: offset ? 'it_services' : null, unit_label: offset ? 'IT Services' : 'Not set' })) });
  });
  vi.stubGlobal('fetch', fetcher);
  const view = render(<MonthHub {...props(value)} />);
  const confirm = () => screen.getByRole('button', { name: 'Confirm the account mapping' }) as HTMLButtonElement;
  expect(confirm().disabled).toBe(true);
  fireEvent.click(screen.getByText('See the 61 accounts Chidi mapped'));
  await screen.findByText('Account 61');
  expect(screen.getByText('IT Services')).toBeTruthy();
  expect(confirm().disabled).toBe(false);
  mapping.review_fingerprint = 'b'.repeat(64);
  view.rerender(<MonthHub {...props(value)} />);
  expect(screen.queryByText('Account 61')).toBeNull();
  expect(confirm().disabled).toBe(true);
  fireEvent.click(confirm());
  expect(fetcher).toHaveBeenCalledTimes(2);
});

const gaps = [{ key: 'pay', what: 'HR’s payroll', instead: 'Staff costs are the total QuickBooks has recorded. Nothing is split by unit.', who: 'HR' }];
const goAhead = (over: Partial<HubItem> = {}): Hub => hub({ reports: [item({ key: 'accounts', kind: 'report', title: 'Management accounts', state: 'can_go_ahead',
  state_label: 'Can go ahead', tone: 'info', text: 'From the books, checked through 30 Nov 2026.', missing: gaps, from_books: ['Staff costs, as a total'], pin: 'pin-1',
  action: { kind: 'draft', label: 'Prepare the draft', url: null, enabled: true, why: null, report: null }, ...over })] });

it('says what the books fill and what is not in yet, then prepares the draft in one press', async () => {
  const fetcher = vi.fn(async (request: Request) => { void request; return reply({ state: 'queued', revision: 1, edition: null, message: 'Queued.', priority: [] }); });
  vi.stubGlobal('fetch', fetcher);
  const shared = props(goAhead());
  render(<MonthHub {...shared} />);
  const card = screen.getByRole('article', { name: 'Management accounts' });
  expect(within(card).getByText('Can go ahead')).toBeTruthy();
  expect(within(card).getByText('Staff costs, as a total')).toBeTruthy();
  expect(within(card).getByText('What’s not in yet')).toBeTruthy();
  expect(within(card).getByText('HR’s payroll')).toBeTruthy();
  expect(within(card).getByText(gaps[0].instead)).toBeTruthy();
  expect(within(card).getByText('HR supplies it')).toBeTruthy();
  fireEvent.click(within(card).getByRole('button', { name: 'Prepare the draft' }));
  await waitFor(() => expect(shared.reload).toHaveBeenCalled());
  expect(fetcher).toHaveBeenCalledTimes(1);
  expect(shared.onReport).not.toHaveBeenCalled();   // the page stays; the card shows Chidi preparing
  const request = fetcher.mock.calls[0][0];
  expect(new URL(request.url).pathname).toBe('/api/v1/finance/reports/case-1/month/2026-11/draft/accounts');
  expect(await request.json()).toEqual({ pin: 'pin-1' });
  expect(await screen.findByText('Chidi is preparing the management accounts. You can leave this page.')).toBeTruthy();
});

it('keeps the saved version open, with no second press, while an updated one is prepared', () => {
  const shared = props(goAhead({ state: 'in_progress', state_label: 'Preparing', edition: 4, pin: null, from_books: [],
    text: 'Version 1, draft. Chidi is preparing an updated version.',
    action: { kind: 'report', label: 'Open the accounts', url: null, enabled: true, why: null, report: 4 } }));
  render(<MonthHub {...shared} />);
  expect(screen.getByText('Version 1, draft. Chidi is preparing an updated version.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: /Prepare the draft|updated version/ })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Open the accounts' }));
  expect(shared.onReport).toHaveBeenCalledWith('accounts', 4);
});

it('keeps the saved version open beside “Make an updated version”', () => {
  const shared = props(goAhead({ state: 'ready', state_label: 'Approved', tone: 'positive', edition: 4,
    action: { kind: 'draft', label: 'Make an updated version', url: null, enabled: true, why: null, report: 4 } }));
  render(<MonthHub {...shared} />);
  fireEvent.click(screen.getByRole('button', { name: 'Open the saved version' }));
  expect(shared.onReport).toHaveBeenCalledWith('accounts', 4);
  expect(screen.getByRole('button', { name: 'Make an updated version' })).toBeTruthy();
});

it.each(['submitted', 'approved'])('does not announce a refresh when opening a %s edition', async (state) => {
  vi.stubGlobal('fetch', vi.fn(async () => reply({ state, message: 'Existing edition.' }, 202)));
  render(<MonthHub {...props(hub({ books: { state: 'none', provider: 'QuickBooks', company: 'Example Co', message: 'No reading yet.', can_read: true } }))} />);
  fireEvent.click(screen.getByRole('button', { name: 'Read the books' }));
  await screen.findAllByText('Existing edition.');
  expect(screen.queryByText('Chidi is reading the books.')).toBeNull();
});

it('offers to read a month that has not been read', async () => {
  const fetcher = vi.fn(async (request: Request) => { void request; return reply({ state: 'queued', refresh_books: true }, 202); });
  vi.stubGlobal('fetch', fetcher);
  render(<MonthHub {...props(hub({ books: { state: 'none', provider: 'QuickBooks', company: 'Example Co', message: 'Chidi has not read the books for November 2026 yet.', can_read: true } }))} />);
  fireEvent.click(screen.getByRole('button', { name: 'Read the books' }));
  await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(1));
  expect(new URL(fetcher.mock.calls[0][0].url).pathname).toBe('/api/v1/finance/reports/case-1/month/2026-11/coordinate/accounts');
  await screen.findAllByText('Chidi is reading the books.');
});

it('keeps register choices, upload, reading and schedule link in the glance while the ledger is missing', () => {
  const value = hub();
  value.inputs[0] = item({ needs: { title: 'Ledger required', text: 'Missing', choices: [], upload: null, where: null, items: [], stations: [] } });
  const choices = ['r1', 'r2'].map(ref => ({ ref, title: ref, by: 'Ada', at: '2026-12-02T09:00:00Z', reading: null }));
  value.inputs[1] = item({ key: 'ppe', title: 'Fixed asset schedule', register: { accept: ['.xlsx'], added: null, source: null, choices },
    reading: { file: 'book.xlsx', read: 2, unread: [] }, also: { label: 'See schedule', url: '/work/44' } });
  render(<MonthHub {...props(value)} />);
  expect(screen.getByText('This month at a glance')).toBeTruthy();
  const card = within(screen.getByRole('article', { name: 'Fixed asset schedule' }));
  expect(card.getAllByRole('radio')).toHaveLength(2);
  expect(card.getByText(/Read from book.xlsx/)).toBeTruthy();
  expect(card.getByRole('link', { name: 'See schedule' })).toBeTruthy();
  fireEvent.click(card.getByRole('button', { name: 'Add another asset register' }));
  expect(document.querySelector('input[type=file]')).toBeTruthy();
});

it('offers the asset register under the schedule card as optional, and only adds it: checking it is its own press', async () => {
  const fetcher = vi.fn(async (r: Request) => new URL(r.url).pathname.endsWith('/source') ? reply({ source: 'r7' }, 201) : reply({ work_id: 9, url: '/work/9', created: true }));
  vi.stubGlobal('fetch', fetcher);
  const value = hub();
  value.inputs[1] = item({ key: 'ppe', title: 'Fixed asset schedule', state: 'ready_to_start', state_label: 'Ready to start', tone: 'info',
    action: { kind: 'open', label: 'Prepare the schedule', url: '/finance/reports/assets?case=c&period=2026-11', enabled: true, why: null, report: null },
    register: { accept: ['.xlsx'], added: null, source: null, choices: [] } });
  render(<MonthHub {...props(value)} />);
  const card = screen.getByRole('article', { name: 'Fixed asset schedule' });
  expect(within(card).getByRole('link', { name: 'Prepare the schedule' }).getAttribute('href')).toBe('/finance/reports/assets?case=c&period=2026-11');
  expect(within(card).queryByText(/Missing/)).toBeNull();
  fireEvent.click(within(card).getByRole('button', { name: 'Add an asset register (optional)' }));
  fireEvent.change(card.querySelector('input[type=file]') as HTMLInputElement, { target: { files: [new File(['a'], 'register.xlsx')] } });
  await waitFor(() => expect(fetcher).toHaveBeenCalled());
  expect(nav.push).not.toHaveBeenCalled();
});

it('offers each register and keeps failed replacements out of Uploaded', async () => {
  const fetcher = vi.fn(async (r: Request) => {
    if (new URL(r.url).pathname.endsWith('/source')) throw new Error('Upload failed');
    return reply({ work_id: 9, url: '/work/9', created: true });
  });
  vi.stubGlobal('fetch', fetcher);
  const value = hub();
  const choices = ['First', 'Second'].map((title, i) => ({ ref: 'r' + (i + 1), title, by: 'Ada', at: i ? 'bad-date' : '2026-12-02T09:00:00Z',
    reading: i ? { file: 'second.xlsx', read: 2, unread: [{ row: 7, text: 'Van', reason: 'Missing cost' }] } : null }));
  value.inputs[1] = item({ key: 'ppe', title: 'Fixed asset schedule', register: { accept: ['.xlsx'], added: null, source: null, choices } });
  render(<MonthHub {...props(value)} />);
  const card = screen.getByRole('article', { name: 'Fixed asset schedule' });
  expect(within(card).getAllByRole('radio')).toHaveLength(2);
  fireEvent.click(within(card).getByRole('button', { name: 'Add another asset register' }));
  fireEvent.change(card.querySelector('input[type=file]')!, { target: { files: [new File(['a'], 'replacement.xlsx')] } });
  await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(1));
  await waitFor(() => expect(within(card).queryByText('Uploaded')).toBeNull());
  expect(within(card).getByText(/time unavailable/)).toBeTruthy();
  fireEvent.click(within(card).getAllByRole('radio')[1]);
  expect(within(card).getByText(/Read from second.xlsx/)).toBeTruthy();
  expect(within(card).getByText('Missing cost')).toBeTruthy();
  fireEvent.click(within(card).getAllByRole('radio')[0]);
  expect(within(card).queryByText('Missing cost')).toBeNull();
  fireEvent.click(within(card).getAllByRole('radio')[1]);
  fireEvent.click(within(card).getByRole('button', { name: 'Check it asset by asset' }));
  await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(2));
  expect(await fetcher.mock.calls[1][0].json()).toMatchObject({ source: 'r2' });
});

it.each([{}, [null, {}, { ref: 3 }]])('ignores malformed register choices %j', choices => {
  const value = hub();
  value.inputs[1] = item({ key: 'ppe', title: 'Fixed asset schedule', register: { accept: ['.xlsx'], added: null, source: null, choices: choices as never } });
  render(<MonthHub {...props(value)} />);
  const card = screen.getByRole('article', { name: 'Fixed asset schedule' });
  expect(within(card).queryByRole('radio')).toBeNull();
  expect(within(card).queryByText('Check it asset by asset')).toBeNull();
});

it('offers a new read once the stored one is too old, and reads for an approved report without touching it', async () => {
  const sent: unknown[] = [];
  const fetcher = vi.fn(async (request: Request) => {
    sent.push(await request.json());
    return sent.length === 1 ? reply({ state: 'approved', edition: 4, revision: 2, message: 'Finance approved this version.', priority: [] })
      : reply({ state: 'queued', edition: null, revision: 3, message: 'Queued.', priority: [], refresh_books: true }, 202);
  });
  vi.stubGlobal('fetch', fetcher);
  render(<MonthHub {...props(hub({ books: { ...hub().books!, can_read: true } }))} />);
  fireEvent.click(screen.getByRole('button', { name: 'Read the books again' }));
  expect(await screen.findByText('Chidi is reading the books.')).toBeTruthy();
  expect(sent).toEqual([{ refresh_books: true }, { refresh_books: true, corrects: '4' }]);
});
  it('keeps the way to read the books again while one input needs the person', () => {
    const value = hub({ books: { ...hub().books!, can_read: true } });
    value.inputs[0] = item({ needs: { title: 'Ledger required', text: 'Missing', choices: [], upload: null, where: null, items: [], stations: [] } });
    render(<MonthHub {...props(value)} />);
    expect(screen.getByRole('button', { name: 'Read the books again' })).toBeTruthy();
  });

