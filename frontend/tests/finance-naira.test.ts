import { describe, expect, it } from 'vitest';

import { money, naira } from '@/features/finance/naira';

import { naira as reportNaira } from '@/features/finance/reports/service';

it('uses the Finance formatter for reports without inventing a zero', () => {
  for (const v of ['', '   ', '-', 'N/A', 0, null]) expect(reportNaira(v)).toBe('Unavailable');
  expect(reportNaira('0')).toBe('₦0.00');
  expect(reportNaira('150.00')).toBe('₦150.00');
  for (const v of ['-1500.20', '0.12345678']) expect(reportNaira(v)).toBe(naira(v));
});

describe('the one naira helper', () => {
  it('writes whole naira without kobo and keeps kobo when there are any', () => {
    expect(naira('8700000.00')).toBe('₦8,700,000');
    expect(naira('1234.5')).toBe('₦1,234.50');
    expect(naira('96,000')).toBe('₦96,000');
    expect(naira('-1500.25')).toBe('−₦1,500.25');
    expect(naira('0.00')).toBe('₦0');
  });

  it('never turns an unknown amount into ₦0: it reads as the words the screen gives, else "Not available"', () => {
    for (const unknown of [null, undefined, 4000, false, {}, ['123'], '', 'x', '12abc', '1.2.3', '4,00', '1,,000']) {
      expect(naira(unknown)).toBe('Not available');
      expect(naira(unknown, 'Unknown')).toBe('Unknown');
      expect(naira(unknown, '')).toBe('');
    }
  });

  it('keeps another currency’s code', () => {
    expect(money('1200', 'USD')).toBe('USD 1,200');
    expect(money('1200', 'NGN')).toBe('₦1,200');
    expect(money(null, 'USD', 'Unknown')).toBe('Unknown');
  });
});
