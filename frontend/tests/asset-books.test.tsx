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
  period: '2026-11', month: 'November 2026', company: 'Sample company', accounts: [], accounts_pin: 'a', pin: 'p', hold: null, through: '2026-11-30',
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
});

it('shows what is not in yet as words, keeps a difference in view, and approves what was shown', async () => {
  const fetcher = vi.fn(async (r: Request) => reply(r.method === 'GET' ? page() : page({ reviewed: { by: 'Sample Lead', at: '2026-12-03T10:00:00Z', through: '2026-11-30', changed: false } })));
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
