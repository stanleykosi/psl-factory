// Delegation rows and the draft body, in plain words (SCR-13). Pure; the views draw and send them.
import type { DelegationItem, DraftBody } from './api';

const STATUS_WORDS: Record<DelegationItem['status'], string> = { scheduled: 'Upcoming', current_window: 'Active', expired: 'Ended' };
export const statusWord = (status: DelegationItem['status']) => STATUS_WORDS[status];

/** A name the API did not give is said so; nothing is guessed. */
export const personName = (name: string | null) => name ?? 'Person not listed';

/** Setup's day runs in Lagos (always +01:00): a date field's day becomes the start or the end of that day there. */
export const startOfDay = (date: string) => `${date}T00:00:00+01:00`;
export const endOfDay = (date: string) => `${date}T23:59:59+01:00`;

export type DraftEntries = { role: string; principal: number; delegate: number; starts: string; ends: string; reason: string; evidence: number };

/** The draft body: `effective` is the start, a blank reason is left out. */
export function draftBody(entries: DraftEntries, held: { revision: number; source: number | null; key: string }): DraftBody {
  const body: DraftBody = {
    revision: held.revision,
    source_configuration: held.source,
    submission_key: held.key,
    role: entries.role,
    principal: entries.principal,
    delegate: entries.delegate,
    starts: startOfDay(entries.starts),
    ends: endOfDay(entries.ends),
    effective: startOfDay(entries.starts),
    evidence: entries.evidence,
  };
  if (entries.reason.trim() !== '') body.reason = entries.reason.trim();
  return body;
}

export const DRAFT_SAVED = 'Saved as a draft. It does not take effect until it has been reviewed and put in force.';
