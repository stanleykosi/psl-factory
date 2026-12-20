import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { ExecutivePulse } from '@/features/overview/ExecutivePulse';
import type { Revenue } from '@/features/overview/revenue';
import type { Me } from '@/shell/AppShell';

const ME_CEO: Me = {
  name: 'CEO User',
  work_desk_url: '/my-work',
  destinations: [
    { key: 'overview', title: 'Overview', url: '/overview', django_url: '/overview', available: true },
    { key: 'finance_reports', title: 'Finance', url: '/finance/reports', django_url: '/finance/reports', available: true },
  ],
  startable_lines: [],
  csrf_token: 'tok',
  assistant_agents: ['tola', 'chidi'],
  positions: [{ name: 'CEO', role: 'ceo', mode: 'lead' }],
};

const REVENUE: Revenue = {
  as_of: '2026-12-20T09:00:00Z',
  period: { key: '30d', from: '2026-11-21', to: '2026-12-20', days: 30 },
  coverage: { connected: 2, total: 4, other_currency_left_out: 0 },
  totals: {
    received: { value: '15000000.00', previous: '10000000.00' },
    invoiced: { value: '20000000.00', previous: '18000000.00' },
    still_owed: { value: '5000000.00', previous: '4000000.00' },
    signed: { value: '25000000.00', previous: '20000000.00' },
  },
  sources: [],
  series: [],
};

describe('ExecutivePulse', () => {
  it('shows Money on the table, Collection rate, Delivery & decisions, and Scheduled briefings with live figures', () => {
    render(
      <ExecutivePulse
        me={ME_CEO}
        revenue={REVENUE}
        counts={{ total: 9, waiting: 3, mine: 2, decisions: 4, by_line: [] }}
      />,
    );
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
      },
    };
    render(<ExecutivePulse me={ME_CEO} revenue={unknownRev} counts={null} />);
    expect(screen.getAllByText('Not available').length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByText('₦0')).toBeNull();
    expect(screen.queryByText('0%')).toBeNull();
  });
});
