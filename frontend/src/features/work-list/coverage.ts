// What the server says about how complete a list is. Never a total, never "0" for an unknown.
import { formatDayTime } from '@/components';

import type { MoreState, WorkCoverage } from './types';

/** The deferred list holds at most 8, so 8 reads "8 or more". */
const DEFERRED_CAP = 8;

/** One secondary line each: as-of always, then the incomplete and still-being-checked notes when they apply. */
export function coverageNotes(coverage: WorkCoverage, asOf: string): string[] {
  const notes = [`As of ${formatDayTime(asOf)}`];
  if (coverage.limited) notes.push('This list may be incomplete. Some work could not be checked yet.');
  const n = coverage.deferredCount;
  if (n > 0) notes.push(n >= DEFERRED_CAP ? `${DEFERRED_CAP} or more items are still being checked.` : n === 1 ? '1 more item is still being checked.' : `${n} more items are still being checked.`);
  return notes;
}

/** "{n} shown", and "so far" while the server has more pages. */
export function shownText(rows: number, more: MoreState): string {
  return more === 'done' ? `${rows} shown` : `${rows} shown so far`;
}

/** The toolbar count: "6 OF 28" when the server marks the total complete, otherwise what is loaded, "8+" while more may follow. Never 0 for unknown. */
export function countText(loaded: number, more: boolean, total: number | null, totalComplete: boolean, unit = 'ITEMS'): string {
  if (!totalComplete || total === null) return `${loaded}${more ? '+' : ''} ${unit}`;
  return loaded >= total ? `${total} ${unit}` : `${loaded} OF ${total} ${unit}`;
}

const MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];

/** The verified-month choices: this month (as the server's clock says, Lagos time) and the five before it, newest first. */
export function recentMonths(asOf: string, count = 6): { value: string; label: string }[] {
  const parts = new Intl.DateTimeFormat('en-GB', { timeZone: 'Africa/Lagos', year: 'numeric', month: '2-digit' }).formatToParts(new Date(asOf));
  const year = Number(parts.find((p) => p.type === 'year')?.value);
  const month = Number(parts.find((p) => p.type === 'month')?.value);
  return Array.from({ length: count }, (_, i) => {
    const index = month - 1 - i;
    const y = year + Math.floor(index / 12);
    const m = ((index % 12) + 12) % 12;
    return { value: `${y}-${String(m + 1).padStart(2, '0')}`, label: i === 0 ? 'This month' : `${MONTH_NAMES[m]} ${y}` };
  });
}
