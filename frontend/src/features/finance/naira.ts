// The one way Finance screens write an amount in naira: "₦8,700,000" with kobo only when there are any ("₦1,234.50"). The amount is a
// decimal string as the API sends it and is never worked out as a number. An amount that is missing or unreadable is never ₦0: it reads
// as `unknown` ("Not available" unless the screen has its own plain words, or '' for a blank).
import { groupDigits } from '@/components';

export const NOT_AVAILABLE = 'Not available';

export function naira(value: unknown, unknown: string = NOT_AVAILABLE): string {
  if (typeof value !== 'string') return unknown;
  const text = value.trim();
  if (!/^-?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?$/.test(text)) return unknown;
  const raw = text.replace(/,/g, '');
  const negative = raw.startsWith('-');
  const [whole, frac = ''] = (negative ? raw.slice(1) : raw).split('.');
  const kobo = /^0*$/.test(frac) ? '' : `.${frac.replace(/0+$/, '').padEnd(2, '0')}`;
  const zero = /^0*$/.test(whole) && kobo === '';
  return `${negative && !zero ? '−' : ''}₦${groupDigits(whole)}${kobo}`;
}

/** The same for an amount in another currency, which keeps its code ("USD 1,200"); naira when the currency is NGN. */
export function money(value: string | null | undefined, currency: string, unknown: string = NOT_AVAILABLE): string {
  if (currency === 'NGN') return naira(value, unknown);
  const shown = naira(value, '');
  return shown === '' ? unknown : `${currency} ${shown.replace('₦', '')}`;
}
