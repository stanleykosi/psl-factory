// What the page draws from the records read, pure. Everything comes from the record; nothing is worked out from roles
// or from the agent's words. A status the backend does not name gets no guessed meaning.
import type { Conversation, Message } from './types';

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
    case 'held':
    case 'source_changed':
      return 'cant';
    default:
      return undefined;
  }
}

export const HELD_TEXT = 'I couldn’t complete this. Try again, or check that you still have access to this project.';
export const CHANGED_TEXT = 'The records changed since I answered. Ask again for a current answer.';
export const CANT_TEXT = 'I can’t answer this.';

export type MessageState =
  | { kind: 'working'; phase: 'waiting' | 'running' }
  | { kind: 'answered'; answer: string }
  | { kind: 'drafted'; answer: string }
  | { kind: 'cant'; text: string; askAgain?: boolean };

/** One card's state from a message (A-30). `held` never shows the `answer`: the backend gives no public reason. */
export function messageState(message: Pick<Message, 'status' | 'answer' | 'draft_url'>): MessageState {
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
  if (state.kind === 'cant') return 'cant';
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

/** The id of the turn for a draft or transfer: the message id, or the one its own url names (assumption 2). */
export function turnIdOf(message: Pick<Message, 'id' | 'draft_url' | 'transfer_url'>): string {
  const fromUrl = message.draft_url ? new URL(message.draft_url, 'http://x').searchParams.get('assistant_turn') : null;
  return fromUrl && /^[0-9a-f-]{36}$/i.test(fromUrl) ? fromUrl : message.id;
}

const STAFF_ROOTS = new Set([
  '/overview', '/my-work', '/exceptions', '/notifications', '/verified', '/clients', '/projects', '/assistant',
  '/finance/month-end', '/finance/payments', '/finance/reports', '/finance/revenue',
]);
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function staffPage(path: string) {
  if (STAFF_ROOTS.has(path)) return true;
  if (/^\/work\/\d+(?:\/(?:history|decide|outcome|respond))?$/.test(path)) return true;
  const project = /^\/projects\/([^/]+)(?:\/(?:delivery|milestones|documents|money|registers|actions|accounts|engineering|payroll|retrospective))?$/.exec(path);
  if (project) return UUID.test(project[1]) || /^P-\d{4}$/.test(project[1]);
  const payment = /^\/finance\/payments\/([^/]+)\/invoices\/[1-9]\d*\/(?:record|reminder)$/.exec(path);
  if (payment) return UUID.test(payment[1]);
  const invoice = /^\/finance\/invoices\/([^/]+)\/\d+$/.exec(path);
  if (invoice) return UUID.test(invoice[1]);
  const record = /^\/(received-bids|clients|assistant)\/([^/]+)$/.exec(path);
  return record && (UUID.test(record[2]) || (record[1] === 'clients' && /^\d+$/.test(record[2])));
}

/** Only server-provided destinations in the staff application. No URL is read
 * from free text, and downloads are separately constrained to the file routes. */
export function workspaceHref(url: string): string | undefined {
  const direct = internalHref(url);
  if (direct) return direct;
  if (!url?.startsWith('/')) return;
  if (/[\\\s]|\/\/|\.\.|%(?:0[ad]|2e|5c)|[<>]/i.test(url)) return;
  try {
    const target = new URL(url, 'https://local');
    if (target.origin !== 'https://local' || !staffPage(target.pathname.replace(/\/$/, ''))) return;
    if (target.hash && !/^#[\w.-]*$/.test(target.hash)) return;
    for (const [key, value] of target.searchParams) {
      if (/next|url|redirect|return|continue/i.test(key) || /[\\:]|^\/\/|%[0-9a-f]{2}/i.test(value)) return;
    }
    return url;
  } catch { return; }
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
