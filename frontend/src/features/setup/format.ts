// Dates for Setup, in Africa/Lagos.
import { formatDayMonth } from '@/components';

const LAGOS = new Intl.DateTimeFormat('en-GB', { timeZone: 'Africa/Lagos', year: 'numeric', month: '2-digit', day: '2-digit' });

function lagosParts(value: Date) {
  const parts = Object.fromEntries(LAGOS.formatToParts(value).map((p) => [p.type, p.value]));
  return { year: parts.year, month: parts.month, day: parts.day };
}

/** Today in Africa/Lagos as YYYY-MM-DD (the Starts default the board draws). */
export function lagosToday(now = new Date()): string {
  const { year, month, day } = lagosParts(now);
  return `${year}-${month}-${day}`;
}

/** "12 Nov", "01 Oct" in Africa/Lagos, as the Setup boards write it, with the year added outside the current Lagos year. */
export function boardDay(value: string, now = new Date()): string {
  const year = lagosParts(new Date(value)).year;
  return year === lagosParts(now).year ? formatDayMonth(value) : `${formatDayMonth(value)} ${year}`;
}

export const AREA_ROUTES: Record<string, string> = { finance: '/setup/rules/finance', delivery: '/setup/rules/delivery' };
