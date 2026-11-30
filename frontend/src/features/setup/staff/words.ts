// What the staff rows say, in plain words (SCR-21). Pure; the views draw it. Days are Africa/Lagos days, as the rest of Setup.
import { formatClock, formatDate, formatDayMonth } from '@/components';

import { lagosToday } from '../format';
import type { Invitation } from './api';

const WEEKDAY = new Intl.DateTimeFormat('en-GB', { timeZone: 'Africa/Lagos', weekday: 'long' });
const DAY = 86_400_000;
const dayNumber = (iso: string) => Date.UTC(Number(iso.slice(0, 4)), Number(iso.slice(5, 7)) - 1, Number(iso.slice(8, 10))) / DAY;

/** "Today 10:44", "Yesterday", the weekday within the last week, then "23 Nov 2026"; "Never signed in" when there is no time (null is not a date). */
export function lastSignedIn(value: string | null, now: Date): string {
  if (!value) return 'Never signed in';
  const ago = dayNumber(lagosToday(now)) - dayNumber(lagosToday(new Date(value)));
  if (ago === 0) return `Today ${formatClock(value)}`;
  if (ago === 1) return 'Yesterday';
  if (ago > 1 && ago < 7) return WEEKDAY.format(new Date(value));
  return formatDate(value);
}

/** "DEACTIVATED 30 Oct", or just "DEACTIVATED" when the server sent no date. */
export const deactivatedText = (at: string | null) => (at ? `DEACTIVATED ${formatDayMonth(at)}` : 'DEACTIVATED');

/** "Invite sent today" under one whole day, then "Invite sent N days ago" (N whole days). */
export function inviteSent(createdAt: string, now: Date): string {
  const days = Math.floor((now.getTime() - new Date(createdAt).getTime()) / DAY);
  if (days < 1) return 'Invite sent today';
  return `Invite sent ${days} ${days === 1 ? 'day' : 'days'} ago`;
}

/** How an invitation stands, from its status and `expires_at`. */
export function inviteState(row: Pick<Invitation, 'status' | 'expires_at'>): string {
  if (row.status === 'accepted') return 'Accepted';
  if (row.status === 'superseded') return 'Replaced by a newer invitation';
  return `${row.status === 'expired' ? 'Expired' : 'Expires'} ${formatDate(row.expires_at)}`;
}

export const peopleCount = (total: number) => `${total} ${total === 1 ? 'person' : 'people'}`;
