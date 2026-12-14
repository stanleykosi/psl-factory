import { describe, expect, it } from 'vitest';

import { barShares, chidiPoints } from '@/features/finance/stations/bu/model';
import { headcountShares, koboText } from '@/features/finance/stations/payroll/model';

describe('headcount shares', () => {
  it('rounds down in kobo and shows the leftover instead of giving it to a unit', () => {
    const out = headcountShares('1,000.00', [{ unit: 'A', staff: 1 }, { unit: 'B', staff: 1 }, { unit: 'C', staff: 1 }]);
    expect(out?.shares.map((s) => koboText(s.kobo))).toEqual(['₦333.33', '₦333.33', '₦333.33']);
    expect(koboText(out!.leftover)).toBe('₦0.01');
  });
  it('gives nothing for an unknown pool or no staff, never 0', () => {
    expect(headcountShares('', [{ unit: 'A', staff: 1 }])).toBeNull();
    expect(headcountShares('abc', [{ unit: 'A', staff: 1 }])).toBeNull();
    expect(headcountShares('100', [])).toBeNull();
  });
});

describe('chart', () => {
  it('draws only known figures and never turns unknown into 0', () => {
    const bars = barShares([{ unit: 'A', amount: '200' }, { unit: 'B', amount: null }, { unit: 'C', amount: '100' }]);
    expect(bars.map((b) => [b.unit, b.pct])).toEqual([['A', 100], ['C', 50]]);
  });
  it('writes points from known figures only and says which unit has none', () => {
    const points = chidiPoints([{ unit: 'A', amount: '200' }, { unit: 'B', amount: null }], (v) => `N${v}`);
    expect(points).toEqual(['A is the largest unit at N200.', 'B has no figure yet and is not drawn.']);
  });
});
