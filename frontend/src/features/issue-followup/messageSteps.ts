// F-111B: which message step the issue page offers, derived from the structure of the messages read only (review_id, verdict,
// dispatch_id, receipt). The free-text `status` is never read: it is wording for the person, not a state. The newest item (the
// first, as served) is the current one. Presentation only: the server decides whether a press is allowed.
import type { IssueMessages } from './model';

export type MessageItem = IssueMessages['items'][number];
export type StepName = 'prepare' | 'edit' | 'review' | 'release' | 'check' | 'manual' | 'cancel';

export type MessageSteps = { current: MessageItem | null; steps: StepName[] };

export function messageSteps(messages: Pick<IssueMessages, 'items'>): MessageSteps {
  const current = messages.items[0] ?? null;
  if (!current) return { current, steps: ['prepare'] };
  const steps: StepName[] = [];
  const reviewed = current.review_id !== null;
  if (current.receipt !== null) steps.push('prepare');
  if (!reviewed || current.verdict === 'return') steps.push('edit');
  if (!reviewed) steps.push('review');
  if (reviewed && current.verdict === 'approve' && current.dispatch_id === null) steps.push('release');
  if (current.dispatch_id !== null && current.receipt === null) steps.push('check', 'manual', 'cancel');
  return { current, steps };
}

/** A change in any of these means a re-read showed something new about the send (it unlocks an uncertain send). */
export const messageStateKey = (messages: Pick<IssueMessages, 'items' | 'case_revision'>): string => {
  const c = messages.items[0];
  return [messages.case_revision, c?.draft_id ?? '', c?.dispatch_id ?? '', c?.receipt?.id ?? ''].join(':');
};
