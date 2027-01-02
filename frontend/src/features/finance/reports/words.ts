import type { Kind } from './service';

export const names: Record<Kind, string> = {
  accounts: 'Management accounts', units: 'Business-unit financials',
  receivables: 'Receivables', forecast: 'Cash forecast',
};

export const PERIOD = /^\d{4}-(0[1-9]|1[0-2])$/;

/** "2026-11" as a person says it: "November 2026". */
export const monthName = (period: string) =>
  PERIOD.test(period) ? new Intl.DateTimeFormat('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(period + '-01')) : period;

/** A name inside a sentence: only its first letter changes, so “Staff costs from HR” keeps HR. */
export const midSentence = (title: string) => title.charAt(0).toLowerCase() + title.slice(1);
