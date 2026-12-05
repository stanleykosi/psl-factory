// What the page draws from the records read, pure. Everything comes from the record; nothing is worked out from roles
// or from the agent's words. A status the backend does not name gets no guessed meaning.
import type { AgentState } from '@/components';

import type { Conversation, Message } from './types';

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

/** The agent state of one message (agent states storyboard), only from what the server recorded: queued or running is
 *  working; an answer with a draft not yet started as work needs the person to check it; an answer, or a draft that
 *  became a work item, is the agent's part done; anything else is "can't". Never verified: the assistant has no
 *  verified record, and the agent saying it is done is not one. */
export function messageAgentState(message: Pick<Message, 'status' | 'answer' | 'draft_url' | 'started_work_id'>): Exclude<AgentState, 'idle' | 'verified'> {
  const state = messageState(message);
  if (state.kind === 'working') return 'working';
  if (state.kind === 'cant') return 'cant';
  if (state.kind === 'drafted' && message.started_work_id === null) return 'waiting';
  return 'done';
}

/** The conversation's state for the side panel: working while any message is; else the latest message's; idle with none. */
export function conversationAgentState(conversation: Pick<Conversation, 'messages'>): AgentState {
  const last = conversation.messages[conversation.messages.length - 1];
  if (!last) return 'idle';
  if (isWorking(conversation.messages)) return 'working';
  return messageAgentState(last);
}
