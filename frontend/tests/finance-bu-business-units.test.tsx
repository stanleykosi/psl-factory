// @vitest-environment jsdom
// The Business-unit report's revenue and cost stations (15 Dec 2026): SaaS from the factory's own records with Why? naming the invoices and
// payments, a unit with no connected line as "Not connected yet" and never 0, and the unit count and shared-cost split as PSL to confirm.
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { BusinessUnitCount, BusinessUnitRevenue } from '@/features/finance/stations/bu/BusinessUnitRows';
import type { Read } from '@/features/finance/stations/bu/model';

type Units = NonNullable<Read['business_units']>;

const revenue = { line: 'pm-projects', projects: 2, first: '2026-11-01', last: '2026-11-30', invoiced: '1500.00', received: '700.00', left_out: 0, other_currency: 0, limited: false,
  invoices: [{ reference: 'INV-1', amount: '1000.00', day: '2026-11-03' }, { reference: 'INV-2', amount: '500.00', day: '2026-11-20' }],
  payments: [{ reference: 'bank tx-9', amount: '700.00', day: '2026-11-21' }] };
const units: Units = { confirmed: true, count: 2, connected: 1, period: '2026-11', shared_split: null,
  units: [{ name: 'SaaS', line_title: 'PM projects', connected: true, revenue, staff_cost: null }, { name: 'Studio', line_title: null, connected: false, revenue: null, staff_cost: null }] };

afterEach(cleanup);

describe('business units in the report', () => {
  it('shows SaaS invoiced and received and names the invoices and payments under Why?', () => {
    render(<BusinessUnitRevenue units={units} />);
    expect(screen.getByText('Business units · 2026-11')).toBeTruthy();
    expect(screen.getByText('₦1,500.00')).toBeTruthy();
    expect(screen.getByText('₦700.00')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Why? SaaS' }));
    expect(screen.getByText(/INV-1 ₦1,000.00 on 2026-11-03 · INV-2 ₦500.00 on 2026-11-20/)).toBeTruthy();
    expect(screen.getByText(/bank tx-9 ₦700.00 on 2026-11-21/)).toBeTruthy();
  });

  it('says Not connected yet for a unit with no line and shows no figure for it', () => {
    render(<BusinessUnitRevenue units={units} />);
    expect(screen.getAllByText('Not connected yet').length).toBeGreaterThan(0);
    expect(screen.getAllByText('₦1,500.00')).toHaveLength(1);
    expect(screen.queryByText('₦0.00')).toBeNull();
  });

  it('says a reader without project access has no figure, not 0', () => {
    render(<BusinessUnitRevenue units={{ ...units, units: [{ ...units.units[0], revenue: null }] }} />);
    expect(screen.getByText('Not available to you')).toBeTruthy();
  });

  it('keeps the unit count and the shared-cost split as PSL to confirm until they are set', () => {
    render(<BusinessUnitCount units={{ ...units, confirmed: false }} />);
    expect(screen.getByText('Not confirmed')).toBeTruthy();
    expect(screen.getByText('Not set')).toBeTruthy();
    expect(screen.getAllByText(/PSL to confirm/i).length).toBe(2);
    cleanup();
    render(<BusinessUnitCount units={units} />);
    expect(screen.getByText('2 set · 1 connected')).toBeTruthy();
  });
});
