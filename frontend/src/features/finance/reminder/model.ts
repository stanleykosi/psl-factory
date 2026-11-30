// SCR-32 Payment reminder: the live read mapped to what the page draws, and the exact bodies of its writes. Presentation
// only: the amount, due date, hold, timing and every permission come from the response. Nothing here computes days
// overdue, a last payment or a total, and no number of days is written by hand (D-182). Unknown is never 0.
import { formatDate, formatDateTime, UNKNOWN } from '@/components';
import { knownAmountText } from '@/features/finance/payments/model';

import type { ActionBody, Dispatch, DraftBody, HistoryItem, Reminder } from './types';

export { UNKNOWN };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** The route's ids: a uuid case and a whole-number invoice issue. Anything else is not found, with no request made. */
export const validIds = (caseId: string, issueId: string) => UUID.test(caseId) && /^[1-9]\d{0,9}$/.test(issueId);

export const TEXT = {
  noAccess: 'You do not have access to this invoice',
  noRecipient: 'No recipient is set up for this invoice',
  uncertain: 'We couldn’t confirm that this happened. Check the page before trying again.',
  changed: 'This reminder changed. Check it and try again.',
  noVersion: 'We don’t have this reminder’s current version yet. Reload and try again.',
  setAside: 'Set aside, nothing was sent',
  unconfirmed: 'Delivery not confirmed yet',
  nothingYet: 'None yet',
  held: 'Held',
} as const;

/** "₦6,800,000.00 outstanding", or Unknown when the amount is not a known decimal. */
export function owedText(balance: Reminder['balance'] | null | undefined): string {
  if (!balance) return UNKNOWN;
  const text = knownAmountText(balance.owed, balance.currency);
  return text === undefined ? UNKNOWN : `${text} ${balance.amount_basis}`;
}

export const dueText = (balance: Reminder['balance']) => (balance.due_date ? formatDate(balance.due_date) : UNKNOWN);

const byNumber = (a: HistoryItem, b: HistoryItem) => b.number - a.number;

/** The draft to send or set aside: the latest item that is not set aside and has no dispatch. A newer set-aside or sent item ends it. */
export function activeDraft(history: HistoryItem[]): HistoryItem | undefined {
  const latest = [...history].sort(byNumber)[0];
  return latest && !latest.set_aside && latest.dispatch === null ? latest : undefined;
}

/** The latest dispatch that has no receipt yet. */
export function openDispatch(history: HistoryItem[]): Dispatch | undefined {
  return [...history].sort(byNumber).find((item) => item.dispatch && item.dispatch.receipt === null)?.dispatch ?? undefined;
}

export type DispatchState = 'scheduled' | 'unconfirmed' | 'delivered' | 'not_delivered';

/** A dispatch with no receipt is Scheduled while its send time is ahead, else not confirmed. It is never "sent" without a receipt. */
export function dispatchState(dispatch: Dispatch, now: number): DispatchState {
  if (dispatch.receipt) return dispatch.receipt.delivered ? 'delivered' : 'not_delivered';
  const at = dispatch.scheduled_for ? Date.parse(dispatch.scheduled_for) : NaN;
  return Number.isFinite(at) && at > now ? 'scheduled' : 'unconfirmed';
}

export const MODE_LABEL = { manual_evidence: 'Manual evidence', synthetic_mailbox: 'Synthetic mailbox' } as const;

/** The status line of a dispatch, from the read. */
export function dispatchLine(dispatch: Dispatch, now: number): string {
  const state = dispatchState(dispatch, now);
  if (state === 'scheduled') return `Scheduled for ${formatDateTime(dispatch.scheduled_for)}`;
  if (state === 'unconfirmed') return TEXT.unconfirmed;
  const receipt = dispatch.receipt!;
  return `${state === 'delivered' ? 'Delivered' : 'Not delivered'} · ${receipt.reference} · ${formatDateTime(receipt.recorded_at)}`;
}

/** "Reminders sent": the number of history items that have a dispatch. Complete only when the read is; an empty history reads None yet. */
export const sentCount = (history: HistoryItem[]) => history.filter((item) => item.dispatch !== null).length;

/** The follow-up lines from `timing`; nothing when it is null, and a line only for the values present. */
export function timingLines(timing: Reminder['timing'] | null | undefined): string[] {
  if (!timing) return [];
  const lines = [`Follow-up interval: ${timing.minimum_days_between} ${timing.minimum_days_between === 1 ? 'day' : 'days'}`];
  if (timing.earliest_date) lines.push(`Earliest follow-up: ${formatDate(timing.earliest_date)}`);
  if (timing.awaiting_receipt) lines.push('Waiting for the original receipt');
  return lines;
}

/** Why the actions are off, or null. A missing revision, a hold or a missing recipient each say so. */
export function sendBlock(read: Reminder): string | null {
  if (!Number.isInteger(read.revision)) return TEXT.noVersion;
  if (read.hold) return read.hold;
  if (!read.recipient) return TEXT.noRecipient;
  return null;
}

/** The `scheduled_for` the API takes: the person's local-to-Lagos "2026-11-30T09:00" as an ISO date-time. */
export function scheduleIso(value: string): string | undefined {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value)) return undefined;
  const at = new Date(`${value}:00+01:00`);
  return Number.isNaN(at.getTime()) ? undefined : at.toISOString();
}

// ---- The exact bodies of the writes ----
export const draftBody = (revision: number, subject: string, message: string, attachmentId: number | null, attachmentChecked: boolean): DraftBody => ({
  revision,
  subject,
  message,
  attachment_id: attachmentId,
  attachment_checked: attachmentChecked,
});
export const sendBody = (draftId: number, revision: number, scheduledFor?: string): ActionBody => ({ action: 'send', draft_id: draftId, revision, ...(scheduledFor ? { scheduled_for: scheduledFor } : {}) });
export const setAsideBody = (draftId: number, revision: number, reason: string): ActionBody => ({ action: 'set_aside', draft_id: draftId, revision, reason });
export const cancelBody = (dispatchId: number, revision: number): ActionBody => ({ action: 'cancel_schedule', dispatch_id: dispatchId, revision });
export const checkBody = (dispatchId: number): ActionBody => ({ action: 'check_mailbox', dispatch_id: dispatchId });
export const confirmBody = (dispatchId: number, revision: number, evidenceId: number, delivered: boolean, reference: string): ActionBody => ({
  action: 'confirm',
  dispatch_id: dispatchId,
  revision,
  evidence_id: evidenceId,
  delivered,
  reference,
});

/** What the person typed, checked before anything is sent; the server's own checks still apply. */
export const checkDraft = (subject: string, message: string) => ({
  subject: subject.trim() === '' ? 'Add a subject' : subject.length > 180 ? 'The subject can be 180 characters at most' : undefined,
  message: message.trim() === '' ? 'Add a message' : message.length > 10000 ? 'The message can be 10,000 characters at most' : undefined,
});
export const checkReason = (reason: string) => (reason.trim() === '' ? 'Say why this is being set aside' : reason.length > 1000 ? 'The reason can be 1,000 characters at most' : undefined);
export const checkReference = (reference: string) => (reference.trim() === '' ? 'Add the reference' : reference.length > 160 ? 'The reference can be 160 characters at most' : undefined);

/** What a write did, told only from the re-read. `before` is the read the press started from. */
export function outcomeText(action: ActionBody['action'], after: Reminder, now: number): { ok: boolean; text: string } {
  const latest = [...after.history].sort(byNumber)[0];
  const dispatch = latest?.dispatch ?? null;
  switch (action) {
    case 'send':
      if (!dispatch) return { ok: false, text: 'We sent the request, but the page does not show it yet. Check the page before trying again.' };
      return { ok: true, text: dispatchState(dispatch, now) === 'scheduled' ? dispatchLine(dispatch, now) : `Sent. ${TEXT.unconfirmed}.` };
    case 'set_aside':
      return latest?.set_aside ? { ok: true, text: TEXT.setAside } : { ok: false, text: 'We could not see this reminder set aside. Check the page before trying again.' };
    case 'cancel_schedule':
      return dispatch && dispatchState(dispatch, now) === 'scheduled' ? { ok: false, text: 'The schedule is still showing. Check the page before trying again.' } : { ok: true, text: 'The schedule is cancelled.' };
    case 'check_mailbox':
      return { ok: true, text: dispatch ? `Checked. ${dispatchLine(dispatch, now)}.` : 'Checked.' };
    default:
      return dispatch?.receipt ? { ok: true, text: `Recorded. ${dispatchLine(dispatch, now)}.` } : { ok: false, text: 'We could not see the delivery recorded. Check the page before trying again.' };
  }
}
