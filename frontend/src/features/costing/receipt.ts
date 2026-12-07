// 7 Dec 2026 (CON-SP-F, "Live receipt"): the figures the station receipts show as the PM changes a row, worked out here from the rows and the
// project's rates (GET /work/{id}/project-rates) so the receipt can update before anything is saved. A figure that cannot be worked out is
// null and reads Unknown, never 0; what is saved and what the server calculates are the server's. Pure functions, no network.
import { UNKNOWN } from '@/components';

import type { RoleRow } from './sow';

const WHOLE = /^\d{1,3}$/;
const DAYS = /^(\d{1,4})(?:\.(\d{1,3}))?$/;

/** People x days each in thousandths of a day, or null while either is not a number yet. */
export function thousandthsOf(r: Pick<RoleRow, 'people' | 'days_each'>): number | null {
  const days = DAYS.exec(r.days_each.trim());
  if (!WHOLE.test(r.people.trim()) || !days) return null;
  return parseInt(r.people, 10) * (parseInt(days[1], 10) * 1000 + parseInt((days[2] ?? '').padEnd(3, '0'), 10));
}

/**
 * The daily rate of a role, in naira; null when it is unknown. A card of daily rates (7 Dec 2026, `rate_unit` "day") gives it as it is;
 * a monthly card gives the monthly rate over the card's working days.
 */
export function dailyRate(rate: string | null | undefined, workingDays: number | null | undefined, unit: 'day' | 'month' | null = 'month'): number | null {
  if (!rate) return null;
  const n = Number(rate.replace(/,/g, ''));
  if (!Number.isFinite(n)) return null;
  if (unit === 'day') return n;
  return workingDays && workingDays > 0 ? n / workingDays : null;
}

/** One row's cost in naira, to the kobo, or null while the days or the rate are not known. */
export function rowCost(r: Pick<RoleRow, 'people' | 'days_each'>, daily: number | null): number | null {
  const t = thousandthsOf(r);
  return t === null || daily === null ? null : Math.round((daily * t) / 10) / 100;
}

export type Totals = { days: number | null; teamCost: number | null; running: number | null; subtotal: number | null };

const AMOUNT = /^\d{1,15}(\.\d{1,2})?$/;

/** Team days (whole days or thousandths summed), team cost, running costs and their sum, each null while unknown. */
export function totals(roles: RoleRow[], daily: Record<string, number | null>, runningCosts: Record<string, string>): Totals {
  let days: number | null = 0;
  let cost: number | null = 0;
  for (const r of roles) {
    const t = thousandthsOf(r);
    days = days === null || t === null ? null : days + t;
    const c = rowCost(r, daily[r.role_key] ?? null);
    cost = cost === null || c === null ? null : cost + c;
  }
  const values = Object.values(runningCosts);
  const running = values.length > 0 && values.every((v) => AMOUNT.test(v.trim())) ? values.reduce((s, v) => s + Number(v), 0) : null;
  return { days: days === null ? null : days / 1000, teamCost: cost === null ? null : Math.round(cost * 100) / 100, running, subtotal: cost !== null && running !== null ? Math.round((cost + running) * 100) / 100 : null };
}

/** "₦3,600,000" or "₦1,250.50"; null reads Unknown. */
export function naira(n: number | null): string {
  if (n === null) return UNKNOWN;
  const text = Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: Number.isInteger(n) ? 0 : 2, maximumFractionDigits: 2 });
  return `${n < 0 ? '−' : ''}₦${text}`;
}

/** "263" or "243.5". */
export const daysText = (n: number | null) => (n === null ? UNKNOWN : String(Math.round(n * 1000) / 1000));

/** The saving against Tola's team cost: what the PM's rows cost less than hers (negative when they cost more); null while either is unknown. */
export const saving = (mine: number | null, tolas: number | null) => (mine === null || tolas === null ? null : Math.round((mine - tolas) * 100) / 100);

/** A money string as the API gives it ("27946800.00" or "₦27,946,800") in naira, or null when it is not one. */
export function amountOf(text: string | null | undefined): number | null {
  if (!text) return null;
  const raw = text.replace(/[₦,\s]/g, '');
  return /^-?\d+(\.\d+)?$/.test(raw) ? Number(raw) : null;
}
