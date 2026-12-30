// @vitest-environment jsdom
import { cleanup, fireEvent, render as plainRender, screen, waitFor, within } from '@testing-library/react';
import type { ReactElement } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { AssetBooks } from '@/features/finance/asset-books/AssetBooks';
import type { Page } from '@/features/finance/asset-books/service';

const CASE = '11111111-2222-3333-4444-555555555555';
vi.mock('next/navigation', () => ({ usePathname: () => '/finance/reports/assets', useSearchParams: () => new URLSearchParams({ case: CASE, period: '2026-11' }) }));

const render = (ui: ReactElement) => plainRender(ui, { wrapper: ToastProvider });
const reply = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });
const account = (over: Partial<Page['accounts'][number]>): Page['accounts'][number] => ({ id: '1', name: 'Motor Vehicles', number: '601', type: 'Fixed Asset',
  asset: 'motor', part: 'cost', confirmed: false, placed: true, balance: '900.00', note: null, ...over });
const cell = (amount: string | null, state: 'amount' | 'unknown' | 'none' | 'unsplit' = amount === null ? 'unknown' : 'amount') => ({ state, amount, note: null as string | null });
const page = (over: Partial<Page> = {}): Page => ({
  period: '2026-11', month: 'November 2026', company: 'Sample company', accounts: [], current_accounts: [], accounts_pin: 'a', pin: 'p', hold: null, through: '2026-11-30',
  checked_at: '2026-12-02T09:00:00Z', reviewed: null,
  choices: { types: [{ value: 'motor', label: 'Motor vehicle' }, { value: 'office', label: 'Office equipment' }], whole: [{ value: 'tangible', label: 'All tangible assets' }],
    parts: [{ value: 'cost', label: 'Cost' }, { value: 'outside', label: 'Not part of this schedule' }] },
  schedule: { missing: [], notes: ['The split into additions and disposals is not in yet.'],
    checks: [{ key: 'charge', title: 'Depreciation agrees', state: 'differs', blocks: false, text: 'Difference: ₦50.00.' }],
    tables: [{ key: 'tangible', title: 'Property, plant and equipment',
      columns: [{ key: 'motor', label: 'Motor vehicle', cells: { cost_opening: cell(null) } }, { key: 'total', label: 'Total', cells: { cost_opening: cell(null), net_closing: cell('1200.00') } }],
      lines: [{ heading: 'Cost', key: null, label: null }, { heading: null, key: 'cost_opening', label: 'Opening balance' }], empty: 'QuickBooks has no account for this' }] },
  ...over,
});

beforeEach(() => setCsrfToken('test-token'));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); setCsrfToken(null); });

it('asks for a place where the name made none clear, and confirms the list in one press', async () => {
  const listed = page({ accounts: [account({}), account({ id: '2', name: 'Computer Kit', asset: null, part: null, placed: false })] });
  const fetcher = vi.fn(async (r: Request) => reply(r.method === 'GET' ? listed : page()));
  vi.stubGlobal('fetch', fetcher);
  render(<AssetBooks />);
  await screen.findByText('Chidi listed the asset and depreciation accounts');
  expect(within(screen.getByRole('listitem', { name: 'Computer Kit' })).getByText('Not placed yet')).toBeTruthy();
  const button = screen.getByRole('button', { name: 'Confirm the account list' }) as HTMLButtonElement;
  expect(button.disabled).toBe(true);
  expect(screen.getByText('Choose a place for 1 account first.')).toBeTruthy();
  fireEvent.click(screen.getByRole('combobox', { name: 'What Computer Kit holds' }));
  fireEvent.click(screen.getByRole('option', { name: 'Cost' }));
  fireEvent.click(screen.getByRole('combobox', { name: 'Type of asset for Computer Kit' }));
  expect(screen.queryByRole('option', { name: 'All tangible assets' })).toBeNull();
  fireEvent.click(screen.getByRole('option', { name: 'Office equipment' }));
  expect(button.disabled).toBe(false);
  fireEvent.click(button);
  await screen.findByRole('table', { name: 'Property, plant and equipment' });
  const posts = fetcher.mock.calls.map(([request]) => request).filter(request => request.method === 'POST');
  expect(posts).toHaveLength(1);
  expect(new URL(posts[0].url).pathname).toBe(`/api/v1/finance/reports/${CASE}/month/2026-11/assets/accounts`);
  expect(await posts[0].json()).toEqual({ shown: 'a', choices: [
    { id: '1', asset: 'motor', part: 'cost' }, { id: '2', asset: 'office', part: 'cost' },
  ] });
});

it('shows what is not in yet as words, keeps a difference in view, and approves what was shown', async () => {
  const fetcher = vi.fn(async (r: Request) => reply(r.method === 'GET' ? page() : page({ reviewed: { by: 'Sample Lead', at: '2026-12-03T10:00:00Z', through: '2026-11-30', changed: false, list_changed: false } })));
  vi.stubGlobal('fetch', fetcher);
  render(<AssetBooks />);
  const table = await screen.findByRole('table', { name: 'Property, plant and equipment' });
  expect(within(table).getAllByText('Not in yet').length).toBe(2);
  expect(within(table).queryByText(/₦0/)).toBeNull();
  expect(screen.getByText('Difference: ₦50.00.')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Approve the schedule' }));
  await screen.findByText('The reviewed schedule');
  const sent = fetcher.mock.calls.find(c => (c[0] as Request).method === 'POST')![0] as Request;
  expect(new URL(sent.url).pathname).toBe(`/api/v1/finance/reports/${CASE}/month/2026-11/assets/approve`);
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Approve the schedule' })).toBeNull());
});

it('reads the total by key even when it is the first column', async () => {
  const data = page();
  const table = data.schedule!.tables[0];
  table.columns[0].cells.net_closing = cell('777');
  table.columns.reverse();
  vi.stubGlobal('fetch', vi.fn(async () => reply(data)));
  render(<AssetBooks />);
  expect(await screen.findByText('₦1,200')).toBeTruthy();
  expect(screen.queryByText('₦777')).toBeNull();
});

it.each(['columns', 'cells', 'net_closing', 'cost_opening', 'null column', 'null line', 'section heading'])('holds approval for missing %s', async missing => {
  const data = page();
  const table = data.schedule!.tables[0];
  if (missing === 'columns') table.columns = [];
  else if (missing === 'null column') Reflect.set(table.columns, 0, null);
  else if (missing === 'null line') Reflect.set(table.lines, 1, null);
  else if (missing === 'section heading') table.lines.shift();
  else if (missing === 'cells') Reflect.deleteProperty(table.columns[1], 'cells');
  else delete table.columns[1].cells[missing];
  vi.stubGlobal('fetch', vi.fn(async () => reply(data)));
  render(<AssetBooks />);
  const approve = await screen.findByRole('button', { name: 'Approve the schedule' }) as HTMLButtonElement;
  expect(approve.disabled).toBe(true);
  expect(screen.getAllByText(/schedule is incomplete/).length).toBeGreaterThan(0);
});

it('says why the schedule cannot be approved yet', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => reply(page({ hold: 'The accounts do not add up to the balance sheet.' }))));
  render(<AssetBooks />);
  const button = await screen.findByRole('button', { name: 'Approve the schedule' }) as HTMLButtonElement;
  expect(button.disabled).toBe(true);
  expect(screen.getAllByText('The accounts do not add up to the balance sheet.').length).toBeGreaterThan(0);
});

it('shows a section with no account as one line, and labels a nought that stands for nothing posted', async () => {
  const data = page();
  const [table] = data.schedule!.tables;
  table.lines = [{ heading: 'Accumulated amortisation', key: null, label: null }, { heading: null, key: 'a', label: 'Opening balance' },
    { heading: null, key: 'b', label: 'Closing balance' }, { heading: 'Amortisation in November', key: null, label: null }, { heading: null, key: 'm', label: 'This month' }];
  const none = cell(null, 'none');
  table.columns = [{ key: 'total', label: 'Total', cells: { a: none, b: none, net_closing: cell('1200.00'), m: { ...cell('0.00'), note: 'No postings in QuickBooks this month' } } }];
  vi.stubGlobal('fetch', vi.fn(async () => reply(data)));
  render(<AssetBooks />);
  const shown = await screen.findByRole('table', { name: 'Property, plant and equipment' });
  expect(within(shown).getAllByText('QuickBooks has no account for this').length).toBe(1);
  expect(within(shown).queryByText('Opening balance')).toBeNull();
  expect(within(shown).getByText('No postings in QuickBooks this month')).toBeTruthy();
});

it('blocks obsolete controls after a failed write and failed re-read, then recovers', async () => {
  let requests = 0;
  vi.stubGlobal('fetch', vi.fn(async () => {
    requests += 1;
    if (requests === 1) return reply(page());
    if (requests < 4) throw new Error('Unavailable');
    return reply(page({ reviewed: { by: 'Lead', at: '2026-12-03T10:00:00Z', through: '2026-11-30', changed: false, list_changed: false } }));
  }));
  render(<AssetBooks />);
  fireEvent.click(await screen.findByRole('button', { name: 'Approve the schedule' }));
  const retry = await screen.findByRole('button', { name: 'Reload the schedule' });
  expect(screen.queryByRole('button', { name: 'Approve the schedule' })).toBeNull();
  fireEvent.click(retry);
  await screen.findByText('The reviewed schedule');
});

it.each([false, true])('keeps valid equipment choices after refusal (reload failure %s)', async (failReload) => {
  const listed = page({ accounts: [account({ line: 'equipment' })] });
  listed.choices.types.push({ value: 'software', label: 'Software' });
  let reads = 0;
  const fetcher = vi.fn(async (r: Request) => {
    if (r.method !== 'GET') return reply({}, 422);
    if (++reads === 2 && failReload) throw new Error('Unavailable');
    return reply(listed);
  });
  vi.stubGlobal('fetch', fetcher);
  render(<AssetBooks />);
  fireEvent.click(await screen.findByRole('combobox', { name: 'What Motor Vehicles holds' }));
  expect(screen.queryByRole('option', { name: 'Not part of this schedule' })).toBeNull();
  fireEvent.click(screen.getByRole('option', { name: 'Cost' }));
  fireEvent.click(screen.getByRole('combobox', { name: 'Type of asset for Motor Vehicles' }));
  expect(screen.queryByRole('option', { name: 'Software' })).toBeNull();
  fireEvent.click(screen.getByRole('option', { name: 'Office equipment' }));
  fireEvent.click(screen.getByRole('button', { name: 'Confirm the account list' }));
  await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(3));
  if (failReload) fireEvent.click(await screen.findByRole('button', { name: 'Reload the schedule' }));
  await waitFor(() => expect((screen.getByRole('button', { name: 'Confirm the account list' }) as HTMLButtonElement).disabled).toBe(false));
  expect(screen.getByText('Office equipment')).toBeTruthy();
});

it('changes an approved month from today’s list, and says when it was the list that changed', async () => {
  const signed = page({ accounts: [account({ confirmed: true })], current_accounts: [account({ confirmed: true, name: 'Motor Vehicles pool' })],
    reviewed: { by: 'Sample Lead', at: '2026-12-03T10:00:00Z', through: '2026-11-30', changed: false, list_changed: false } });
  const after = page({ accounts: [account({ confirmed: true })], reviewed: { ...signed.reviewed!, changed: true, list_changed: true } });
  vi.stubGlobal('fetch', vi.fn(async (r: Request) => reply(r.method === 'GET' ? signed : after)));
  render(<AssetBooks />);
  fireEvent.click(await screen.findByRole('button', { name: 'Change the account list' }));
  expect(screen.getByRole('listitem', { name: 'Motor Vehicles pool' })).toBeTruthy();
  fireEvent.click(screen.getByRole('combobox', { name: 'Type of asset for Motor Vehicles pool' }));
  fireEvent.click(screen.getByRole('option', { name: 'Office equipment' }));
  fireEvent.click(screen.getByRole('button', { name: 'Confirm the account list' }));
  expect(await screen.findByText(/The account list changed after Sample Lead reviewed this schedule/)).toBeTruthy();
  expect(screen.queryByText(/The books changed after/)).toBeNull();
});

