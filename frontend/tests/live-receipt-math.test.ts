// 7 Dec 2026: the receipt figures of the station pages: unknown stays unknown, never 0.
import { describe, expect, it } from 'vitest';

import { amountOf, dailyRate, naira, rowCost, saving, totals } from '@/features/costing/receipt';

const role = (role_key: string, people: string, days_each: string) => ({ role_key, people, days_each, reason: '', proposed_by: 'person' as const });

describe('receipt figures', () => {
  it('works a row out from people, days and the daily rate', () => {
    expect(dailyRate('1320000.00', 22)).toBe(60000);
    expect(rowCost({ people: '2', days_each: '40' }, 100000)).toBe(8000000);
    expect(rowCost({ people: '', days_each: '40' }, 100000)).toBeNull();
    expect(rowCost({ people: '1', days_each: '40' }, null)).toBeNull();
    expect(dailyRate(null, 22)).toBeNull();
  });
  it('totals team days and cost, and is unknown while any row or running cost is', () => {
    const daily = { a: 60000, b: 100000 };
    const t = totals([role('a', '1', '60'), role('b', '2', '40')], daily, { x: '750000' });
    expect(t).toEqual({ days: 140, teamCost: 11600000, running: 750000, subtotal: 12350000 });
    expect(totals([role('a', '1', '60')], daily, { x: '' }).running).toBeNull();
    expect(totals([role('a', '1', '60'), role('zz', '1', '5')], daily, {}).teamCost).toBeNull();
  });
  it('writes naira, the saving and an unknown amount plainly', () => {
    expect(naira(20490000)).toBe('₦20,490,000');
    expect(naira(-2000000)).toBe('−₦2,000,000');
    expect(naira(null)).toBe('Unknown');
    expect(saving(20490000, 22490000)).toBe(-2000000);
    expect(saving(null, 1)).toBeNull();
    expect(amountOf('₦27,946,800')).toBe(27946800);
    expect(amountOf('abc')).toBeNull();
  });
});
