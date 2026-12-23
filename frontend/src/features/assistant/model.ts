// What the page draws from the records read, pure. Everything comes from the record; nothing is worked out from roles
// or from the agent's words. A status the backend does not name gets no guessed meaning.
import { UUID } from '@/shell/staffHref';

import type { Conversation, Message } from './types';

export { staffHref as workspaceHref } from '@/shell/staffHref';

/** Earlier servers provided menu options but had no explicit restricted flag. */
export const questionsOnly = (conversation: Conversation) =>
  ('questions_only' in conversation && conversation.questions_only === true) ||
  (conversation.agent === 'zainab' && !!conversation.question_options.length);

export type BadgeState = 'working' | 'answered' | 'cant';

/** The list's status badge from a conversation's `last_status`; none for null and for any text the backend has not named. */
export function badgeState(lastStatus: string | null | undefined): BadgeState | undefined {
  switch (lastStatus?.trim().toLowerCase()) {
    case 'queued':
    case 'running':
      return 'working';
    case 'answered':
      return 'answered';
    case 'reconciliation_required':
    case 'held':
    case 'source_changed':
      return 'cant';
    default:
      return undefined;
  }
}

export const HELD_TEXT = 'I couldn’t complete this. Try again, or check that you still have access to this project.';
export const CHANGED_TEXT = 'The records changed since I answered. Review your message before sending it again. Replies apply to the latest request.';
export const CANT_TEXT = 'I can’t answer this.';

export type MessageState =
  | { kind: 'reconciliation_required'; text: string }
  | { kind: 'working'; phase: 'waiting' | 'running' }
  | { kind: 'answered'; answer: string }
  | { kind: 'drafted'; answer: string }
  | { kind: 'cant'; text: string; askAgain?: boolean };

/** One card's state from a message (A-30). `held` never shows the `answer`: the backend gives no public reason. */
export function messageState(message: Pick<Message, 'status' | 'answer' | 'draft_url'> & {
  result?: { kind?: string; status?: string; reconciliation_required?: boolean } | null;
  reconciliation_required?: boolean;
}): MessageState {
  const result = message.result;
  if (message.reconciliation_required || result?.reconciliation_required ||
      [message.status, result?.kind, result?.status].some(value =>
        /^(reconciliation_required|uncertain_effect|outcome uncertain\b)/i.test(value?.trim() ?? ''))) {
    return { kind: 'reconciliation_required', text: 'Outcome uncertain. Reconcile the original action. Check its history and receipt with the responsible team before submitting anything again.' };
  }
  switch (message.status?.trim().toLowerCase()) {
    case 'queued':
      return { kind: 'working', phase: 'waiting' };
    case 'running':
      return { kind: 'working', phase: 'running' };
    case 'answered': {
      const answer = message.answer?.trim() ? message.answer : undefined;
      if (!answer) return { kind: 'cant', text: CANT_TEXT };
      return message.draft_url ? { kind: 'drafted', answer } : { kind: 'answered', answer };
    }
    case 'held':
      return { kind: 'cant', text: HELD_TEXT };
    case 'source_changed':
      return { kind: 'cant', text: CHANGED_TEXT, askAgain: true };
    default:
      return { kind: 'cant', text: CANT_TEXT };
  }
}

const INPUT_STATES = new Set([
  'Inputs needed', 'Needs attention', 'Your confirmation', 'Note needed', 'Waiting for you',
  'Check before I proceed', 'Your input',
]);
export const needsInput = (status: string) => INPUT_STATES.has(status);

export type Activity = 'idle' | 'working' | 'waiting' | 'cant';

/** Only the current server turn can animate. No success pose or approval is inferred from answer text. */
export function activity(message?: Message): Activity {
  if (!message) return 'idle';
  const state = messageState(message);
  if (state.kind === 'working') return 'working';
  if (state.kind === 'cant' || state.kind === 'reconciliation_required') return 'cant';
  if (state.kind === 'drafted' || needsInput(message.result?.status ?? '')) return 'waiting';
  return message.result?.refresh ? 'working' : 'idle';
}

/** True while any message is queued or running: the thread reads again until none is. */
export const isWorking = (messages: Pick<Message, 'status'>[]) => messages.some((m) => ['queued', 'running'].includes(m.status?.trim().toLowerCase()));

const WORK = /^\/work\/(\d+)\/?$/;
const PROJECT = /^\/projects\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|P-\d{4})\/?$/i;

/** A same-origin Django path as a frontend route, or undefined: absolute, protocol-relative, scripted, backslashed or unknown paths are never links. */
export function internalHref(url: string | null | undefined): string | undefined {
  if (!url || !url.startsWith('/') || url.startsWith('//') || /[\\\s]/.test(url) || /[?#]/.test(url)) return undefined;
  const work = WORK.exec(url);
  if (work) return `/work/${work[1]}`;
  const project = PROJECT.exec(url);
  return project ? `/projects/${project[1]}` : undefined;
}

export const workHref = (id: number | string) => `/work/${encodeURIComponent(String(id))}`;

/** A completed handoff links to the existing chat. The only actionable
 * metadata is the current turn’s own transfer endpoint. */
export function handoff(message: Pick<Message, 'id' | 'transfer_url'>) {
  const { id, transfer_url: url } = message;
  if (!url || !UUID.test(id)) return;
  if (url === '/api/v1/assistant/turns/' + id + '/transfer') return 'offer';
  const conversation = /^\/assistant\/([^/]+)\/?$/.exec(url);
  if (conversation && UUID.test(conversation[1])) return '/assistant/' + conversation[1];
}

export const isPaymentStatement = (url: string) =>
  /^\/api\/v1\/projects\/[\da-f-]{36}\/invoices\/\d+\/payments\/\d+\/proof\/(?:report|reported-amount|verification)$/i.test(url);

export const isWorkPdf = (url: string) =>
  /^\/api\/v1\/work\/[1-9]\d*\/(?:bid-submission\/pdf\/[1-9]\d*|sow\/pdf|emergency\/report\.pdf)$/.test(url);

export function isBidOriginal(url: string): boolean {
  const match = /^\/cases\/([^/]+)\/rfp\/intake\/[1-9]\d*\/attachment$/.exec(url);
  return !!match && UUID.test(match[1]);
}

export function fileHref(url: string, turnId: string): string | undefined {
  if (!url) return;
  if (isPaymentStatement(url) || isWorkPdf(url)) return url;
  const template = /^\/api\/v1\/projects\/([^/]+)\/issues\/template$/.exec(url);
  if (template && UUID.test(template[1])) return url;
  // Django's bid receipt carries the trailing slash that the proxy restores.
  const original = url.replace(/\/$/, '');
  if (isBidOriginal(original)) return original;
  if (UUID.test(turnId) && url === '/assistant/turns/' + turnId + '/finance-original') return url;
  if (/^[\da-f-]{36}$/i.test(turnId) && ['download', 'invoice.pdf'].some((file) => url === '/api/v1/assistant/turns/' + turnId + '/' + file)) return url;
  if (/^\/api\/v1\/finance\/reports\/[\da-f-]{36}\/edition\/\d+\/file$/i.test(url)) return url;
  if (/^\/api\/v1\/work\/\d+\/weekly-report\/deck\/\d+$/.test(url)) return url;
}
