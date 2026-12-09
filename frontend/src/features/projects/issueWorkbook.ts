// The Issues tab's workbook card: what is linked, when it was last read, and the plain words for each state. Pure functions only.
import type { operations } from '@/api/live-schema';

export type WorkbookRead = operations['issues_workbook']['responses'][200]['content']['application/json'];

export type CardState =
  | { kind: 'linked'; name: string; checked: string; problem: string | null }
  | { kind: 'not_linked'; canLink: boolean }
  | { kind: 'missing_connection' };

export const MISSING_CONNECTION = 'PSL’s Microsoft 365 connection isn’t set up yet — upload a copy meanwhile.';

/** "just now", "5 minutes ago", "3 hours ago", "2 days ago"; "not checked yet" before the first read. */
export function ago(iso: string | null, now = new Date()): string {
  if (!iso) return 'not checked yet';
  const minutes = Math.max(0, Math.round((now.getTime() - new Date(iso).getTime()) / 60000));
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes} minute${minutes === 1 ? '' : 's'} ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `${hours} hour${hours === 1 ? '' : 's'} ago`;
  return `${Math.round(hours / 24)} days ago`;
}

export function cardOf(read: WorkbookRead, now = new Date()): CardState {
  if (read.link) {
    return { kind: 'linked', name: read.link.name, checked: ago(read.link.checked_at, now), problem: read.link.checked_at && !read.link.ok ? read.link.message || 'The last read did not work.' : null };
  }
  return read.connection === 'missing' ? { kind: 'missing_connection' } : { kind: 'not_linked', canLink: read.can_link };
}
