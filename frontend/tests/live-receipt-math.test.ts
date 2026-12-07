// 7 Dec 2026: the receipt figures of the station pages: unknown stays unknown, never 0.
import { describe, expect, it } from 'vitest';

import { rateSections, requestHeld, type RatesRead } from '@/features/costing/projectRates';
import { amountOf, dailyRate, naira, rowCost, saving, totals } from '@/features/costing/receipt';
import { indicativeWeeks, weekDays } from '@/features/costing/sow';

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

// 7 Dec 2026: the rule's rate unit (`rate_unit` on GET /work/{id}/project-rates): a card of daily rates or a monthly card.
const rates = (unit: 'day' | 'month', more: Partial<RatesRead> = {}): RatesRead => ({
  expected_revision: 9, case_revision: 89, rates_visible: true, currency: 'NGN', working_days: unit === 'month' ? 22 : null, rate_unit: unit,
  history: [], fixed: false, can_request: true, request_reason: null, note: null,
  roles: [{ key: 'developer', name: 'Developer', card_monthly: unit === 'month' ? '2200000.00' : '100000.00', project_monthly: unit === 'month' ? '2200000.00' : '100000.00', differs: false, in_force: null, waiting: null }],
  ...more,
});

describe('a daily or a monthly rate card', () => {
  it('uses a daily rate as it is, and divides a monthly rate by the working days', () => {
    expect(dailyRate('100000.00', null, 'day')).toBe(100000);
    expect(dailyRate('100000.00', 22, 'day')).toBe(100000);
    expect(dailyRate('2200000.00', 22, 'month')).toBe(100000);
    expect(dailyRate('2200000.00', null, 'month')).toBeNull();
    expect(dailyRate('', null, 'day')).toBeNull();
    expect(rowCost({ people: '1', days_each: '10' }, dailyRate('100000', null, 'day'))).toBe(1000000);
  });
  it('says "a day" with no working-days line on a daily card, and "a month" with them on a monthly one', () => {
    const daily = rateSections(rates('day'));
    expect(daily[0].title).toBe('Rates on this project');
    expect(JSON.stringify(daily)).toContain('₦100,000.00 a day (card rate)');
    expect(JSON.stringify(daily)).not.toContain('a month');
    const monthly = rateSections(rates('month'));
    expect(monthly[0].title).toBe('Rates on this project · 22 working days a month');
    expect(JSON.stringify(monthly)).toContain('₦2,200,000.00 a month (card rate)');
  });
  it('asks for the rate in the card’s unit', () => {
    const base = { role: 'developer', reason: 'Specialist', uploadId: 1 };
    expect(requestHeld({ ...base, monthly: '', unit: 'day' })).toBe('Enter the daily rate.');
    expect(requestHeld({ ...base, monthly: 'x', unit: 'day' })).toBe('Enter a daily rate such as 125000.');
    expect(requestHeld({ ...base, monthly: '', unit: 'month' })).toBe('Enter the monthly rate.');
    expect(requestHeld({ ...base, monthly: '125000', unit: 'day' })).toBeNull();
  });
  it('gives the indicative length from the working days, or an assumed 5-day week on a daily card', () => {
    const rows = [{ people: '1', days_each: '11' }, { people: '2', days_each: '4' }];
    expect(indicativeWeeks(rows, 22, 'month')).toBe(2);
    expect(weekDays(22, 'month')).toBe(5.5);
    expect(indicativeWeeks(rows, null, 'day')).toBe(3);
    expect(weekDays(null, 'day')).toBe(5);
    expect(indicativeWeeks(rows, null, 'month')).toBeNull();
    expect(indicativeWeeks([], null, 'day')).toBeNull();
  });
});
