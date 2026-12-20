// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { ExecutivePulse } from '@/features/overview/ExecutivePulse';
import type { Revenue } from '@/features/overview/revenue';
import type { WorkCounts } from '@/features/overview/types';
import type { useMe } from '@/shell/AppShell';

type Me = ReturnType<typeof useMe>;

const ME_CEO = {
  name: 'CEO User',
  destinations: [
    { key: 'overview', title: 'Overview', url: '/overview', available: true },
    { key: 'finance_reports', title: 'Finance', url: '/finance/reports', available: true },
  ],
  startable_lines: [],
  csrf_token: 'tok',
  assistant_agents: ['tola', 'chidi'],
  positions: [{ name: 'CEO', role: 'ceo', mode: 'lead' }],
} as unknown as Me;

const REVENUE: Revenue = {
  as_of: '2026-12-20T09:00:00Z',
  period: { key: '30d', from: '2026-11-21', to: '2026-12-20', days: 30, previous_from: '2026-10-22', previous_to: '2026-11-20' },
  coverage: { connected: 2, total: 4, workspaces: 3, other_currency_left_out: 0 },
  totals: {
    received: { value: '15000000.00', previous: '10000000.00' },
    invoiced: { value: '20000000.00', previous: '18000000.00' },
    still_owed: { value: '5000000.00', previous: '4000000.00' },
    signed: { value: '25000000.00', previous: '20000000.00' },
    overdue: { value: '1200000.00', previous: null },
    invoices_sent: 5,
    overdue_clients: 1,
    contracts_won: 3,
  },
  sources: [],
  series: [],
};

const COUNTS: WorkCounts = {
  as_of: '2026-12-20T09:00:00Z',
  evaluated: 9,
  limited: false,
  verified_month: '2026-12',
  queues: [
    { key: 'active', observed: 9, total: 9 },
    { key: 'waiting', observed: 3, total: 3 },
    { key: 'decisions', observed: 4, total: 4 },
  ],
  lines: [],
};

describe('ExecutivePulse', () => {
  it('shows Money on the table, Collection rate, Delivery & decisions, and Scheduled briefings with live figures', () => {
    render(<ExecutivePulse me={ME_CEO} revenue={REVENUE} counts={COUNTS} />);
    expect(screen.getByText('Executive pulse')).toBeTruthy();
    expect(screen.getByText('Money on the table')).toBeTruthy();
    expect(screen.getByText('₦5,000,000')).toBeTruthy();
    expect(screen.getByText(/₦5,000,000 signed not yet invoiced/)).toBeTruthy();
    expect(screen.getByText('75%')).toBeTruthy();
    expect(screen.getByText('7')).toBeTruthy();
    expect(screen.getByText('Mondays · 08:00 WAT')).toBeTruthy();
    expect(screen.getByText(/Executive Weekly Pulse/)).toBeTruthy();
  });

  it('displays Not available when revenue figures are null, never ₦0 or 0%', () => {
    const unknownRev: Revenue = {
      ...REVENUE,
      totals: {
        received: { value: null, previous: null },
        invoiced: { value: null, previous: null },
        still_owed: { value: null, previous: null },
        signed: { value: null, previous: null },
        overdue: { value: null, previous: null },
        invoices_sent: null,
        overdue_clients: null,
        contracts_won: null,
      },
    };
    render(<ExecutivePulse me={ME_CEO} revenue={unknownRev} counts={null} />);
    expect(screen.getAllByText('Not available').length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByText('₦0')).toBeNull();
    expect(screen.queryByText('0%')).toBeNull();
  });
});
