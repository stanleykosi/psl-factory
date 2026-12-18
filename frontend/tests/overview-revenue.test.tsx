// @vitest-environment jsdom
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { naira } from '@/features/finance/naira';
import { OverviewPage } from '@/features/overview/OverviewPage';
import { asOfText, changeLabel, changeOf, changeTone, nairaShort, niceAxis, rangeText, spread } from '@/features/overview/revenue';
import type { Overview } from '@/features/overview/types';
import { AppShell } from '@/shell/AppShell';

process.env.TZ = 'Africa/Lagos';

const nav = vi.hoisted(() => ({ search: '', push: vi.fn() }));
vi.mock('next/navigation', () => ({
  usePathname: () => '/overview',
  useSearchParams: () => new URLSearchParams(nav.search),
  useRouter: () => ({ replace: vi.fn(), push: nav.push, prefetch: vi.fn() }),
}));

const fixtures = join(__dirname, '../mock/fixtures');
const read = (path: string) => JSON.parse(readFileSync(join(fixtures, path), 'utf8'));
const OVERVIEW: Overview = read('floor/overview.json');
const COUNTS = read('floor/counts.json');
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });

let overview: Overview;
let calls: URL[];
let media: Record<string, boolean>;

beforeEach(() => {
  nav.push.mockClear();
  nav.search = '';
  overview = structuredClone(OVERVIEW);
  calls = [];
  media = {};
  vi.stubGlobal('matchMedia', (q: string) => ({ matches: media[q] ?? false, media: q, addEventListener: () => {}, removeEventListener: () => {} }));
  vi.stubGlobal(
    'fetch',
    vi.fn(async (request: Request) => {
      const url = new URL(request.url);
      if (url.pathname === '/api/v1/me') return json(read('me.finance_lead.json'));
      calls.push(url);
      return json(url.pathname === '/api/v1/work/counts' ? COUNTS : overview);
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

async function open() {
  render(
    <AppShell>
      <OverviewPage />
    </AppShell>,
  );
  await screen.findByRole('region', { name: 'Revenue headline' });
}

describe('the revenue figures', () => {
  it('writes naira whole when there are no kobo, exactly otherwise, and unknown as "Not available"', () => {
    expect(naira('8700000.00')).toBe('₦8,700,000');
    expect(naira('1234.50')).toBe('₦1,234.50');
    expect(naira('0.00')).toBe('₦0');
    expect(naira(null)).toBe('Not available');
    expect(naira('x')).toBe('Not available');
    expect(nairaShort(33_840_000)).toBe('₦33.8M');
    expect(nairaShort(10_000_000)).toBe('₦10M');
  });

  it('works out the change against the same-length period before, with no percentage for an earlier 0 and none when unknown', () => {
    expect(changeOf({ value: '8700000.00', previous: '6100000.00' })).toEqual({ direction: 'up', percent: 43, before: '₦6,100,000' });
    expect(changeOf({ value: '50.00', previous: '100.00' })?.direction).toBe('down');
    expect(changeOf({ value: '50.00', previous: '0.00' })).toMatchObject({ direction: 'new', percent: null });
    expect(changeOf({ value: '50.00', previous: null })).toBeNull();
    expect(changeOf({ value: null, previous: '5.00' })).toBeNull();
    expect(changeLabel(changeOf({ value: '8700000.00', previous: '6100000.00' })!, 30)).toBe('Up 43% on the previous 30 days. Before: ₦6,100,000');
  });

  it('colours more Received, Invoiced and Signed green and more Still owed brick red', () => {
    const up = changeOf({ value: '2.00', previous: '1.00' })!;
    const down = changeOf({ value: '1.00', previous: '2.00' })!;
    expect([changeTone(up, 'received'), changeTone(up, 'invoiced'), changeTone(up, 'signed'), changeTone(up, 'still_owed')]).toEqual(['good', 'good', 'good', 'bad']);
    expect([changeTone(down, 'received'), changeTone(down, 'still_owed')]).toEqual(['bad', 'good']);
  });

  it('writes dates and the as-of time as the board does', () => {
    expect(rangeText('2026-10-25', '2026-11-23')).toBe('25 Oct to 23 Nov 2026');
    expect(rangeText('2026-12-20', '2027-01-03')).toBe('20 Dec 2026 to 3 Jan 2027');
    expect(asOfText('2026-11-23T09:30:00Z')).toBe('Mon 23 Nov, 10:30');
  });

  it('draws a round axis and keeps direct labels apart', () => {
    expect(niceAxis(33_840_000)).toEqual({ step: 10_000_000, top: 40_000_000 });
    expect(spread([10, 12, 14], 36, 0, 300)).toEqual([10, 46, 82]);
  });
});

describe('the page', () => {
  it('reads the period from the address and sends it to GET /overview', async () => {
    nav.search = 'period=custom&from=2026-11-01&to=2026-11-10';
    await open();
    const sent = calls.find((u) => u.pathname === '/api/v1/overview')!;
    expect(sent.searchParams.get('period')).toBe('custom');
    expect(sent.searchParams.get('from')).toBe('2026-11-01');
    expect(sent.searchParams.get('to')).toBe('2026-11-10');
    expect(screen.getByRole('tab', { name: 'Custom' }).getAttribute('aria-selected')).toBe('true');
  });

  it('offers the six periods as links that carry the period in the address, 30 days chosen by default', async () => {
    await open();
    const tabs = within(screen.getByRole('tablist', { name: 'Period' })).getAllByRole('tab');
    expect(tabs.map((t) => t.textContent)).toEqual(['Today', '7 days', '30 days', 'This quarter', 'This year', 'Custom']);
    // Custom is not a link: it opens the range picker
    expect(tabs.map((t) => t.getAttribute('href'))).toEqual([...['today', '7d', '30d', 'quarter', 'year'].map((p) => `/overview?period=${p}`), null]);
    expect(tabs.map((t) => t.getAttribute('aria-selected'))).toEqual(['false', 'false', 'true', 'false', 'false', 'false']);
  });

  it('Custom opens the range picker from the tab; Apply goes to the address with the chosen days', async () => {
    await open();
    fireEvent.click(screen.getByRole('tab', { name: 'Custom' }));
    fireEvent.click(screen.getAllByRole('gridcell', { name: /^3 \w+ \d{4}/ })[0]);
    fireEvent.click(screen.getAllByRole('gridcell', { name: /^9 \w+ \d{4}/ })[0]);
    fireEvent.click(screen.getByRole('button', { name: 'Apply' }));
    expect(nav.push).toHaveBeenCalledTimes(1);
    expect(nav.push.mock.calls[0][0]).toMatch(/^\/overview\?period=custom&from=\d{4}-\d{2}-03&to=\d{4}-\d{2}-09$/);
  });

  it('Custom opens on the previous and current month and strikes through days after today', async () => {
    await open();
    fireEvent.click(screen.getByRole('tab', { name: 'Custom' }));
    const now = new Date();
    const month = (offset: number) => new Date(now.getFullYear(), now.getMonth() + offset, 1).toLocaleDateString('en-GB', { month: 'long', year: 'numeric' });
    expect(screen.getAllByRole('grid').map((g) => g.getAttribute('aria-label'))).toEqual([month(-1), month(0)]);
    const tomorrow = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
    if (tomorrow.getMonth() === now.getMonth()) {
      const name = tomorrow.toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' });
      const cell = screen.getByRole('gridcell', { name: new RegExp(`^${name}`) });
      expect(cell.getAttribute('aria-disabled')).toBe('true');
      expect(cell.getAttribute('aria-label')).toContain('Revenue can’t be in the future');
    }
  });

  it('with a custom period the box shows the chosen range', async () => {
    nav.search = 'period=custom&from=2026-11-01&to=2026-11-10';
    await open();
    expect(screen.getByRole('button', { name: /Custom dates/ }).textContent).toContain('1 Nov – 10 Nov 2026');
  });

  it('says what the figures cover and leaves unconnected sources out, not as ₦0', async () => {
    await open();
    expect(screen.getByText('1 of 3 sources connected')).toBeTruthy();
    expect(screen.getByText(/Covers PM projects only\. BaaS and Product subscriptions are not connected yet, so they are left out, not counted as ₦0\./)).toBeTruthy();
    expect(screen.getByText('25 Oct to 23 Nov 2026')).toBeTruthy();
  });

  it('shows Received with its change and the three tiles, each change carrying the earlier figure', async () => {
    await open();
    const headline = screen.getByRole('region', { name: 'Revenue headline' });
    expect(within(headline).getAllByText('₦8,700,000')).toHaveLength(2);
    const change = within(headline).getByLabelText('Up 43% on the previous 30 days. Before: ₦6,100,000');
    expect(change.getAttribute('title')).toBe('Before: ₦6,100,000');
    expect(change.querySelector('path')!.getAttribute('d')).toBe('M7 2.2 12.6 11.4H1.4z');
    expect(change.className).toContain('ov-change--good');
    const owed = within(headline).getByLabelText('Up 111% on the previous 30 days. Before: ₦11,900,000');
    expect(owed.className).toContain('ov-change--bad');
    expect(within(headline).getByText('Overdue · 2 clients')).toBeTruthy();
    expect(within(headline).getByText('₦17,640,000 overdue')).toBeTruthy();
    expect(within(headline).getByText('7 invoices sent')).toBeTruthy();
    expect(within(headline).getByText('2 new contracts won')).toBeTruthy();
    expect(within(headline).getByText(/^Changes compare with the previous 30 days, 25 Sep to 24 Oct 2026\./).textContent).toContain('Recognised revenue: PSL to confirm.');
    expect(within(headline).getByRole('img', { name: /^Running total of received and invoiced over 30 days/ })).toBeTruthy();
  });

  it('lists a source per row; unconnected ones say so with a Setup link and show no figures', async () => {
    await open();
    const sources = screen.getByRole('region', { name: 'Sources' });
    const rows = sources.querySelectorAll('.ov-srow:not(.ov-srow--head)');
    expect(rows).toHaveLength(3);
    expect(within(rows[0] as HTMLElement).getByText('PM projects')).toBeTruthy();
    expect(rows[0].getAttribute('href')).toBe('/clients');
    for (const row of [rows[1], rows[2]] as HTMLElement[]) {
      expect(within(row).getByText('Not connected yet')).toBeTruthy();
      expect(within(row).getByRole('link', { name: 'Setup' }).getAttribute('href')).toBe('/setup');
      expect(row.textContent).not.toMatch(/₦/);
    }
    expect(within(sources).getByText(/^Adding a revenue line adds one row here\./)).toBeTruthy();
  });

  it('writes an unknown figure as "Not available", never ₦0', async () => {
    overview.revenue!.totals.signed = { value: null, previous: null };
    overview.revenue!.totals.overdue = { value: null, previous: null };
    await open();
    const headline = screen.getByRole('region', { name: 'Revenue headline' });
    expect(within(headline).getAllByText('Not available').length).toBeGreaterThan(0);
    expect(within(headline).getByText('Overdue: Not available')).toBeTruthy();
    expect(headline.textContent).not.toMatch(/Signed.*₦0\b/);
  });

  it('shows a fall as a downward triangle', async () => {
    overview.revenue!.totals.received = { value: '1000000.00', previous: '2000000.00' };
    await open();
    const change = within(screen.getByRole('region', { name: 'Revenue headline' })).getByLabelText('Down 50% on the previous 30 days. Before: ₦2,000,000');
    expect(change.querySelector('svg')!.getAttribute('style')).toContain('rotate(180deg)');
  });

  it('shows no revenue to someone who may not read project money, and keeps the rest', async () => {
    overview.revenue = null;
    render(
      <AppShell>
        <OverviewPage />
      </AppShell>,
    );
    await screen.findByText('Revenue figures are open to leadership and Finance.');
    expect(screen.queryByRole('region', { name: 'Revenue headline' })).toBeNull();
    expect(screen.queryByRole('tablist', { name: 'Period' })).toBeNull();
    expect(screen.getByRole('region', { name: 'Work in progress' })).toBeTruthy();
  });

  it('on a phone stacks the figures and gives each source a card', async () => {
    media['(max-width: 719.98px)'] = true;
    await open();
    expect(document.querySelectorAll('.ov-card-row')).toHaveLength(3);
    expect(screen.getByRole('img', { name: /^Running total of received and invoiced/ }).getAttribute('viewBox')).toBe('0 0 346 260');
  });
});
