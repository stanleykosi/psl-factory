// The revenue block's figures as the page writes them. Money stays a decimal string from the API; numbers are made only to
// draw the chart and to work out a percentage. An unknown figure (null) is "Not available", never 0.
import { groupDigits } from '@/components';

import type { Overview } from './types';

export type Revenue = NonNullable<Overview['revenue']>;
export type Figure = Revenue['totals']['received'];
export type Source = Revenue['sources'][number];
export type Point = Revenue['series'][number];
export type FigureKey = 'received' | 'invoiced' | 'still_owed' | 'signed';

export const NOT_AVAILABLE = 'Not available';

export const PERIOD_TABS = [
  { key: '7d', label: '7 days' },
  { key: 'today', label: 'Today' },
  { key: '30d', label: '30 days' },
  { key: 'quarter', label: 'This quarter' },
  { key: 'year', label: 'This year' },
  { key: 'custom', label: 'Custom' },
] as const;
// The board's order: Today first.
export const TABS = [PERIOD_TABS[1], PERIOD_TABS[0], ...PERIOD_TABS.slice(2)];
export type PeriodKey = (typeof PERIOD_TABS)[number]['key'];
export const isPeriod = (value: string | null): value is PeriodKey => PERIOD_TABS.some((t) => t.key === value);

/** "₦8,700,000": whole naira when there are no kobo, else exactly as given. Unknown is "Not available". */
export function naira(value: string | null | undefined): string {
  if (value === null || value === undefined || value === '') return NOT_AVAILABLE;
  const raw = value.trim();
  if (!/^-?\d+(\.\d+)?$/.test(raw)) return NOT_AVAILABLE;
  const [whole, frac = ''] = raw.split('.');
  const kept = /^0*$/.test(frac) ? '' : `.${frac.replace(/0+$/, '').padEnd(2, '0')}`;
  const negative = whole.startsWith('-');
  return `${negative ? '-' : ''}₦${groupDigits(negative ? whole.slice(1) : whole)}${kept}`;
}

/** "₦33.8M": the axis and chart labels. */
export function nairaShort(n: number): string {
  const abs = Math.abs(n);
  const [div, unit] = abs >= 1e9 ? [1e9, 'B'] : abs >= 1e6 ? [1e6, 'M'] : abs >= 1e3 ? [1e3, 'K'] : [1, ''];
  const x = n / div;
  return `₦${Number.isInteger(x) || abs >= 100 * div ? Math.round(x) : x.toFixed(1)}${unit}`;
}

export type Change = { direction: 'up' | 'down' | 'flat' | 'new'; percent: number | null; before: string };

/** The change against the earlier figure; null when either figure is unknown. An earlier figure of 0 has no percentage ("new"). */
export function changeOf(figure: { value: string | null; previous: string | null } | undefined): Change | null {
  if (!figure || figure.value === null || figure.previous === null) return null;
  const now = Number(figure.value);
  const before = Number(figure.previous);
  if (!Number.isFinite(now) || !Number.isFinite(before)) return null;
  const text = naira(figure.previous);
  if (before === 0) return { direction: now === 0 ? 'flat' : 'new', percent: null, before: text };
  const percent = Math.round((Math.abs(now - before) / Math.abs(before)) * 100);
  return { direction: now === before || percent === 0 ? 'flat' : now > before ? 'up' : 'down', percent, before: text };
}

/** More is good for Received, Invoiced and Signed (green); more Still owed is bad (brick red). A fall is the other colour. */
export function changeTone(change: Change, key: FigureKey): 'good' | 'bad' | 'neutral' {
  if (change.direction === 'flat') return 'neutral';
  const more = change.direction === 'up' || change.direction === 'new';
  return (key === 'still_owed') === more ? 'bad' : 'good';
}

export const previousLabel = (days: number) => (days === 1 ? 'the previous day' : `the previous ${days} days`);

export function changeLabel(change: Change, days: number): string {
  const what = change.direction === 'new' ? 'New since' : change.direction === 'flat' ? 'No change on' : `${change.direction === 'up' ? 'Up' : 'Down'} ${change.percent}% on`;
  return `${what} ${previousLabel(days)}. Before: ${change.before}`;
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const parts = (day: string) => {
  const [y, m, d] = day.split('-').map(Number);
  return { y, m, d, weekday: WEEKDAYS[new Date(Date.UTC(y, m - 1, d)).getUTCDay()] };
};
/** "19 Apr" from "2027-04-19". */
export const dayMonth = (day: string) => {
  const p = parts(day);
  return `${p.d} ${MONTHS[p.m - 1]}`;
};
/** "20 Mar to 19 Apr 2027", with each year where the two differ; one day is "19 Apr 2027". */
export function rangeText(from: string, to: string): string {
  const a = parts(from);
  const b = parts(to);
  if (from === to) return `${dayMonth(to)} ${b.y}`;
  return `${dayMonth(from)}${a.y === b.y ? '' : ` ${a.y}`} to ${dayMonth(to)} ${b.y}`;
}
/** "Mon 19 Apr 2027" from a calendar day. */
export const weekdayDate = (day: string) => {
  const p = parts(day);
  return `${p.weekday} ${p.d} ${MONTHS[p.m - 1]} ${p.y}`;
};

const LAGOS = new Intl.DateTimeFormat('en-GB', { timeZone: 'Africa/Lagos', weekday: 'short', day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
/** "Mon 19 Apr, 09:10" (WAT), or with the year: "Mon 19 Apr 2027, 09:10". */
export function asOfText(iso: string, year = false): string {
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return NOT_AVAILABLE;
  const p = Object.fromEntries(LAGOS.formatToParts(at).map((x) => [x.type, x.value]));
  return `${p.weekday} ${p.day} ${p.month}${year ? ` ${p.year}` : ''}, ${p.hour}:${p.minute}`;
}

/** The sources a person can read figures for, and the ones not connected yet. */
export const connectedSources = (r: Revenue) => r.sources.filter((s) => s.connected);
export const leftOut = (r: Revenue) => r.sources.filter((s) => !s.connected);

/** "BaaS and Product subscriptions" from titles. */
export function listNames(names: string[]): string {
  return names.length < 2 ? (names[0] ?? '') : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;
}

/** The axis: a round step (1, 2 or 5 x 10^k) with 4 intervals at most, from 0 up to the first step above the highest value. */
export function niceAxis(max: number, intervals = 4): { step: number; top: number } {
  if (!(max > 0)) return { step: 1, top: intervals };
  const raw = max / intervals;
  const pow = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((m) => m * pow).find((s) => s >= raw) ?? pow * 10;
  return { step, top: Math.ceil(max / step) * step };
}

/** Moves labels apart vertically so no two are closer than `gap`, keeping their order; clamped to [min, max]. */
export function spread(ys: number[], gap: number, min: number, max: number): number[] {
  const order = ys.map((y, i) => [y, i] as const).sort((a, b) => a[0] - b[0]);
  const out = new Array<number>(ys.length);
  let last = min - gap;
  for (const [y, i] of order) {
    last = Math.max(y, last + gap);
    out[i] = last;
  }
  const over = out.length ? Math.max(...out) - max : 0;
  return over > 0 ? out.map((y) => y - over) : out;
}
